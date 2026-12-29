import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from hyperreview import intake, measurement_replay, symbol_graph
from hyperreview.feedback import FeedbackError
from hyperreview.measurements import MeasurementError, sha


BASE, HEAD = "a" * 40, "b" * 40


def symbol(key, name="choose(_:)", file="Source", line=3):
    return {"identifier": {"interfaceLanguage": "swift", "precise": key},
            "kind": {"identifier": "swift.func"}, "pathComponents": [name],
            "location": {"uri": f"file:///private/client/Sources/{file}.swift",
                         "position": {"line": line - 1, "character": 5}}}


def graph(*symbols):
    return {"metadata": {"generator": "Swift 6.4",
                         "formatVersion": {"major": 0, "minor": 6, "patch": 0}},
            "module": {"name": "Kit", "platform": {"architecture": "arm64",
                                                    "operatingSystem": {"name": "macosx"}}},
            "symbols": list(symbols)}


def selection(g, *indexes):
    def address(s):
        return {"role": "decision", "basis": "passport", "precise": s["identifier"]["precise"],
                "symbol": ".".join(s["pathComponents"]), "kind": s["kind"]["identifier"],
                "path": "Sources/" + s["location"]["uri"].split("/")[-1],
                "line": s["location"]["position"]["line"] + 1}

    return {"module": "Kit", "criterion": {"id": "priority", "text": "Confirm the result."},
            "binding": "binding", "fixtureRevision": "c" * 40,
            "admission": "not_evaluated", "graphTool": "Swift 6.4",
            "graphDigest": "sha256:" + sha(intake.encoded(g)),
            "addresses": [address(g["symbols"][i]) for i in indexes]}


class SymbolMatchingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "pair.json"
        self.left = graph(symbol("s:old"), symbol("s:same", "render(_:)"))
        self.right = graph(symbol("s:same", "render(_:)", "Other", 42), symbol("s:new"))

    def write(self, name, data):
        path = self.root / name
        raw = intake.encoded(data)
        path.write_bytes(raw)
        path.chmod(0o600)
        return sha(raw)

    def prepare(self, old=None, new=None, *, variant="regular", profile="debug"):
        pair = {"schema": "hyperreview.symbol_pair.v1", "repository": "example/client"}
        for side, rev, g, report in (("before", BASE, self.left, old),
                                     ("after", HEAD, self.right, new)):
            pair[side] = dict(revision=rev, variant=variant if side == "after" else "regular",
                              profile=profile if side == "after" else "debug",
                              graph_sha256=self.write(side + ".symbols.json", g))
            if report is not None:
                pair[side]["selection_sha256"] = self.write(side + ".selection.json", report)
        return self.write(self.path.name, pair)

    def compare(self, *args, **kwargs):
        return symbol_graph.compare(self.path, self.prepare(*args, **kwargs), BASE, HEAD)

    def test_same_name_disjoint_ids_and_moved_symbol(self):
        report = self.compare()
        self.assertEqual(report["module_counts"], dict(before=2, after=2, matched=1,
                                                       before_only=1, after_only=1))
        self.assertNotIn("selection_counts", report)
        added, removed, shared = report["symbols"]
        self.assertIsNone(added["before"])
        self.assertIsNone(removed["after"])
        self.assertEqual(shared["before"]["line"], 3)
        self.assertEqual(shared["after"]["line"], 42)
        self.assertEqual(shared["after"]["file"], "Other.swift")
        self.assertNotIn("/private/", json.dumps(report))
        self.right["symbols"].reverse()
        self.assertEqual(self.compare()["symbols"], report["symbols"])

    def test_selection_preserves_underlying_matches_and_separate_role_evidence(self):
        self.left["symbols"].append(symbol("s:kept", "PrintJob.service"))
        self.right["symbols"].append(symbol("s:kept", "PrintJob.service"))
        old, new = selection(self.left, 0, 1, 2), selection(self.right, 0, 1)
        new["addresses"][0].update(role="binding?", basis="signature candidate only")
        result = self.compare(old, new, variant="macro")
        self.assertEqual(result["module_counts"]["matched"], 2)
        self.assertEqual(result["selection_counts"]["matched"], 1)
        self.assertEqual(result["comparison"], "variant")
        rows = {s["precise"]: s for s in result["symbols"]}
        self.assertIsNone(rows["s:kept"]["selection_after"])
        self.assertIsNotNone(rows["s:kept"]["after"])
        self.assertEqual(rows["s:same"]["selection_after"]["basis"], "signature candidate only")
        self.assertEqual(rows["s:same"]["selection_before"]["role"], "decision")
        self.assertNotEqual(result["fixture_after"], result["after"]["revision"])
        self.assertIn("есть в обоих графах", symbol_graph.render(result))

    def test_markdown_disambiguates_homonyms_without_inventing_a_pair(self):
        self.right["symbols"][1] = symbol("s:new", line=16)
        result = self.compare(selection(self.left, 0), selection(self.right, 1))
        self.assertEqual(result["selection_counts"]["matched"], 0)
        text = symbol_graph.render(result)
        self.assertIn("`Source.swift:3`", text)
        self.assertIn("`Source.swift:16`", text)
        self.assertIn("то же имя, другой ID", text)

    def test_synthesized_symbol_without_location_can_match_but_cannot_validate_address(self):
        old, new = selection(self.left, 1), selection(self.right, 0)
        del self.right["symbols"][0]["location"]
        self.assertEqual(self.compare()["module_counts"]["matched"], 1)
        new["graphDigest"] = "sha256:" + sha(intake.encoded(self.right))
        with self.assertRaises(MeasurementError):
            self.compare(old, new)

    def test_duplicate_missing_and_conflicting_ids_fail_closed(self):
        original = self.right["symbols"][0]
        for patch in ({"identifier": {"precise": "s:new", "interfaceLanguage": "swift"}},
                      {"identifier": {"precise": "", "interfaceLanguage": "swift"}},
                      {"identifier": {"precise": "s:same", "interfaceLanguage": "c"}},
                      {"kind": {"identifier": "swift.method"}}):
            with self.subTest(patch=patch), self.assertRaises(MeasurementError):
                self.right["symbols"][0] = dict(original, **patch)
                self.compare()

    def test_scope_and_expected_revisions_must_match(self):
        with self.assertRaises(MeasurementError):
            symbol_graph.compare(self.path, self.prepare(), HEAD, BASE)
        with self.assertRaises(MeasurementError):
            self.compare(profile="release")
        for section, key, change in (("module", "name", "Other"),
                                     ("metadata", "generator", "Swift 7"),
                                     ("metadata", "formatVersion", dict(major=1, minor=0, patch=0)),
                                     ("module", "platform", dict(architecture="x86_64",
                                                                 operatingSystem={"name": "macosx"}))):
            with self.subTest(key=key), self.assertRaises(MeasurementError):
                self.right[section][key] = change
                try:
                    self.compare()
                finally:
                    self.right[section][key] = self.left[section][key]

    def test_reject_stale_or_inconsistent_address_reports(self):
        old, new = selection(self.left, 1), selection(self.right, 0)
        for patch in ({"path": "../Other.swift"}, {"line": True}, {"line": 41},
                      {"symbol": "wrong"}, {"kind": "swift.struct"}, {"precise": "s:absent"}):
            bad = deepcopy(new)
            bad["addresses"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(MeasurementError):
                self.compare(old, bad)
        changed = dict(new, criterion={"id": "priority", "text": "New rule"})
        for bad in (None, old, dict(new, binding="changed"), changed,
                    dict(new, addresses=new["addresses"] * 2), dict(new, admission="accepted")):
            with self.assertRaises(MeasurementError):
                self.compare(old, bad)

    def test_pins_cover_all_inputs_and_duplicate_json_keys_are_invalid(self):
        for name in ("pair.json", "before.symbols.json", "after.selection.json"):
            pin = self.prepare(selection(self.left, 1), selection(self.right, 0))
            path = self.root / name
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaises(MeasurementError):
                symbol_graph.compare(self.path, pin, BASE, HEAD)
        duplicate = b'{"schema":1,"schema":2}'
        self.path.write_bytes(duplicate)
        with self.assertRaises(FeedbackError):
            symbol_graph.compare(self.path, sha(duplicate), BASE, HEAD)

    def test_private_cli_keeps_untrusted_names_out_of_markdown(self):
        self.right["symbols"][1]["pathComponents"] = ["<img src='hidden'>"]
        pin = self.prepare(selection(self.left, 0), selection(self.right, 1))
        argv = ["symbols", "--input", str(self.path), "--sha256", pin, "--base-sha", BASE,
                "--head-sha", HEAD, "--output-root", str(self.root / "results")]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            measurement_replay.main(argv)
        bundle = Path(output.getvalue().strip())
        self.assertEqual({p.name for p in bundle.iterdir()}, {"symbols.json", "symbols.md"})
        self.assertFalse((bundle / "symbols.json").stat().st_mode & 0o077)
        text = (bundle / "symbols.md").read_text()
        self.assertIn("`priority` | 1 | 1 | 0", text)
        self.assertNotIn("hidden", text)
        self.path.chmod(0o644)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            measurement_replay.main(argv)
        self.assertEqual(list(bundle.parent.iterdir()), [bundle])
