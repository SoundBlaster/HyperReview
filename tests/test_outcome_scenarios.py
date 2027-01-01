import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from hyperreview import intake, measurement_replay, outcome_revision_preview, outcome_scenarios
from hyperreview.measurements import MeasurementError, sha
from hyperreview.outcome_revisions import compare_revisions
from test_outcome_history import REPO, REV, fixture, planned, read
from test_outcome_revisions import HEAD, independent


def sample(head=False):
    history = independent() if head else planned()
    history["activations"][2]["obligations"][0]["attempts"][1]["scenario_id"] = "monitor"
    pins = history["provenance"]
    attempts = {}
    for event in history["activations"]:
        for case in event["obligations"][0]["attempts"]:
            attempts[case["scenario_id"]] = dict(
                activation=event["id"], sequence=event["sequence"], build=event["build"],
                criterion="move.target", attempt=case["id"], scenario_id=case["scenario_id"],
                operation=case["operation"], journal_sha256=case["journal_sha256"],
                outcome=case["outcome"], effect=case["effect"])

    def rule(name, index, cases):
        return dict(id="MOTION-14-" + name.upper(), key="Axis.scenarios." + name,
                    acceptance=f"/acceptance/{index}", criteria=["move.target"], cases=cases,
                    title="Private title", steps=["Private instruction"])

    rows = [rule("position", 0, ["reference", "regression", "new-session"]),
            rule("rollBack", 2, ["restored", "reference", "regression", "flag-off"]),
            rule("documentation", 3, [])]
    rows[2]["criteria"].append("move.limit")
    node, passport, plan = "specs/demo.yaml", "Motion/passport.json", "Motion/plan.py"
    measured = {node: "sha256:" + pins["node_sha256"], passport: "sha256:" + pins["passport_sha256"],
                plan: "sha256:" + "c" * 64}
    sources = {"Profile/scenarios.json": "sha256:" + "d" * 64, "Motion/bindings.json": "sha256:" + "e" * 64,
               "Motion/contracts.json": "sha256:" + "f" * 64}
    catalog = dict(schemaVersion=1, namespace="Axis", profile="movement", host="Drive", member="move",
                   binding="position", probe="sensor", nodeID=history["node"], nodePath=node, nodeDigest=measured[node],
                   status="outlined", gate="none", passportID=history["passport_id"], passportPath=passport,
                   passportDigest=measured[passport], planPath=plan, planDigest=measured[plan],
                   criterion="move.target", criterionPointer="/acceptance/1",
                   mapDigest=sources["Profile/scenarios.json"], bindingsDigest=sources["Motion/bindings.json"],
                   contractsDigest=sources["Motion/contracts.json"], scenarios=rows)
    side = dict(schema="speclink.outcome_scenarios.v1", scope="local", trust="provider_reported",
                admission="not_evaluated", bdd_verdict="not_evaluated", provenance=pins,
                history_sha256=intake.digest(history), catalog_sha256=intake.digest(catalog),
                passport_id=history["passport_id"], node=history["node"], node_path=node, criteria=history["criteria"],
                measured_inputs=measured, catalog_inputs=sources, attempt_count=6,
                unmapped=[attempts["monitor"]], unobserved_criteria=["move.limit"],
                scenarios=[dict(id=row["id"], key=row["key"], acceptance=row["acceptance"],
                                criteria=row["criteria"].copy(), cases=row["cases"].copy(),
                                observations=[attempts[k].copy() for k in row["cases"]]) for row in rows])
    return history, side, catalog


class OutcomeScenarioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data if isinstance(data, bytes) else intake.encoded(data))
        path.chmod(0o600)
        return path

    def load(self, sample, revision=REV):
        data, side, catalog = sample
        history = read(data, revision)
        raw = side if isinstance(side, bytes) else intake.encoded(side)
        return outcome_scenarios.load(history, self.write("side", raw), sha(raw), self.write("catalog", catalog))

    def report(self, base, head):
        return compare_revisions(read(base[0]), read(head[0], HEAD), bdd=(self.load(base), self.load(head, HEAD)))

    def test_one_attempt_can_inform_multiple_scenarios_without_counting_twice(self):
        base, head = sample(), sample(True)
        for sample_data in (base, head):
            sample_data[2]["scenarios"][0]["steps"] = ["private first", "private second"]
            sample_data[1]["catalog_sha256"] = intake.digest(sample_data[2])
        for document in head[1:]:
            document["scenarios"].reverse()
            document["scenarios"][-1]["key"] = "Axis.scenarios.anotherSwiftName"
        head[1]["catalog_sha256"] = intake.digest(head[2])
        result = self.report(base, head)
        self.assertEqual(result["schema"], "hyperreview.outcome_diff.v2")
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["bdd_verdict"], "not_evaluated")
        self.assertEqual(result["trust"], "provider_reported")
        self.assertEqual(result["admission"], "not_evaluated")
        self.assertEqual(result["scope"], "local")
        self.assertEqual([len(pair["bdd"]) for pair in result["pairs"]], [2, 1, 2, 1])
        self.assertEqual(result["pairs"][0]["scenario_id"], "reference")
        self.assertEqual(result["pairs"][0]["bdd"], [dict(id="MOTION-14-POSITION", acceptance="/acceptance/0"),
                                                     dict(id="MOTION-14-ROLLBACK", acceptance="/acceptance/2")])
        self.assertEqual(result["base"]["timeline"][0]["bdd"], result["head"]["timeline"][0]["bdd"])
        details = result["base"]["bdd"]
        self.assertEqual(details["attempt_count"], 6)
        self.assertEqual(details["unmapped"], [base[1]["unmapped"][0]["attempt"]])
        self.assertEqual(details["unobserved_criteria"], ["move.limit"])
        self.assertEqual(details["scenarios"][2]["attempts"], [])
        md = outcome_revision_preview.render(result)
        self.assertIn("сценариев без прямой привязки к попыткам 1", md)
        self.assertIn("Без прямой привязки к попыткам — `MOTION-14-DOCUMENTATION`", md)
        self.assertNotIn("без наблюдений", md.lower())
        self.assertIn("| № | Код случая | ID сценария SpecGraph | Пункт |", md)
        self.assertEqual(md.count("| 1 | `reference` | `MOTION-14-POSITION` | `/acceptance/0` |"), 1)
        self.assertNotIn("Сценарий |", md)
        for visible in ("MOTION-14-POSITION", "MOTION-14-ROLLBACK", "/acceptance/0", "reference", "bdd_verdict"):
            self.assertIn(visible, md)
        internal = intake.digest(["Private title", ["private first", "private second"]])
        for hidden in ("Private title", "private first", "Private instruction", "Motion/plan.py", internal, "Axis.scenarios"):
            self.assertNotIn(hidden, md + json.dumps(result))
        self.assertNotIn("new-session", md + json.dumps(result["pairs"]))

    def test_same_node_digest_binds_title_and_ordered_steps_by_canonical_id(self):
        for changes in (dict(title="Another private title"), dict(steps=["second", "first"])):
            base, head = sample(), sample(True)
            # An unbound scenario is still a declaration of the same pinned node.
            for case in (base, head):
                case[2]["scenarios"][2]["steps"] = ["first", "second"]
            head[2]["scenarios"][2].update(changes)
            for case in (base, head):
                case[1]["catalog_sha256"] = intake.digest(case[2])
            with self.subTest(changes=changes), self.assertRaisesRegex(MeasurementError, "^contradictory_bdd_declaration$"):
                self.report(base, head)

    def test_new_node_revision_may_change_the_declaration_but_keeps_the_existing_guard(self):
        base, head = sample(), sample(True)
        history, side, catalog = head
        history["provenance"]["node_sha256"] = "d" * 64
        catalog["nodeDigest"] = "sha256:" + history["provenance"]["node_sha256"]
        side["measured_inputs"][catalog["nodePath"]] = catalog["nodeDigest"]
        catalog["scenarios"][0].update(title="A revised private title", steps=["a new step"])
        side.update(catalog_sha256=intake.digest(catalog), history_sha256=intake.digest(history))
        result = self.report(base, head)
        self.assertEqual(result["reasons"], ["node_sha256"])
        self.assertEqual(result["pairs"], [])

    def test_different_id_pointer_or_subset_is_not_comparable(self):
        for fields in (dict(id="OTHER-ID"), dict(acceptance="/acceptance/9"), dict(cases=["new-session"])):
            base, head = sample(), sample(True)
            for doc in head[1:]:
                doc["scenarios"][0].update(fields)
            if "cases" in fields:
                head[1]["scenarios"][0]["observations"] = head[1]["scenarios"][0]["observations"][-1:]
            head[1]["catalog_sha256"] = intake.digest(head[2])
            with self.subTest(fields=fields):
                result = self.report(base, head)
                self.assertEqual(result["status"], "not_comparable")
                self.assertEqual(result["reasons"], ["bdd_mismatch"])
                self.assertEqual(result["pairs"], [])
                text = outcome_revision_preview.render(result).split("<details>")[0]
                self.assertIn("различаются ID сценариев", text)
                self.assertIn("| 1 | base | `reference` | `MOTION-14-POSITION` |", text)
                self.assertIn("| 1 | head | `reference` | `MOTION-14-ROLLBACK` |", text)
                self.assertIn("MOTION-14-POSITION", text)
                self.assertIn("MOTION-14-ROLLBACK", text)
                self.assertIn(fields.get("id", fields.get("acceptance", "bdd_mismatch")), text)
                self.assertNotIn("регрессия", text)

    def test_empty_binding_on_either_or_both_sides_never_matches(self):
        for both in (False, True):
            base, head = sample(), sample(True)
            for _, side, catalog in ([base, head] if both else [head]):
                catalog["scenarios"][1]["cases"].remove("flag-off")
                row = side["scenarios"][1]
                row["cases"].remove("flag-off")
                side["unmapped"].insert(0, row["observations"].pop())
                side["catalog_sha256"] = intake.digest(catalog)
            result = self.report(base, head)
            self.assertEqual(result["reasons"], ["bdd_missing"])
            self.assertEqual(result["pairs"], [])
            self.assertEqual(result["head"]["timeline"][1]["bdd"], [])
            md = outcome_revision_preview.render(result)
            self.assertIn("нет привязки к сценарию", md)
            self.assertIn("| 2 | head | `flag-off` | ∅ | — |", md)

    def test_preserves_existing_guards(self):
        base, head = sample(), sample(True)
        side = head[1]
        side["provenance"]["policy_sha256"] = "a" * 64
        side["history_sha256"] = intake.digest(head[0])
        self.assertEqual(self.report(base, head)["reasons"], ["policy_sha256"])
        with self.assertRaises(MeasurementError):
            self.load((fixture(), side, head[2]))

    def test_reused_activations_and_local_selection_cannot_be_overridden_by_catalog(self):
        base, head = sample(), sample(True)
        event = head[0]["activations"][0]
        event["id"] = base[0]["activations"][0]["id"]
        head[1]["history_sha256"] = intake.digest(head[0])
        for row in head[1]["scenarios"]:
            for fact in row["observations"]:
                if fact["sequence"] == 0:
                    fact["activation"] = event["id"]
        with self.assertRaisesRegex(MeasurementError, "reused_history_evidence"):
            self.report(base, head)
        head = sample(True)
        event = head[0]["activations"][0]
        selected, control = event["obligations"][0]["attempts"]
        selected["selected"], control["selected"] = False, True
        event["selected_scenario_id"] = "new-session"
        head[1]["history_sha256"] = intake.digest(head[0])
        result = self.report(base, head)
        self.assertIn("scenario_id", result["reasons"])
        self.assertEqual(result["pairs"], [])

    def test_a_new_attempt_result_is_not_a_bdd_verdict(self):
        base, head = sample(), sample(True)
        case = head[0]["activations"][2]["obligations"][0]["attempts"][0]
        case.update(outcome="met", gap=None, effect=case["expected"])
        for row in head[1]["scenarios"]:
            for fact in row["observations"]:
                if fact["attempt"] == case["id"]:
                    fact.update(outcome="met", effect=case["expected"])
        head[1]["history_sha256"] = intake.digest(head[0])
        result = self.report(base, head)
        self.assertEqual(result["pairs"][2]["change"], "recovery")
        self.assertEqual(result["bdd_verdict"], "not_evaluated")
        self.assertEqual(result["admission"], "not_evaluated")
        self.assertEqual(len(result["pairs"][2]["bdd"]), 2)

    def test_no_repinned_sidecar_can_change_an_observation_or_coverage(self):
        for mutate in (
                lambda doc, row, attempt: doc.update(admission="granted"),
                lambda doc, row, attempt: doc.update(bdd_verdict="passed"),
                lambda doc, row, attempt: doc.update(history_sha256="d" * 64),
                lambda doc, row, attempt: doc.update(attempt_count=7),
                lambda doc, row, attempt: doc.update(unobserved_criteria=[]),
                lambda doc, row, attempt: doc["unmapped"].clear(),
                lambda doc, row, attempt: doc["unmapped"][0].update(outcome="met"),
                lambda doc, row, attempt: doc["provenance"].update(source_count=8.0),
                lambda doc, row, attempt: doc["provenance"].update(plan_sha256="f" * 64),
                lambda doc, row, attempt: doc["measured_inputs"].update({"Motion/plan.py": "sha256:" + "e"*64}),
                lambda doc, row, attempt: doc["catalog_inputs"].update({"Profile/scenarios.json": "sha256:" + "b"*64}),
                lambda doc, row, attempt: doc["scenarios"].pop(),
                lambda doc, row, attempt: doc["scenarios"][1]["observations"][1].update(effect=3),
                lambda doc, row, attempt: row.update(key="Axis.scenarios.swap"),
                lambda doc, row, attempt: row.update(id="FOREIGN"),
                lambda doc, row, attempt: row.update(acceptance="/acceptance/4"),
                lambda doc, row, attempt: row["criteria"].append("move.limit"),
                lambda doc, row, attempt: row["cases"].pop(),
                lambda doc, row, attempt: row["observations"].pop(),
                lambda doc, row, attempt: row["observations"].append(attempt),
                lambda doc, row, attempt: attempt.update(sequence=False),
                lambda doc, row, attempt: attempt.update(effect=False),
                lambda doc, row, attempt: attempt.update(journal_sha256="8" * 64),
                lambda doc, row, attempt: attempt.update(activation="9" * 64),
                lambda doc, row, attempt: attempt.update(build="New"),
                lambda doc, row, attempt: attempt.update(criterion="move.limit"),
                lambda doc, row, attempt: attempt.update(attempt="7" * 64),
                lambda doc, row, attempt: attempt.update(operation="4" * 64),
                lambda doc, row, attempt: attempt.update(scenario_id="reference"),
                lambda doc, row, attempt: attempt.update(outcome="met"),
                lambda doc, row, attempt: attempt.update(untrusted="extra")):
            history, side, catalog = sample()
            # Re-pin every mutation so this exercises the projection, not just the outer hash.
            row = side["scenarios"][0]
            mutate(side, row, row["observations"][2])
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(MeasurementError):
                self.load((history, side, catalog))

    def test_even_a_resealed_catalog_must_match_the_pinned_inventory_and_sources(self):
        for fields in (dict(schemaVersion=True), dict(status="unknown"), dict(gate="enforced"),
                       dict(nodeID="Else"), dict(passportID="fp.foreign"), dict(criterion="move.limit"),
                       dict(criterionPointer="/acceptance/0"), dict(nodePath="../demo.yaml"),
                       dict(nodeDigest="sha256:" + "0"*64), dict(passportDigest="sha256:" + "1"*64),
                       dict(planDigest="sha256:" + "2"*64), dict(mapDigest="sha256:" + "3"*64),
                       dict(contractsDigest="sha256:" + "4"*64), dict(bindingsDigest="sha256:" + "5"*64),
                       dict(unknown=True)):
            history, side, catalog = sample()
            catalog.update(fields)
            side["catalog_sha256"] = intake.digest(catalog)
            with self.subTest(fields=fields), self.assertRaises(MeasurementError):
                self.load((history, side, catalog))

    def test_node_metadata_is_bound_without_granting_an_admission(self):
        base, head = sample(), sample(True)
        for data in (base, head):
            data[2].update(status="reviewed", gate="review_pending")
            data[1]["catalog_sha256"] = intake.digest(data[2])
        result = self.report(base, head)
        self.assertEqual(result["admission"], "not_evaluated")
        self.assertEqual(result["bdd_verdict"], "not_evaluated")
        self.assertIn("MOTION-14-DOCUMENTATION", outcome_revision_preview.render(result))
        for update in (dict(status="outlined"), dict(gate="none")):
            data = sample(True)
            data[2].update(status="reviewed", gate="review_pending")
            data[2].update(update)
            data[1]["catalog_sha256"] = intake.digest(data[2])
            with self.subTest(update=update), self.assertRaises(MeasurementError):
                self.report(base, data)

    def test_bad_or_ambiguous_declarations_are_rejected_even_if_documents_agree(self):
        for fields in (dict(id="bad|field"), dict(id="MOTION-14-ROLLBACK"), dict(key="Axis.scenarios.rollBack"),
                       dict(key="foreign.scenarios.position"), dict(key="Axis.scenarios.bad()"),
                       dict(acceptance="/acceptance/01"), dict(criteria=["move.target", "foreign"]),
                       dict(cases=["reference", "reference"]), dict(cases=["foreign"])):
            history, side, catalog = sample()
            for document in (side, catalog):
                document["scenarios"][0].update(fields)
            side["catalog_sha256"] = intake.digest(catalog)
            with self.subTest(fields=fields), self.assertRaises(MeasurementError):
                self.load((history, side, catalog))
        history, side, catalog = sample()
        history["activations"][2]["obligations"][0]["attempts"][1]["scenario_id"] = "new-session"
        side["history_sha256"] = intake.digest(history)
        with self.assertRaisesRegex(MeasurementError, "ambiguous"):
            self.load((history, side, catalog))

    def test_cli_requires_six_private_pinned_inputs_before_writing(self):
        root = self.root / "result"
        args = ["outcome-diff", "--repository", REPO, "--output-root", str(root)]
        flags = []
        for name, (history, side, catalog) in (("base", sample()), ("head", sample(True))):
            args.extend([f"--{name}-input", str(self.write(name, history)), f"--{name}-sha256", intake.digest(history),
                         f"--{name}-sha", history["provenance"]["commit"]])
            flags.extend([f"--{name}-scenarios", str(self.write(name + "-bdd", side)),
                          f"--{name}-scenarios-sha256", intake.digest(side),
                          f"--{name}-catalog", str(self.write(name + "-catalog", catalog))])

        def refuse(tail):
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
                measurement_replay.main(args + tail)
            self.assertNotIn("Private title", errors.getvalue())
            self.assertFalse(root.exists())

        for i in range(0, len(flags), 2):
            refuse(flags[:i] + flags[i + 2:])
        for change in (dict(title="Private title replaced"), dict(steps=["Private instruction changed"])):
            _, side, catalog = sample(True)
            catalog["scenarios"][0].update(change)
            side["catalog_sha256"] = intake.digest(catalog)
            self.write("changed-catalog", catalog)
            self.write("changed-side", side)
            refuse(flags[:7] + [str(self.root / "changed-side"), "--head-scenarios-sha256",
                                intake.digest(side), "--head-catalog", str(self.root / "changed-catalog")])
        refuse(flags[:3] + ["d"*64] + flags[4:])
        refuse(flags[:1] + [flags[7]] + flags[2:3] + [flags[9]] + flags[4:])
        path = Path(flags[5])
        path.chmod(0o644)
        refuse(flags)
        path.chmod(0o600)
        raw = path.read_bytes()
        for content in (raw + b"\n", b"x" * (outcome_scenarios.LIMIT + 1), b'{"nodeID":false,' + raw[1:]):
            path.write_bytes(content)
            refuse(flags)
        path.write_bytes(raw)
        path = Path(flags[1])
        raw = path.read_bytes()
        for content in (b'{"trust":"provider_reported",' + raw[1:], b"["*1000, b"[" + raw + b"]"):
            path.write_bytes(content)
            refuse(flags[:3] + [sha(content)] + flags[4:])
        path.write_bytes(raw)
        original = path.with_name("side-original")
        path.rename(original)
        path.symlink_to(original)
        refuse(flags)
        path.unlink()
        original.rename(path)

        for extra in ([], flags):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                measurement_replay.main(args + extra)
            folder = Path(output.getvalue().strip())
            report = (folder / "outcome-diff.json").read_bytes()
            preview = (folder / "outcome-diff.md").read_bytes()
            if extra:
                self.assertEqual(json.loads(report)["schema"], "hyperreview.outcome_diff.v2")
                self.assertIn(b"MOTION-14-ROLLBACK", preview)
            else:
                plain = compare_revisions(read(sample()[0]), read(sample(True)[0], HEAD))
                self.assertEqual(plain["schema"], "hyperreview.outcome_diff.v1")
                self.assertEqual(report, intake.encoded(plain))
                self.assertEqual(preview, outcome_revision_preview.render(plain).encode())
