import contextlib
import io
import itertools
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from hyperreview import intake, measurement_replay, measurement_sources, outcome_history
from hyperreview.feedback import FeedbackError
from hyperreview.measurements import MeasurementError, outcome_bundle, sha
from hyperreview.outcome_comparison import compare


REPO = "example/control"
REV = "a" * 40


def fixture(schedule=None):
    ids = itertools.count(1)

    def key():
        return f"{next(ids):064x}"

    def attempt(status, selected=True):
        on = status != "unavailable"
        value = 1250 if on else None
        return dict(id=key(), operation=key(), journal_sha256=key(), expected=1250, decision=value,
                    received=value, decision_correct=True if on else None, transferred=True if on else None,
                    executed=on, effect={"violated": 0, "met": value}.get(status), outcome=status,
                    last="effect" if on else "configured", gap=None if status == "met" else "unverified",
                    selected=selected, conditions_sha256=conditions if selected else key())

    conditions = key()
    pins = dict(repository=REPO, commit=REV, source_count=8, run=key(), passport_sha256=key(),
                node_sha256=key(), plan_sha256=key(), replay_sha256=key(), sources_sha256=key(),
                policy_sha256=key(), evidence_sha256=key())
    criteria = [dict(id="move.target", pointer="/acceptance/1"), dict(id="move.limit", pointer="/acceptance/3")]
    default = schedule is None
    if default:
        schedule = ((0, "met"), (1, "unavailable"), (1, "violated"), (0, "met"))
    builds = [dict(id=b, artifact_sha256=key(), test_bundle_sha256=key(), configuration_sha256=key())
              for b in ("Ref", "New", "Third")[:1 + max(i for i, _ in schedule)]]
    events = []
    for build, status in schedule:
        rows = [dict(criterion="move.target", tests=2, attempts=[attempt(status)]),
                dict(criterion="move.limit", tests=0, attempts=[])]
        events.append(dict(id=key(), sequence=len(events), build=builds[build]["id"],
                           enabled=status != "unavailable", artifact_sha256=builds[build]["artifact_sha256"],
                           obligations=rows))
    if default:
        events[0]["obligations"][0]["attempts"].append(attempt("violated", False))
        events[2]["obligations"][0]["attempts"].append(attempt("unknown", False))
    focus = dict(criterion="move.target", conditions_sha256=conditions, feature_role="Motion",
                 decision_role="Target", consumer_role="Servo", effect_role="Position", unit="mm")
    return dict(schema="speclink.outcome_history.v1", scope="local", trust="provider_reported",
                admission="not_evaluated", feature="move", passport_id="fp.move", node="DEMO-14",
                criteria=criteria, focus=focus, builds=builds, activations=events, provenance=pins)


def planned(schedule=None):
    data = fixture(schedule)
    data["schema"] = "speclink.outcome_history.v2"
    examples = ("reference", "flag-off", "regression", "restored")
    for event in data["activations"]:
        scenario = "reference" if schedule else examples[event["sequence"]]
        event["selected_scenario_id"] = scenario
        cases = event["obligations"][0]["attempts"]
        cases[0]["scenario_id"] = scenario
        if len(cases) > 1:
            cases[1].update(scenario_id="new-session", conditions_sha256=cases[0]["conditions_sha256"])
    return data


def read(data, revision=REV):
    raw = intake.encoded(data)
    return outcome_history.decode(raw, sha(raw), REPO, revision)


def target(data):
    return data["activations"][2]["obligations"][0]["attempts"][0]


class OutcomeHistoryTests(unittest.TestCase):
    def test_scenarios_are_unique_per_activation_and_criterion(self):
        data = planned()
        first = data["activations"][0]["obligations"]
        first[1]["attempts"].append(first[0]["attempts"].pop())
        first[1]["attempts"][0]["scenario_id"] = "reference"
        result = compare(read(data))
        self.assertEqual(result["timeline"][0]["scenario_id"], "reference")
        self.assertEqual([r["scenario_id"] for r in result["controls"]], ["reference", "new-session"])

        boundary = "a" + "0_-" * 21
        first[0]["attempts"][0]["scenario_id"] = data["activations"][0]["selected_scenario_id"] = boundary
        self.assertEqual(compare(read(data))["timeline"][0]["scenario_id"], boundary)

    def test_single_history_shows_the_scenario_and_preserves_controls(self):
        files = outcome_bundle(read(planned()))
        result = json.loads(files["outcomes.json"])
        self.assertEqual([row["scenario_id"] for row in result["timeline"]],
                         ["reference", "flag-off", "regression", "restored"])
        self.assertEqual([row["scenario_id"] for row in result["controls"]], ["new-session", "new-session"])
        text = files["outcomes.md"].decode()
        self.assertIn("| Сценарий | `reference` | `regression` |", text)
        self.assertIn("`new-session`", text)

    def test_scenario_fields_are_strict_on_selected_and_control_attempts(self):
        for invalid in ("", "A", "a" * 65, "foo.bar", "a\n", "ÿ", "1", "_a", None, True, 1, []):
            for index in (0, 1):
                data = planned()
                event = data["activations"][0]
                event["obligations"][0]["attempts"][index]["scenario_id"] = invalid
                if index == 0:
                    event["selected_scenario_id"] = invalid
                with self.subTest(value=invalid, attempt=index), self.assertRaises(MeasurementError):
                    read(data)

    def test_incomplete_or_ambiguous_scenario_selection_is_rejected(self):
        for mutate in (
                lambda event, cases: event.pop("selected_scenario_id"),
                lambda event, cases: event.update(selected_scenario_id=""),
                lambda event, cases: cases[0].pop("scenario_id"),
                lambda event, cases: cases[1].pop("scenario_id"),
                lambda event, cases: cases[1].update(scenario_id="reference"),
                lambda event, cases: event.update(selected_scenario_id="new-session"),
                lambda event, cases: cases[1].update(selected=True),
                lambda event, cases: cases[0].update(selected=False)):
            data = planned()
            event = data["activations"][0]
            mutate(event, event["obligations"][0]["attempts"])
            with self.subTest(mutate=mutate), self.assertRaises(MeasurementError):
                read(data)
        with self.assertRaises(MeasurementError):
            read(dict(planned(), schema="speclink.outcome_history.v1"))
        with self.assertRaises(MeasurementError):
            read(dict(fixture(), schema="speclink.outcome_history.v2"))

    def test_previous_inventory_accepts_legacy_and_planned_inputs_in_either_direction(self):
        revision = "c" * 40
        for old, new in ((fixture(), planned()), (planned(), fixture())):
            old["provenance"]["commit"] = revision
            result = compare(read(new), read(old, revision))
            self.assertEqual(result["inventory_delta"]["revision"], revision)
            self.assertEqual(result["transitions"], compare(read(new))["transitions"])

    def test_focus_compares_enabled_cases_and_keeps_rollback(self):
        files = outcome_bundle(read(fixture()))
        self.assertEqual(files["before.hc"], b"Motion\n  Target\n  Servo\n  Position.Met\n")
        self.assertEqual(files["after.hc"], files["before.hc"].replace(b"Met", b"Violated"))
        result = json.loads(files["outcomes.json"])
        self.assertEqual(result["transitions"], [dict(before=0, after=2, change="regression"),
                                                 dict(before=2, after=3, change="recovery")])
        self.assertEqual(result["totals"], dict(met=2, violated=2, unknown=1, unavailable=1))
        self.assertEqual([c["outcome"] for c in result["controls"]], ["violated", "unknown"])
        self.assertEqual(result["coverage"][0]["by_build"]["Ref"], dict(tests=2, attempts=3))
        self.assertEqual(result["coverage"][1]["by_build"]["New"], dict(tests=0, attempts=0))
        self.assertEqual([a["reactivated"] for a in result["timeline"]], [False, False, False, True])
        before, details = files["outcomes.md"].decode().split("<details>")
        self.assertIn("-  Position.Met\n+  Position.Violated", before)
        self.assertIn("После возврата", before)
        self.assertIn("Последняя проверка с включённой функцией", before)
        self.assertIn("1250 mm · `met`", before)
        self.assertIn("`move.limit` — нет наблюдений", before)
        self.assertIn("DEMO-14#/acceptance/3", details)
        self.assertIn("not_evaluated", details)
        self.assertIn("Другие попытки", details)
        self.assertIn("`unknown`", details)
        self.assertNotIn(result["timeline"][0]["activation"], before + details)

    def test_late_regression_on_rollback_or_third_build_drives_both_sketches(self):
        for build, name in ((0, "Ref"), (2, "Third")):
            with self.subTest(build=name):
                data = fixture([(0, "met"), (1, "unavailable"), (1, "met"), (build, "violated")])
                target(data).update(received=17, transferred=False)
                files = outcome_bundle(read(data))
                result = json.loads(files["outcomes.json"])
                summary = files["outcomes.md"].decode().split("<details>")[0]
                self.assertEqual(result["highlighted_transition"], result["transitions"][1])
                self.assertIn(f"Регрессия · `New` → `{name}`", summary)
                self.assertNotIn("Статус сохранился", summary)
                self.assertIn("| Servo | 17 mm | 1250 mm |", summary)
                self.assertIn("0 mm · `violated`", summary)
                self.assertEqual("Неудачный возврат" in summary, build == 0)
                self.assertIn(b"Servo.Mismatch\n  Position.Met", files["before.hc"])
                self.assertIn(b"Servo\n  Position.Violated", files["after.hc"])
                self.assertIn("-  Servo.Mismatch\n-  Position.Met\n+  Servo\n+  Position.Violated", summary)

    def test_every_regression_and_failed_return_survive_a_later_recovery(self):
        data = fixture([(0, "met"), (1, "met"), (0, "violated"), (1, "met"),
                        (2, "violated"), (0, "met"), (1, "unavailable")])
        files = outcome_bundle(read(data))
        summary, details = files["outcomes.md"].decode().split("<details>")
        self.assertIn("Регрессия · `New` → `Third`", summary)
        self.assertIn("Регрессии (2)", summary)
        self.assertIn("`New` → `Ref` (№3)", summary)
        self.assertIn("`New` → `Third` (№5)", summary)
        self.assertIn("Неудачный возврат к `Ref` (№3)", summary)
        self.assertIn("После возврата к `Ref` (№6)", summary)
        self.assertIn("1250 mm · `met`", summary)
        self.assertIn("| 7 | `New` | выкл", details)
        self.assertFalse(json.loads(files["outcomes.json"])["timeline"][-1]["reactivated"])

    def test_failed_return_can_keep_a_violation_without_a_second_regression(self):
        data = fixture([(0, "met"), (1, "violated"), (0, "violated")])
        summary = outcome_bundle(read(data))["outcomes.md"].decode().split("<details>")[0]
        self.assertIn("Регрессия · `Ref` → `New`", summary)
        self.assertIn("Неудачный возврат к `Ref` (№3)", summary)
        self.assertIn("0 mm · `violated`", summary)
        self.assertNotIn("Регрессии (2)", summary)

    def test_last_enabled_observation_can_be_unknown_or_absent(self):
        for sequence in ([(0, "met"), (1, "met"), (0, "unknown"), (0, "unavailable")],
                         [(0, "met"), (1, "unknown"), (1, "unavailable")],
                         [(0, "unavailable"), (1, "unavailable")]):
            with self.subTest(sequence=sequence):
                files = outcome_bundle(read(fixture(sequence)))
                summary = files["outcomes.md"].decode().split("<details>")[0]
                self.assertNotIn("Регрессия", summary)
                self.assertNotIn("Неудачный возврат", summary)
                if "before.hc" in files:
                    self.assertIn("`unknown`", summary)
                    self.assertIn(b"Position.Unknown", files["after.hc"])
                else:
                    self.assertIn("Нет проверок с включённой функцией", summary)

    def test_later_repeat_is_visible_even_without_another_build_transition(self):
        data = fixture([(0, "met"), (1, "violated"), (1, "unknown"), (0, "unavailable")])
        files = outcome_bundle(read(data))
        summary = files["outcomes.md"].decode().split("<details>")[0]
        self.assertIn("Регрессия · `Ref` → `New`", summary)
        self.assertIn("`unknown`", summary)
        self.assertNotIn("После возврата", summary)
        self.assertIn(b"Position.Violated", files["after.hc"])

    def test_oracle_is_independent_of_equal_readings_and_transfer(self):
        data = fixture()
        control = data["activations"][0]["obligations"][0]["attempts"][1]
        control.update(received=0, transferred=False, effect=1250, outcome="met", gap=None)
        self.assertIn(b"1250 | 0 | 1250 | `met` | `transfer_mismatch`", outcome_bundle(read(data))["outcomes.md"])
        target(data).update(effect=1250, gap="wrong_unit")
        self.assertEqual(compare(read(data))["transitions"][0]["change"], "regression")
        target(data).update(received=0, transferred=False, outcome="met", gap=None)
        # With no regression the latest transition is New → Ref. The
        # discrepancy belongs to New and must stay on its side of the diff.
        files = outcome_bundle(read(data))
        self.assertIn(b"Servo.Mismatch\n  Position.Met", files["before.hc"])
        self.assertIn(b"Servo\n  Position.Met", files["after.hc"])
        self.assertNotIn("Регрессия", files["outcomes.md"].decode())
        target(data).update(decision=0, transferred=True, decision_correct=False)
        self.assertIn(b"Target.Incorrect", outcome_bundle(read(data))["before.hc"])
        data["activations"].pop()
        self.assertIn(b"Target.Incorrect", outcome_bundle(read(data))["after.hc"])

    def test_unknown_disabled_and_no_pair_do_not_become_failure(self):
        data = fixture()
        target(data).update(outcome="unknown", effect=None)
        self.assertEqual([p["change"] for p in compare(read(data))["transitions"]], ["inconclusive"] * 2)
        data["activations"] = data["activations"][:2]
        files = outcome_bundle(read(data))
        self.assertEqual(set(files), {"outcomes.md", "outcomes.json"})
        self.assertIn("Нет двух", files["outcomes.md"].decode())
        self.assertIn("unavailable", files["outcomes.md"].decode())

    def test_previous_input_only_compares_addresses_within_a_passport(self):
        prior = fixture()
        prior["provenance"].update(commit="c"*40, passport_sha256="f"*64)
        prior["criteria"][0]["pointer"] = "/acceptance/9"
        prior["criteria"][1]["id"] = "retired"
        for activation in prior["activations"]:
            activation["obligations"][1]["criterion"] = "retired"
        current = read(fixture())
        result = compare(current, read(prior, "c"*40))
        delta = result["inventory_delta"]
        self.assertTrue(delta["passport_changed"])
        self.assertEqual([r["status"] for r in delta["criteria"]], ["added", "moved", "removed"])
        self.assertEqual(delta["criteria"][1]["before"], ("c"*40, "DEMO-14", "/acceptance/9"))
        self.assertEqual(result["transitions"], compare(current)["transitions"])
        prior.update(passport_id="other")
        with self.assertRaises(MeasurementError):
            compare(current, read(prior, "c"*40))

    def test_inconsistent_histories_fail_even_with_recomputed_digest(self):
        for change in (
                lambda d, a, v: d.update(admission="passed"),
                lambda d, a, v: d.update(notes="untrusted"),
                lambda d, a, v: d["provenance"].update(repository="other/repo"),
                lambda d, a, v: d["provenance"].update(commit="d"*40),
                lambda d, a, v: d["criteria"][1].update(pointer="/acceptance/1"),
                lambda d, a, v: d["focus"].update(effect_role="Servo"),
                lambda d, a, v: d["focus"].update(decision_role="Target\n  Fake"),
                lambda d, a, v: a[2].update(sequence=True),
                lambda d, a, v: a[3].update(id=a[0]["id"]),
                lambda d, a, v: a[1].update(artifact_sha256=d["builds"][0]["artifact_sha256"]),
                lambda d, a, v: a[2]["obligations"].pop(),
                lambda d, a, v: a[3]["obligations"][0].update(tests=3),
                lambda d, a, v: a[2]["obligations"][0]["attempts"][1].update(selected=True),
                lambda d, a, v: a[1]["obligations"][0]["attempts"][0].update(effect=0),
                lambda d, a, v: v.update(operation=a[0]["obligations"][0]["attempts"][0]["operation"]),
                lambda d, a, v: v.update(conditions_sha256="d"*64),
                lambda d, a, v: v.update(expected=1),
                lambda d, a, v: v.update(selected=False),
                lambda d, a, v: v.update(transferred=False),
                lambda d, a, v: v.update(effect=False),
                lambda d, a, v: v.update(outcome="unknown"),
                lambda d, a, v: v.update(effect=None)):
            data = fixture()
            change(data, data["activations"], target(data))
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                read(data)

    def test_decode_requires_exact_bytes_and_unambiguous_keys(self):
        raw = intake.encoded(fixture())
        with self.assertRaises(MeasurementError):
            outcome_history.decode(raw + b" ", sha(raw), REPO, REV)
        bad = b'{"trust":"provider_reported",' + raw[1:]
        with self.assertRaises(FeedbackError):
            outcome_history.decode(bad, sha(bad), REPO, REV)
        with self.assertRaises(MeasurementError):
            measurement_sources.check_profile({"profile": "speclink.outcome_history.v1"})

    def test_offline_cli_writes_private_bundle_and_validates_optional_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            raw = intake.encoded(fixture())
            doc = root / "history.json"
            doc.write_bytes(raw)
            doc.chmod(0o600)
            args = ["outcomes", "--input", str(doc), "--sha256", sha(raw), "--repository", REPO,
                    "--revision", REV, "--output-root", str(root / "results")]
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                measurement_replay.main(args)
            bundle = Path(output.getvalue().strip())
            self.assertEqual({f.name for f in bundle.iterdir()},
                             {"outcomes.json", "outcomes.md", "before.hc", "after.hc"})
            for path in bundle.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            if compiler := os.environ.get("HYPERREVIEW_TEST_COMPILER"):
                for name in ("before.hc", "after.hc"):
                    subprocess.run([compiler, "validate", bundle / name], check=True, capture_output=True)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                measurement_replay.main(args + ["--previous", str(doc)])
            doc.chmod(0o644)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                measurement_replay.main(args)
