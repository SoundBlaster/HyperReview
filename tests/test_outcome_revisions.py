import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from hyperreview import intake, measurement_replay, outcome_revision_preview
from hyperreview.measurements import MeasurementError, sha
from hyperreview.outcome_revisions import compare_revisions
from test_outcome_history import REPO, REV, fixture, read, target


HEAD = "b" * 40


def independent(schedule=None):
    data = fixture(schedule)
    data["provenance"]["commit"] = HEAD

    def renew(row, *keys):
        for key in keys:
            row[key] = sha(row[key].encode())

    renew(data["provenance"], "run", "plan_sha256", "replay_sha256", "evidence_sha256")
    for event in data["activations"]:
        renew(event, "id")
        for row in event["obligations"]:
            for case in row["attempts"]:
                renew(case, "id", "operation", "journal_sha256")
    return data


def diff(head, base=None):
    return compare_revisions(read(base or fixture()), read(head, HEAD))


class OutcomeRevisionTests(unittest.TestCase):
    def test_same_binary_switch_fails_in_both_runs(self):
        head = independent()
        head["builds"].reverse()
        head["criteria"].reverse()
        for event in head["activations"]:
            event["obligations"].reverse()
        result = diff(head)
        self.assertEqual([p["change"] for p in result["pairs"]],
                         ["both_met", "unavailable", "persistent_violation", "both_met"])
        summary = outcome_revision_preview.render(result).split("<details>")[0]
        self.assertIn("Нарушение сохранилось", summary)
        self.assertNotIn("регрессия", summary)
        self.assertIn("нет наблюдений — `move.limit`", summary)
        selected = head["activations"][2]["obligations"][1]["attempts"][0]
        self.assertEqual(result["head"]["timeline"][2]["operation"], selected["operation"])

    def test_all_positions_survive_late_regression_unknown_and_recovery(self):
        builds = (0, 1, 1, 0, 1, 0, 1)
        base = fixture(list(zip(builds, ("met", "met", "violated", "met", "unknown", "met", "unavailable"))))
        head = independent(list(zip(builds, ("violated", "met", "met", "violated", "violated", "met", "violated"))))
        case = head["activations"][1]["obligations"][0]["attempts"][0]
        case.update(decision=1, received=0, decision_correct=False, transferred=False)
        result = diff(head, base)
        self.assertEqual([p["change"] for p in result["pairs"]], [
            "regression", "both_met", "recovery", "regression", "inconclusive", "both_met", "availability_changed"])
        self.assertEqual(result["head"]["timeline"][1]["effect"], 1250)
        summary = outcome_revision_preview.render(result).split("<details>")[0]
        self.assertEqual(summary.count("Новая регрессия"), 2)
        self.assertIn("| 4 | `Ref` | `met` · 1250 mm | `violated` · 0 mm | Новая регрессия", summary)
        for text in ("ошибка решения", "расхождение передачи", "Недостаточно наблюдений",
                     "Доступность изменилась", "Восстановление", REV[:12], HEAD[:12]):
            self.assertIn(text, summary)

    def test_summary_reports_selected_effect_and_boundaries(self):
        base = fixture([(0, "met"), (1, "unavailable"), (1, "unknown")])
        head = independent([(0, "violated"), (1, "unavailable"), (1, "met")])
        for side in (base, head):
            side["focus"].update(unit="ms", effect_role="FirstFrame")
            for event in side["activations"]:
                case = event["obligations"][0]["attempts"][0]
                case["expected"] = 42000
                if case["executed"]:
                    case.update(decision=42000, received=42000)
                if case["outcome"] == "met":
                    case["effect"] = 42000
        target(head).update(received=0, transferred=False)
        result = diff(head, base)
        summary = outcome_revision_preview.render(result).split("<details>")[0]
        self.assertEqual(summary.count("`move.target`"), 1)
        self.assertIn("`FirstFrame` · ожидается 42 с", summary)
        self.assertIn("`met` · 42 с | `violated` · 0 с", summary)
        self.assertIn("`unavailable` | `unavailable` |", summary)
        self.assertIn("`unknown` | `met` · 42 с · расхождение передачи", summary)
        for label in ("Выбранная попытка", "local", "provider_reported", "not_evaluated"):
            self.assertIn(label, summary)
        self.assertEqual(result["base"]["provenance"]["commit"], REV)
        self.assertEqual(result["head"]["provenance"]["commit"], HEAD)

    def test_different_contract_never_pairs_observations(self):
        def change_case(data, **fields):
            for event in data["activations"]:
                event["obligations"][0]["attempts"][0].update(fields)

        def change_conditions(data):
            data["focus"]["conditions_sha256"] = "f" * 64
            change_case(data, conditions_sha256="f" * 64)

        cases = [
            ("node", lambda d: d.update(node="OTHER")),
            ("criteria", lambda d: d["criteria"][1].update(pointer="/acceptance/4")),
            ("configuration_sha256", lambda d: d["builds"][0].update(configuration_sha256="f"*64)),
            ("schedule", lambda d: d["activations"].pop()),
            ("expected", lambda d: change_case(d, expected=1)),
            ("conditions_sha256", change_conditions),
        ]
        for key in ("policy_sha256", "passport_sha256", "node_sha256"):
            cases.append((key, lambda d, k=key: d["provenance"].update({k: "f"*64})))
        for key in ("feature_role", "effect_role", "consumer_role", "decision_role", "unit"):
            cases.append((key, lambda d, k=key: d["focus"].update({k: "Different"})))
        for reason, mutate in cases:
            with self.subTest(reason=reason):
                head = independent()
                mutate(head)
                result = diff(head)
                self.assertEqual(result["status"], "not_comparable")
                self.assertEqual(result["reasons"], [reason])
                self.assertEqual(result["pairs"], [])
                text = outcome_revision_preview.render(result)
                self.assertIn(f"`{reason}`", text)
                self.assertNotIn("регрессия", text)

    def test_foreign_or_reused_evidence_including_controls(self):
        base = fixture()
        for key in ("run", "plan_sha256", "evidence_sha256", "replay_sha256"):
            with self.subTest(key=key), self.assertRaises(MeasurementError):
                head = independent()
                head["provenance"][key] = base["provenance"][key]
                diff(head)
        for key in ("id", "operation", "journal_sha256"):
            with self.subTest(key=key), self.assertRaises(MeasurementError):
                head = independent()
                target(head)[key] = base["activations"][0]["obligations"][0]["attempts"][1][key]
                diff(head)
        for key in ("feature", "passport_id"):
            with self.subTest(key=key), self.assertRaises(MeasurementError):
                head = independent()
                head[key] = "foreign"
                diff(head)
        head = independent()
        head["activations"][3]["id"] = base["activations"][0]["id"]
        with self.assertRaises(MeasurementError):
            diff(head)
        head = independent()
        head["provenance"]["commit"] = REV
        with self.assertRaises(MeasurementError):
            compare_revisions(read(base), read(head))

    def test_private_cli_pins_both_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            args = ["outcome-diff", "--repository", REPO, "--output-root", str(root / "results")]
            for name, data in (("base", fixture()), ("head", independent())):
                path = root / f"{name}.json"
                raw = intake.encoded(data)
                path.write_bytes(raw)
                path.chmod(0o600)
                args.extend([f"--{name}-input", str(path), f"--{name}-sha", data["provenance"]["commit"],
                             f"--{name}-sha256", sha(raw)])
            for flag, wrong in (("--base-sha", HEAD), ("--head-sha", REV), ("--repository", "other/repo"),
                                ("--head-sha256", "1"*64), ("--base-sha256", "2"*64)):
                invalid = args.copy()
                invalid[invalid.index(flag) + 1] = wrong
                with self.subTest(flag=flag), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    measurement_replay.main(invalid)
            self.assertFalse((root / "results").exists())
            head_path = root / "head.json"
            head_path.chmod(0o644)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                measurement_replay.main(args)
            head_path.chmod(0o600)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                measurement_replay.main(args)
            bundle = Path(output.getvalue().strip())
            self.assertEqual({f.name for f in bundle.iterdir()}, {"outcome-diff.json", "outcome-diff.md"})
            self.assertEqual(bundle.stat().st_mode & 0o777, 0o700)
            for path in bundle.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            report = json.loads((bundle / "outcome-diff.json").read_bytes())
            self.assertEqual(report, diff(independent()))
