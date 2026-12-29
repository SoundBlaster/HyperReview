"""The selection is a claim. The producer pin is independent of the review pair."""

import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from hyperreview import intake, measurement_replay, symbol_graph
from hyperreview.measurements import MeasurementError, sha
from test_symbol_matching import BASE, HEAD, graph, selection, symbol


def operation(name, decision, argument, output, delivery, *verdicts):
    fields = ("decision", "consumer", "output")
    return dict(case=name, operation=sha(name.encode()), evidence=sha((name + "evidence").encode()),
                values={k: v for k, v in zip(fields, (decision, argument, output)) if v is not None},
                delivery=delivery, owner_entry=True, verdicts=dict(zip(fields, verdicts)))


def receipt(view, revision):
    roles = {}
    for address in view["addresses"]:
        row = address.copy()
        row.pop("basis")
        roles[row.pop("role")] = row
    pins = {file: sha(file.encode()) for file in ("passport.json", "mapping.json", "plan.json",
            "source-lock.json", "Catalog.json", "operations/bound/snapshot.json")}
    return dict(schema="speclink.symbol_bindings.v1", module=view["module"], repository="example/client",
                revision=revision, revision_source="operator_manifest", fixture_revision=view["fixtureRevision"],
                variant="local", profile="debug", graph_sha256=view["graphDigest"][7:],
                graph_tool=view["graphTool"], pins=pins, artifact_sha256=sha(revision.encode()),
                criterion=view["criterion"]["id"], criterion_text=view["criterion"]["text"],
                binding=view["binding"], passport_id="ticket", feature_id="motion", roles=roles,
                observations=[], trust="provider_reported", admission="not_evaluated")


class SymbolBindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "pair.json"
        self.manifest = dict(schema="hyperreview.symbol_pair.v1", repository="example/client")
        self.views, self.exports, self.pins = {}, {}, {}
        for side, revision, n in (("before", BASE, 3), ("after", HEAD, 4)):
            owner = symbol("s:setup", "Gate.callAsFunction(_:)", line=n + 4)
            owner["kind"]["identifier"] = "swift.method"
            g = graph(symbol("s:pick"), symbol("s:use", "drive(_:)", line=4),
                      symbol("s:show", "read(_:)", line=5), owner)
            view = selection(g, *range(n))
            for address, slot, role in zip(view["addresses"], ("decision", "consumer", "output", "binding"),
                                           ("policy", "actuator", "sensor", "binding")):
                address.update(column=6, role=slot, element=address["precise"][2:], passportRole=role)
            self.manifest[side] = dict(revision=revision, variant="local", profile="debug",
                                       graph_sha256=self.write(side + ".symbols.json", g))
            self.views[side] = view
            self.exports[side] = receipt(view, revision)
        self.exports["after"]["observations"] = [
            operation("masked", "deny", "allow", "closed", "changed", "match", "mismatch", "match"),
            operation("bad_result", "deny", "deny", "open", "received", "match", "match", "mismatch"),
            operation("gap", "deny", None, "closed", "unavailable", "match"),
            operation("refusal", "deny", None, None, "refused"),
            operation("wrong_choice", "allow", "allow", "open", "received", "mismatch", "mismatch", "mismatch"),
        ]
        self.pin_exports()

    def write(self, name, content):
        path = self.root / name
        data = intake.encoded(content)
        path.write_bytes(data)
        path.chmod(0o600)
        return sha(data)

    def pin_exports(self):
        for side, data in self.exports.items():
            self.pins[side + "_pin"] = self.write(side + ".bindings.json", data)

    def pair(self, include_views=True):
        manifest = deepcopy(self.manifest)
        if include_views:
            for side, view in self.views.items():
                manifest[side]["selection_sha256"] = self.write(side + ".selection.json", view)
        return self.write(self.path.name, manifest)

    def compare(self, include_views=True):
        return symbol_graph.compare(self.path, self.pair(include_views), BASE, HEAD, **self.pins)

    def test_receipts_alone_and_separate_view_agree(self):
        self.views["after"]["addresses"].reverse()
        result = self.compare()
        self.assertEqual(result["module_counts"]["matched"], 4)
        self.assertEqual(result["role_source"], "speclink_export")
        self.assertEqual(result["selection_counts"]["after_only"], 1)
        self.assertEqual(result["bindings"]["after"]["receipt_sha256"], self.pins["after_pin"])
        self.assertEqual(result["bindings"]["after"]["admission"], "not_evaluated")
        self.assertEqual(result["symbols"], self.compare(False)["symbols"])
        text = symbol_graph.render(result)
        self.assertEqual(text, symbol_graph.render(self.compare(False)))
        self.assertIn("`policy` | `decision`", text)
        self.assertIn("есть без привязки", text)
        self.assertIn("5 из 5", text)
        self.assertIn("Наблюдения не предоставлены", text)
        self.assertNotIn("/private", text)
        self.assertLess(text.index("<details>"), text.index("### Привязки"))
        self.assertIn("`deny` ✓ | `allow` ✗ | изменено | `closed` ✓", text)
        self.assertIn("`deny` ✓ | `deny` ✓ | совпало | `open` ✗", text)
        self.assertIn("`allow` ✗ | `allow` ✗ | совпало", text)
        self.assertIn("нет полной цепочки | `closed` ?", text)
        self.assertIn("отказ | —", text)

    def test_substituting_a_role_and_rehashing_pair_never_writes_a_report(self):
        self.views["after"]["addresses"][0]["role"] = "other-role"
        with self.assertRaisesRegex(MeasurementError, "symbol_role_mismatch"):
            self.compare()
        out = self.root / "results"
        args = ["symbols", "--input", str(self.path), "--sha256", self.pair(),
                "--base-sha", BASE, "--head-sha", HEAD, "--output-root", str(out),
                "--before-bindings-sha256", self.pins["before_pin"],
                "--after-bindings-sha256", self.pins["after_pin"]]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            measurement_replay.main(args)
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(out.exists())

    def test_legitimate_slot_swap_and_partial_or_false_assignments_fail(self):
        view = self.views["after"]
        original = view["addresses"]
        swapped = deepcopy(original)
        swapped[0]["role"], swapped[1]["role"] = swapped[1]["role"], swapped[0]["role"]
        for addresses in (swapped, original[1:], original + [original[0]], [original[0]] * 4):
            view["addresses"] = addresses
            with self.assertRaises(MeasurementError):
                self.compare()
        for field, value in (("element", "foo"), ("passportRole", "driver"), ("column", 10),
                             ("line", 17), ("path", "Other.swift"), ("precise", "s:new")):
            view["addresses"] = [dict(original[0], **{field: value}), *original[1:]]
            with self.subTest(field=field), self.assertRaises(MeasurementError):
                self.compare()

    def test_independent_pins_do_not_follow_an_edited_receipt(self):
        self.exports["after"]["roles"]["decision"]["passportRole"] = "driver"
        self.views["after"]["addresses"][0]["passportRole"] = "driver"
        self.write("after.bindings.json", self.exports["after"])
        with self.assertRaisesRegex(MeasurementError, "symbol_digest_mismatch"):
            self.compare()

    def test_wrong_scope_or_claimed_admission_rejected_even_if_pinned(self):
        original = self.exports["after"]
        for field, value in (("repository", "other/client"), ("graph_sha256", "1" * 64), ("revision", BASE),
                             ("variant", "other"), ("profile", "release"), ("fixture_revision", "2" * 40),
                             ("admission", "approved"), ("trust", "verified"), ("criterion_text", "different"),
                             ("passport_id", "other"), ("feature_id", "other"), ("pins", {})):
            self.exports["after"] = dict(original, **{field: value})
            self.pin_exports()
            with self.subTest(field=field), self.assertRaises(MeasurementError):
                self.compare()

    def test_export_only_checks_the_graph_including_column(self):
        for field, value in (("column", 5), ("line", 9), ("symbol", "other"), ("precise", "s:unknown"),
                             ("path", "Elsewhere.swift"), ("kind", "swift.method"), ("element", "use")):
            with self.subTest(field=field), self.assertRaises(MeasurementError):
                row = self.exports["after"]["roles"]["decision"]
                saved = row[field]
                try:
                    row[field] = value
                    self.pin_exports()
                    self.compare(False)
                finally:
                    row[field] = saved

    def test_missing_pins_do_not_silently_downgrade_passport_claims(self):
        pair = self.pair()
        for pins in ({}, {"before_pin": self.pins["before_pin"]}, dict(self.pins, addresses_only=True)):
            with self.assertRaises(MeasurementError):
                symbol_graph.compare(self.path, pair, BASE, HEAD, **pins)
        stripped = symbol_graph.compare(self.path, pair, BASE, HEAD, addresses_only=True)
        self.assertEqual(stripped["role_source"], "discarded")
        self.assertNotIn("bindings", stripped)
        self.assertNotIn("passportRole", json.dumps(stripped))
        self.assertEqual(stripped["symbols"][0]["selection_before"], {"path": "Sources/Source.swift"})

    def test_misleading_and_duplicate_observations_are_rejected(self):
        rows = self.exports["after"]["observations"]
        for patch in (dict(delivery="received"), dict(owner_entry=False), dict(evidence=""),
                      dict(case="gap"), dict(operation=rows[1]["operation"]), dict(case="bad|label"),
                      dict(values={"consumer": "deny"}), dict(values=dict(rows[0]["values"], output="<unsafe>"))):
            self.exports["after"]["observations"] = [dict(rows[0], **patch), *rows[1:]]
            self.pin_exports()
            with self.subTest(patch=patch), self.assertRaises(MeasurementError):
                self.compare(False)

    def test_gap_cannot_acquire_an_output_verdict_or_invent_an_input(self):
        gap = self.exports["after"]["observations"][2]
        for change in (dict(verdicts=dict(decision="match", output="match")),
                       dict(values=dict(gap["values"], consumer="deny"))):
            self.exports["after"]["observations"] = [dict(gap, **change)]
            self.pin_exports()
            with self.assertRaises(MeasurementError):
                self.compare()

    def test_withheld_code_missing_event_and_observed_input_are_distinct(self):
        rows = self.exports["after"]["observations"]
        rows[2]["values"]["output"] = None
        rows[3]["values"]["decision"] = None
        rows.append(operation("no_return", "deny", "allow", None, "changed", "match", "mismatch"))
        self.pin_exports()
        text = symbol_graph.render(self.compare())
        self.assertIn("`gap` | `deny` ✓ | — | нет полной цепочки | скрыто", text)
        self.assertIn("`refusal` | скрыто | — | отказ | —", text)
        self.assertIn("`no_return` | `deny` ✓ | `allow` ✗ | изменено | —", text)
        rows[-1]["values"]["consumer"] = None
        self.pin_exports()
        with self.assertRaises(MeasurementError):
            self.compare()
