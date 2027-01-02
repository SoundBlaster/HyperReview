import contextlib
import io
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

from hyperreview import intake, measurement_replay, outcome_history, outcome_scenarios, player_journal, semantic_diff
from hyperreview.measurements import MeasurementError, sha
from hyperreview import resume_intent, resume_witness
from test_outcome_history import REV, planned


def frame(slot, ms, operation, time, media="clip-a"):
    tag = player_journal.TAGS[media]
    return dict(operation=operation, slot=slot, media=media, presentedTime=time, positionMS=ms,
                marker=f"{tag:06b}{ms // 100:010b}", droppedBeforePresentation=0)


def sample():
    data = planned()
    data.update(node=semantic_diff.NODE, feature="feature.player.resume", passport_id="fp.speclink.player.resume")
    position = semantic_diff.POSITION
    silent = "player.resume.handles-expired-token"
    data["criteria"] = [dict(id=position, pointer="/acceptance/0"), dict(id=silent, pointer="/acceptance/3")]
    data["focus"].update(criterion=position, unit="ms", feature_role="PlayerResume", decision_role="PositionSelection",
                         consumer_role="PlaybackDelivery", effect_role="FirstPresentedFrame")
    node, passport, plan = semantic_diff.SOURCES
    pins = data["provenance"]
    pins.update(repository="0al-spec/SpecLink", node_sha256=semantic_diff.SOURCES[node],
                passport_sha256=semantic_diff.SOURCES[passport], policy_sha256=semantic_diff.POLICY)
    catalog = dict(schemaVersion=1, namespace="ResumePosition", profile="resume", host="Player", member="resume",
                   binding="resume-position", probe="present", nodeID=data["node"], nodePath=node,
                   nodeDigest="sha256:" + pins["node_sha256"], status="outlined", gate="none",
                   passportID=data["passport_id"], passportPath=passport, passportDigest="sha256:" + pins["passport_sha256"],
                   planPath=plan, planDigest="sha256:" + semantic_diff.SOURCES[plan],
                   criterion=position, criterionPointer="/acceptance/0", scenarios=[])
    ids = itertools.count(101)

    def key():
        return str(UUID(int=next(ids)))

    run = key()
    pins["run"] = player_journal._identity(run)
    policy = dict(journal=("run activation attempt build enabled media apiMS prior mode operation source samples "
                           "calls frame handoff entryMS session later firstError laterError freshProcess").split(),
                  sample="operation call event after point code".split(), observerErrors=["noDisplay"])
    document = dict(format=2, run=run, dirty=False, commit=REV, policy=policy, sources=semantic_diff.SOURCES, history=[])
    pins.update(source_count=len(document["sources"]), sources_sha256=player_journal._digest(document["sources"]),
                policy_sha256=player_journal._digest(document["policy"]))
    journals = {}
    comparison = dict(attempts=[])
    for name, event in zip(player_journal.EPISODES, data["activations"], strict=True):
        activation = key()
        event["id"] = player_journal._identity(activation)
        cases = []
        document["history"].append(dict(id=activation, name=name, enabled=event["enabled"], build=event["build"],
                                        cases=cases))
        primary, control = event["obligations"]
        primary["criterion"], control["criterion"] = position, silent
        for claim in primary["attempts"]:
            code = claim["scenario_id"]
            if name == "enabled" and not claim["selected"]:
                code = claim["scenario_id"] = "lost"
            operation, attempt, call = key(), key(), key()
            journal = dict(session=key(), operation=operation, run=run, attempt=attempt, activation=activation,
                           build=event["build"], enabled=event["enabled"], media="clip-a", apiMS=42000, mode="normal",
                           freshProcess=True, samples=[], calls=0, source="disabled")
            claim.update(operation=player_journal._identity(operation), id=player_journal._identity(attempt),
                         expected=42000, effect=None)
            if event["enabled"]:
                journal.update(handoff="linked", entryMS=42000, calls=1, source="api")
                claim.update(decision=42000, received=42000)
                after = None
                for point, value in (("decision", 42000), ("input", 42000), ("output", 1)):
                    item = dict(operation=operation, event=key(), point=point, call=call, code=value, after=after)
                    journal["samples"].append(item)
                    after = item["event"]
                if claim["outcome"] != "unknown":
                    claim["effect"] = 42000 if claim["outcome"] == "met" else 0
                    journal["frame"] = frame("first", claim["effect"], operation, 1)
                # Put the only counterexample in an unselected control, outside REGRESSION.
                if not claim["selected"]:
                    journal["later"] = frame("later", 42000, operation, 2)
            conditions = dict(mode="normal", media="clip-a", apiMS=42000, prior=None, expected=dict(source="api", ms=42000))
            cases.append(dict(conditions, name=code, attempt=attempt))
            claim["conditions_sha256"] = player_journal._digest(conditions)
            claim["journal_sha256"] = player_journal._digest(journal)
            comparison["attempts"].append(dict(activation=activation, artifact=event["artifact_sha256"],
                                                 journal=claim["journal_sha256"], attempt=attempt,
                                                 operation=operation, outcome=claim["outcome"]))
            journals[code] = journal
    for case in ("reference", "regression", "restored", "flag-off", "lost"):
        catalog["scenarios"].append(dict(id="RESUME-" + case.upper(), key="ResumePosition.scenarios." + case.replace("-", ""),
                                         acceptance="/acceptance/1", criteria=[position], cases=[case],
                                         title="Private source", steps=["Untrusted step"]))
    pins["plan_sha256"] = player_journal._digest(document)
    data["focus"]["conditions_sha256"] = data["activations"][0]["obligations"][0]["attempts"][0]["conditions_sha256"]
    comparison["plan"] = pins["plan_sha256"]
    pins["evidence_sha256"] = player_journal._digest(comparison)
    return data, catalog, journals, document, comparison


class SemanticDiffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data, self.catalog, self.journals, self.plan, self.comparison = sample()
        self.pins = self.data["provenance"]
        # Substitute the synthetic policy and declaration contents only. Exercise actual joins and pins.
        policy = patch.object(semantic_diff, "POLICY", self.pins["policy_sha256"])
        policy.start()
        self.addCleanup(policy.stop)
        self.history = self.decode()
        rows = self.catalog["scenarios"]
        self.declarations = intake.digest({r["id"]: [r["acceptance"], r["criteria"], r["cases"],
                                                     intake.digest([r["title"], r["steps"]])] for r in rows})

    def decode(self):
        raw = intake.encoded(self.data)
        return outcome_history.decode(raw, sha(raw), self.pins["repository"], REV)

    def archive(self):
        def save(path, data):
            path.write_bytes((json.dumps(data, sort_keys=True, indent=2) + "\n").encode())
            path.chmod(0o600)

        save(self.root / "plan.json", self.plan)
        save(self.root / "outcomes.json", self.comparison)
        for event in self.plan["history"]:
            folder = self.root / event["name"]
            folder.mkdir(mode=0o700, exist_ok=True)
            for case in event["cases"]:
                save(folder / (case["name"] + ".json"), self.journals[case["name"]])

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(intake.encoded(data))
        path.chmod(0o600)
        return path

    def load(self, inputs=None):
        if inputs is None:
            inputs = semantic_diff.CATALOG_INPUTS[0]
        fields = {"scenarios.json": "mapDigest", "bindings.json": "bindingsDigest", "contracts.json": "contractsDigest"}
        for path, digest in inputs.items():
            self.catalog[fields[Path(path).name]] = digest
        projection = outcome_scenarios._projection(self.history, self.catalog, intake.digest(self.catalog), inputs)
        return outcome_scenarios.load(self.history, self.write("side", projection), intake.digest(projection),
                                      self.write("catalog", self.catalog), validate_catalog=semantic_diff.validate_catalog)

    def witness(self):
        operation = "285c3982-1c23-4941-9dbc-d68be9288a5c"
        prior = dict(media="clip-a", marker="1010100000000000", position_ms=0, presented_time=1.25)
        return dict(schema="speclink.resume_priority.v1", repository=self.pins["repository"], commit="b" * 40,
                    node=semantic_diff.NODE, node_sha256=self.pins["node_sha256"], criterion=semantic_diff.POSITION,
                    pointer="/acceptance/0", example_sha256=resume_witness.EXAMPLE_SHA256, artifact_sha256="7" * 64,
                    review="reviewed_example", run="9f4fde21-fa77-4e08-8dec-4313a357abad",
                    operation=operation, media="clip-a", api_ms=42000, expected_ms=dict(player_first=0, api_first=42000),
                    prior=prior, first=dict(prior, presented_time=1.46, operation=operation))

    def test_review_linkage_and_readings_follow_observations_not_selection(self):
        self.archive()
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            report = semantic_diff.review(self.history, self.load(), self.root)
        detail = report["review"]
        cases = {row["scenario_id"]: row for row in report["attempts"]}
        restart = cases["new-session"]
        self.assertEqual((restart["recorded"], restart["readings"]["selector"], restart["readings"]["combined"]),
                         ("violated", "met", "met"))
        self.assertEqual(restart["unchanged_first_requirement"], "violated")
        self.assertEqual(cases["lost"]["readings"]["selector"], "met")
        self.assertEqual(cases["lost"]["readings"]["adopted"], "unknown")
        self.assertNotIn("lost", detail["relations"]["selector"]["accepted_only_by_edit"])
        self.assertIn("regression", detail["relations"]["combined"]["unresolved"])
        self.assert_review_totals(report, "journals")
        self.assertEqual(detail["sources"]["alternative"], "proposed_not_confirmed")
        self.assertEqual(detail["sources"]["binding"]["criterion"], semantic_diff.POSITION)
        self.assertTrue(all(r["steps_sha256"] for r in detail["sources"]["binding"]["scenarios"]))
        self.assertIn("first_presentation_unobserved", detail["missing"])
        self.assertEqual(report["bdd_verdict"], "not_evaluated")
        self.assertEqual(report["admission"], "not_evaluated")

    def assert_review_totals(self, report, origin, extra=0):
        detail = report["review"]
        self.assertEqual(report["observations"], origin)
        self.assertEqual(report["attempt_count"], 6)
        self.assertNotIn("observations", detail)
        self.assertEqual(detail["retained_attempts"], 6)
        self.assertEqual(detail["attempt_count"], 6 + extra)
        self.assertEqual(detail["enabled_attempts"], 5 + extra)
        self.assertEqual(detail["unavailable_attempts"], 1)
        self.assertEqual(detail["observed_first_frames"], 4 + extra)
        self.assertEqual(detail["unknown_first_frames"], 1)
        markdown = semantic_diff.render(report)
        self.assertIn("Первый ±500 мс | Любой ±500 мс | Первый без допуска | Сначала API | Любой без допуска", markdown)
        self.assertNotIn("только First с приоритетом", markdown)

    def test_history_reuses_only_entailed_first_findings_and_keeps_failure_causes_open(self):
        # Same numeric position as the target. History has neither clip identity nor later frames.
        claim = self.data["activations"][0]["obligations"][0]["attempts"][1]
        claim["effect"] = claim["expected"]
        self.history = self.decode()
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            report = semantic_diff.review(self.history, self.load())
        cases = {r["scenario_id"]: r for r in report["attempts"]}
        for name in ("new-session", "regression"):
            failed = cases[name]
            self.assertEqual((failed["recorded"], failed["readings"]["tolerance"]), ("violated", "violated"))
            self.assertEqual(failed["readings"]["selector"], "unknown")
            self.assertEqual(failed["readings"]["combined"], "unknown")
            self.assertEqual(failed["readings"]["position"], "unknown")
            self.assertEqual(failed["reason"], "history_only")
            self.assertNotIn("frames", failed)
            self.assertNotIn("witness", failed)
        self.assertEqual(cases["reference"]["readings"]["tolerance"], "met")
        self.assertEqual(cases["lost"]["readings"]["tolerance"], "unknown")
        self.assertEqual(cases["flag-off"]["readings"]["tolerance"], "unavailable")
        changed = report["review"]["sources"]["binding"]["affected"]
        self.assertEqual(changed["position"], ["target_source"])
        self.assertEqual(changed["combined"], ["presentation", "tolerance"])
        self.assertNotIn("target_source", changed["selector"])

    def test_synthetic_direction_controls_stay_outside_observations(self):
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            detail = semantic_diff.review(self.history, self.load())["review"]
        relations = detail["relations"]
        self.assertEqual(relations["selector"]["deltas"], {"selector": ["first", "any"]})
        self.assertEqual(relations["tolerance"]["deltas"], {"inclusive_ms": [500, 0]})
        self.assertEqual(relations["position"]["deltas"], {"priority": ["player", "api"]})
        self.assertEqual(relations["combined"]["deltas"], dict(selector=["first", "any"], inclusive_ms=[500, 0]))
        controls = {r["scenario_id"]: r["readings"] for r in detail["controls"]}
        self.assertEqual(controls["inclusive_limit"]["combined"], "violated")
        self.assertEqual(controls["inclusive_limit"]["adopted"], "met")
        self.assertEqual(controls["inclusive_limit"]["tolerance"], "violated")
        self.assertEqual(controls["limit_open"]["combined"], "unknown")
        self.assertEqual(controls["limit_open"]["adopted"], "met")
        self.assertEqual(controls["limit_open"]["tolerance"], "violated")
        self.assertEqual(controls["restart"]["adopted"], "violated")
        self.assertEqual(controls["restart"]["combined"], "met")
        self.assertEqual(controls["first_unobserved"]["adopted"], "unknown")
        self.assertEqual(controls["first_unobserved"]["combined"], "met")
        self.assertEqual(controls["open_window"]["selector"], "unknown")
        self.assertEqual(detail["priority_example"]["state"], "unexecuted")
        self.assertIsNone(detail["targeted"])
        self.assertEqual(detail["replay_added"], 0)

    def test_equal_known_and_saved_times_are_distinct_from_missing_inputs(self):
        journal = self.journals["new-session"]
        journal["prior"] = frame("prior", 42000, str(UUID(int=700)), 0.5)
        journal["source"] = "player"
        case = self.plan["history"][0]["cases"][1]
        case["prior"] = dict(media="clip-a", positionMS=42000)
        case["expected"] = dict(source="player", ms=42000)
        claim = self.data["activations"][0]["obligations"][0]["attempts"][1]
        conditions = {k: case[k] for k in ("mode", "media", "apiMS", "prior", "expected")}
        claim["conditions_sha256"] = player_journal._digest(conditions)
        claim["journal_sha256"] = player_journal._digest(journal)
        self.pins["plan_sha256"] = self.comparison["plan"] = player_journal._digest(self.plan)
        self.comparison["attempts"][1]["journal"] = claim["journal_sha256"]
        self.pins["evidence_sha256"] = player_journal._digest(self.comparison)
        self.history = self.decode()
        self.archive()
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            bdd = self.load()
            retained = semantic_diff.review(self.history, bdd, self.root)["review"]
            export = semantic_diff.review(self.history, bdd)["review"]
        for review in (retained, export):
            self.assertEqual(review["priority_example"]["state"], "unexecuted")
            self.assertEqual(review["retained_position_search"]["result"], "no_distinguishing_observation")
        visible = retained["retained_position_search"]["inputs"]
        self.assertEqual(visible["agree"], ["new-session"])
        self.assertEqual(visible["missing"], [])
        self.assertEqual(visible["differ"], [])
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            sample = semantic_diff.review(self.history, bdd, self.root, position_attempts=[claim["id"]])
        scoped = sample["review"]["position_scope"]["retained"]
        self.assertEqual(scoped["inputs"]["agree"], ["new-session"])
        self.assertEqual(scoped["inputs"]["missing"], [])
        self.assertEqual(scoped["attempt_count"], 1)
        self.assertEqual(sample["review"]["priority_example"]["state"], "unexecuted")
        exported = export["retained_position_search"]["inputs"]
        self.assertIn("new-session", exported["missing"])
        self.assertEqual(exported["agree"], [])

    def test_local_priority_probe_filter_keeps_full_witness_and_replay_stable(self):
        case = self.plan["history"][0]["cases"][1]
        journal = self.journals["new-session"]
        case["prior"] = dict(media="clip-a", positionMS=0)
        case["expected"] = dict(source="player", ms=0)
        journal["prior"] = frame("prior", 0, str(UUID(int=863)), 0.5)
        claim = self.data["activations"][0]["obligations"][0]["attempts"][1]
        claim.update(expected=0, outcome="met", gap=None, decision_correct=False)
        conditions = {k: case[k] for k in ("mode", "media", "apiMS", "prior", "expected")}
        claim["conditions_sha256"] = player_journal._digest(conditions)
        claim["journal_sha256"] = player_journal._digest(journal)
        self.pins["plan_sha256"] = self.comparison["plan"] = player_journal._digest(self.plan)
        self.comparison["attempts"][1].update(journal=claim["journal_sha256"], outcome="met")
        self.pins["evidence_sha256"] = player_journal._digest(self.comparison)
        self.history = self.decode()
        self.archive()
        projection = self.load()
        probe = self.witness()
        observation = resume_witness.load(self.history, self.write("swift", probe), intake.digest(probe),
                                          resume_witness.EXAMPLE_SHA256)
        reference = self.data["activations"][0]["obligations"][0]["attempts"][0]["id"]
        restored = self.data["activations"][-1]["obligations"][0]["attempts"][0]["id"]
        disabled = self.data["activations"][1]["obligations"][0]["attempts"][0]["id"]
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            complete = semantic_diff.review(self.history, projection, self.root)
            selected = semantic_diff.review(self.history, projection, self.root, position_attempts=[restored, reference])
            after = semantic_diff.review(self.history, projection, self.root, position_attempts=[reference, restored],
                                         witness=observation)
            again = semantic_diff.review(self.history, projection, self.root, position_attempts=[restored, reference],
                                         witness=observation)
            for invalid in ([], [reference, reference], [reference, disabled], [reference[:12]], ["1" * 64]):
                with self.subTest(n=len(invalid)), self.assertRaises(MeasurementError):
                    semantic_diff.review(self.history, projection, self.root, position_attempts=invalid)
            with self.assertRaises(MeasurementError):
                semantic_diff.review(self.history, projection, position_attempts=[reference])
        self.assertEqual(complete["review"]["priority_example"]["state"], "already_distinguished")
        self.assertEqual(complete["attempts"], selected["attempts"])
        self.assertEqual(complete["counterexamples"], selected["counterexamples"])
        self.assertEqual(complete["review"]["relations"], selected["review"]["relations"])
        scoped = selected["review"]
        self.assertEqual(scoped["priority_example"]["state"], "unexecuted")
        self.assertEqual(scoped["retained_position_search"]["accepted_only_by_original"], ["new-session"])
        sample = scoped["position_scope"]["retained"]
        self.assertEqual(sample["attempt_count"], 2)
        self.assertEqual([i["attempt"] for i in sample["attempts"]], [reference, restored])
        self.assertEqual(sample["result"], "no_distinguishing_observation")
        self.assertIn("new-session", semantic_diff.render(selected))
        self.assertEqual(again, after)
        self.assertEqual(after["review"]["position_scope"]["retained"], sample)
        self.assertEqual(after["review"]["position_scope"]["with_targeted"]["attempt_count"], 3)
        self.assert_review_totals(complete, "journals")
        self.assert_review_totals(after, "journals", extra=1)
        self.assertEqual(after["review"]["retained_position_search"], scoped["retained_position_search"])

    def test_intent_sidecar_is_scoped_and_can_never_supply_approval(self):
        entries = [dict(id=name, speaker=speaker, revision=revision, source_sha256=sha(name.encode()))
                   for name, speaker, revision in resume_intent.ORIGINS]
        projection = dict(schema="speclink.resume_intent.v1", node=semantic_diff.NODE,
                          node_sha256=self.pins["node_sha256"], criterion=semantic_diff.POSITION,
                          pointer=semantic_diff.POINTER, entries=entries)

        def inspect(item):
            return resume_intent.load(self.history, self.write("intent", item), intake.digest(item))

        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            baseline = semantic_diff.review(self.history, self.load())
            report = semantic_diff.review(self.history, self.load(), intent=inspect(projection))
        self.assertEqual(baseline["attempts"], report["attempts"])
        self.assertEqual(baseline["review"]["sources"]["intent"]["status"], "unavailable")
        self.assertEqual(report["review"]["sources"]["intent"]["entries"], entries)
        self.assertEqual(report["review"]["meaning"], "pending_owner")
        self.assertNotIn("Опубликовано владельцем", semantic_diff.render(report))
        with self.assertRaises(MeasurementError):
            resume_intent.load(self.history, self.write("intent", projection), "b" * 64)
        for change in (dict(pointer="/acceptance/1"), dict(entries=entries[::-1]), dict(entries=entries[:-1]),
                       dict(approval="yes"), dict(entries=[dict(entries[0], speaker="agent"), *entries[1:]]),
                       dict(entries=[dict(entries[0], excerpt="Private words"), *entries[1:]]),
                       dict(entries=[dict(entries[0], source_sha256="stale"), *entries[1:]])):
            with self.subTest(keys=list(change)), self.assertRaises((MeasurementError, ValueError)):
                inspect(dict(projection, **change))

    def test_witness_review_binding_and_scoped_markers(self):
        record = self.witness()

        def load(entry, reviewed=resume_witness.EXAMPLE_SHA256):
            return resume_witness.load(self.history, self.write("witness.json", entry), intake.digest(entry), reviewed)

        with self.assertRaises(MeasurementError):
            load(record, "e" * 64)
        with self.assertRaises(MeasurementError):
            resume_witness.load(self.history, self.write("witness.json", record), "a" * 64, resume_witness.EXAMPLE_SHA256)
        self.pins["run"] = player_journal._identity(record["run"])
        self.history = self.decode()
        with self.assertRaises(MeasurementError):
            load(record)
        record["run"] = "ee1ecf80-c9e8-475f-becd-d8b8a0733fd9"
        for change in (dict(review="pending"), dict(reviewed=True), dict(pointer="/acceptance/1"),
                       dict(node_sha256="7" * 64), dict(example_sha256="c" * 64), dict(api_ms=0),
                       dict(expected_ms=dict(api_first=42000, player_first=False)),
                       dict(prior=dict(record["prior"], media="clip-b")),
                       dict(first=dict(record["first"], operation=record["run"])),
                       dict(first=dict(record["first"], presented_time=1)),
                       dict(first=dict(record["first"], position_ms=42000)),
                       dict(first=dict(record["first"], position_ms=False))):
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                load(dict(record, **change))
        self.assertEqual(load(record)["frames"][0]["ms"], 0)
        # Wrong presented video is scoped evidence of a violation, not foreign-operation data.
        actual = dict(record["first"], media="clip-b", marker=f"{player_journal.TAGS['clip-b']:06b}{0:010b}")
        mismatched = load(dict(record, first=actual))
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            report = semantic_diff.review(self.history, self.load(), witness=mismatched)
        readings = report["review"]["targeted"]["readings"]
        self.assertEqual((readings["adopted"], readings["position"], readings["selector"]),
                         ("violated", "violated", "unknown"))

    def test_priority_preview_and_reviewed_swift_cli_replay_are_separate(self):
        projection = self.load()
        args = ["semantic-diff", "--repository", self.pins["repository"], "--revision", REV,
                "--input", str(self.write("history", self.data)), "--sha256", self.history.digest,
                "--scenarios", str(self.root / "side"), "--scenarios-sha256", projection.report["scenarios_sha256"],
                "--catalog", str(self.root / "catalog"), "--output-root", str(self.root / "results")]

        def execute(*options):
            output = io.StringIO()
            with patch.object(semantic_diff, "DECLARATIONS", self.declarations), contextlib.redirect_stdout(output):
                measurement_replay.main(args + list(options))
            folder = Path(output.getvalue().strip())
            return folder, json.loads((folder / "semantic-diff.json").read_text())

        before_dir, before = execute()
        source = (before_dir / "resume-priority.swift").read_bytes()
        self.assertEqual(sha(source), resume_witness.EXAMPLE_SHA256)
        self.assertEqual(before["review"]["priority_example"]["expectations_ms"], dict(player_first=0, api_first=42000))
        self.archive()
        attempt = before["attempts"][0]["attempt"]
        logs = ["--journal-root", str(self.root)]
        # Archives are read-only, use a sibling evidence directory for this invocation.
        recording = self.root / "recording"
        recording.mkdir(mode=0o700)
        for name in ("plan.json", "outcomes.json", *player_journal.EPISODES):
            (self.root / name).rename(recording / name)
        logs[1] = str(recording)
        _, local = execute(*logs, "--position-attempt", attempt)
        self.assertEqual(local["review"]["position_scope"]["retained"]["attempt_count"], 1)
        for bad in (["--position-attempt", attempt], [*logs, "--position-attempt", attempt + "d"],
                    [*logs, "--position-attempt", attempt, "--position-attempt", attempt]):
            capture = io.StringIO()
            with contextlib.redirect_stderr(capture), self.assertRaises(SystemExit):
                execute(*bad)
            self.assertNotIn(str(recording), capture.getvalue())
            self.assertNotIn(attempt, capture.getvalue())
        record = self.witness()
        flags = ["--witness", str(self.write("swift", record)), "--witness-sha256", intake.digest(record),
                 "--reviewed-example-sha256", sha(source)]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            execute(*flags[:4])
        after_dir, after = execute(*flags)
        _, again = execute(*flags)
        self.assertEqual(after, again)
        self.assertEqual(before["attempts"], after["attempts"])
        self.assert_review_totals(before, "history")
        self.assert_review_totals(after, "history", extra=1)
        self.assertEqual(after["review"]["replay_added"], 0)
        separate = after["review"]["targeted"]
        self.assertEqual((separate["readings"]["adopted"], separate["readings"]["position"]), ("met", "violated"))
        self.assertIsNone(separate["recorded"])
        self.assertNotIn(record["run"], json.dumps(after))
        self.assertFalse((after_dir / "resume-priority.swift").exists())

    def test_report_preserves_the_reviewed_catalog_inputs(self):
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            for inputs in semantic_diff.CATALOG_INPUTS:
                with self.subTest(inputs=inputs):
                    report = semantic_diff.review(self.history, self.load(inputs))
                    self.assertEqual(report["declaration"]["catalog_inputs"], inputs)
                    self.assertEqual(report["catalog_sha256"], intake.digest(self.catalog))

    def test_rejects_mixed_or_foreign_sources_even_with_recomputed_sidecar(self):
        original, forwarded = semantic_diff.CATALOG_INPUTS
        bindings = "Experiments/OutcomeGeneration/bindings.json"
        contracts = "Experiments/OutcomeGeneration/contracts.json"
        for inputs in (original | {bindings: forwarded[bindings]}, original | {contracts: forwarded[contracts]},
                       *[forwarded | {path: "sha256:" + "a" * 64} for path in forwarded],
                       {"Other/" + Path(path).name: value for path, value in forwarded.items()}):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(MeasurementError, "foreign_resume_binding"):
                self.load(inputs)

    def test_complete_synthetic_windows_and_open_coverage(self):
        frames = list(itertools.product((True, False), (0, 41499, 41500, 42000, 42500, 42501)))
        counts = {}
        for length in (1, 2):
            for window in itertools.product(frames, repeat=length):
                observations = [dict(slot=slot, same_media=same, ms=ms)
                                for (same, ms), slot in zip(window, ("first", "later"))]
                pair = semantic_diff.compare(42000, observations, complete=True)[:2]
                counts[pair] = counts.get(pair, 0) + 1
                if pair[1] == "violated":
                    self.assertEqual(semantic_diff.compare(42000, observations)[1], "unknown")
        self.assertEqual(counts, {("met", "met"): 39, ("violated", "met"): 27, ("violated", "violated"): 90})

    def test_player_zero_survives_wrong_decision_and_foreign_prior_cannot_set_target(self):
        journal = self.journals["reference"]
        operation = str(UUID(int=777))
        for media, target, source in (("clip-a", 0, "player"), ("clip-b", 42000, "api")):
            prior = frame("prior", 0, operation, 0.5, media)
            case = dict(apiMS=42000, media="clip-a", prior=dict(media=media, positionMS=0),
                        expected=dict(source=source, ms=target))
            attempt = dict(expected=target, operation=player_journal._identity(journal["operation"]))
            self.assertEqual(player_journal._target(case, dict(journal, prior=prior), attempt, set())[0], source)
            with self.assertRaises(MeasurementError):
                player_journal._target(case, dict(journal, prior=prior), attempt, {player_journal._identity(operation)})
        self.assertEqual(semantic_diff.compare(0, [dict(slot="first", same_media=False, ms=0),
                                                   dict(slot="later", same_media=True, ms=0)]),
                         ("violated", "met", "later"))

    def test_scan_all_attempts_and_keep_missing_first_separate(self):
        projection = self.load()
        self.archive()
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            report = semantic_diff.review(self.history, projection, self.root)
            export = semantic_diff.review(self.history, projection)
        self.assertEqual(report["counterexamples"], ["new-session"])
        self.assertEqual(report["attempt_count"], 6)
        self.assertEqual(export["counterexamples"], [])
        rows = {r["scenario_id"]: r for r in report["attempts"]}
        self.assertEqual((rows["lost"]["first"], rows["lost"]["any_frame"]), ("unknown", "met"))
        self.assertEqual(rows["regression"]["any_frame"], "unknown")
        self.assertEqual(rows["flag-off"]["any_frame"], "unavailable")
        self.assertEqual(rows["new-session"]["bdd"], [])
        rendered = semantic_diff.render(report)
        history_only = semantic_diff.render(export)
        self.assertIn(semantic_diff.SPEC_REVISION, rendered)
        self.assertIn(semantic_diff.PROPOSAL_REVISION, rendered)
        self.assertIn("Для них результат First неизвестен", rendered)
        self.assertNotIn("Для них результат First неизвестен", history_only)
        self.assertIn("нужен журнал", history_only)
        raw = rendered + json.dumps(report)
        for token in ("Private source", "Untrusted step", str(self.root), self.pins["run"],
                      self.journals["reference"]["session"]):
            self.assertNotIn(token, raw)

    def test_unresolved_bindings_and_rewritten_rules_are_rejected(self):
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            self.catalog["scenarios"][0]["steps"].append("Substituted step")
            with self.assertRaises(MeasurementError):
                semantic_diff.review(self.history, self.load())
            self.catalog["scenarios"][0]["steps"].pop()
        self.catalog["member"] = "start"
        with self.assertRaises(MeasurementError):
            self.load()
        self.catalog["member"] = "resume"
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations):
            self.data["focus"]["consumer_role"] = "Foreign"
            with self.assertRaises(MeasurementError):
                semantic_diff.review(self.decode(), self.load())
            self.data["focus"]["consumer_role"] = "PlaybackDelivery"
            self.data["activations"][0]["obligations"][0]["attempts"][0]["effect"] = 0
            self.history = self.decode()
            with self.assertRaises(MeasurementError):
                semantic_diff.review(self.history, self.load())

    def test_policy_rejects_extra_observations_and_foreign_errors_even_with_updated_pins(self):
        claim = self.data["activations"][0]["obligations"][0]["attempts"][0]
        journal = self.journals["reference"]

        def replay(change):
            changed = dict(journal, **change)
            self.journals["reference"] = changed
            claim["journal_sha256"] = player_journal._digest(changed)
            self.comparison["attempts"][0]["journal"] = claim["journal_sha256"]
            self.pins["evidence_sha256"] = player_journal._digest(self.comparison)
            self.archive()
            return list(player_journal.read(self.root, self.decode(), semantic_diff.SOURCES))

        samples = journal["samples"]
        rejected = [*samples[:2], dict(samples[2], code=0)]
        self.assertEqual(len(replay(dict(samples=rejected, laterError="noDisplay"))), 6)
        for change in (dict(secondFrame=journal["frame"]),
                       dict(samples=[dict(samples[0], extra=True), *samples[1:]]),
                       dict(samples=rejected, laterError="foreignError")):
            with self.subTest(fields=list(change)), self.assertRaisesRegex(MeasurementError, "foreign_player_observation"):
                replay(change)

    def test_archive_binding_pins_and_process_identity(self):
        first = self.data["activations"][0]["obligations"][0]["attempts"][0]
        journal = self.journals["reference"]
        for change in (dict(session=self.journals["new-session"]["session"]), dict(operation=journal["session"]),
                       dict(activation=journal["session"]), dict(run=journal["session"]), dict(apiMS=True)):
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                self.journals["reference"] = dict(journal, **change)
                first["journal_sha256"] = player_journal._digest(self.journals["reference"])
                self.comparison["attempts"][0]["journal"] = first["journal_sha256"]
                self.pins["evidence_sha256"] = player_journal._digest(self.comparison)
                self.archive()
                list(player_journal.read(self.root, self.decode(), semantic_diff.SOURCES))
        self.journals["reference"] = journal
        self.archive()
        with self.assertRaises(MeasurementError):
            list(player_journal.read(self.root, self.decode(), semantic_diff.SOURCES))

    def test_rebound_build_cannot_lend_its_frames(self):
        self.archive()
        foreign = self.data["builds"][0]
        foreign["artifact_sha256"] = "9" * 64
        for event in self.data["activations"]:
            if event["build"] == foreign["id"]:
                event["artifact_sha256"] = foreign["artifact_sha256"]
        with self.assertRaises(MeasurementError):
            list(player_journal.read(self.root, self.decode(), semantic_diff.SOURCES))

    def test_foreign_slots_operations_markers_and_reversed_times(self):
        journal = self.journals["new-session"]
        claim = self.data["activations"][0]["obligations"][0]["attempts"][1]
        case = dict(prior=None, media="clip-a", apiMS=42000, expected=dict(ms=42000, source="api"))
        for change in [dict(operation=journal["session"]), dict(slot="first"), dict(presentedTime=1),
                       dict(presentedTime=0.5), dict(marker="0"*16), dict(positionMS=False), dict(media="clip-b")]:
            foreign = dict(journal, later=dict(journal["later"], **change))
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                player_journal._observe(foreign, case, claim, True, set())
        ids = set()
        player_journal._observe(journal, case, claim, True, ids)
        with self.assertRaises(MeasurementError):
            player_journal._observe(journal, case, claim, True, ids)

    def test_cli_reads_pinned_history_only_and_fails_closed_on_foreign_archive(self):
        projection = self.load()
        args = ["semantic-diff", "--repository", self.pins["repository"], "--revision", REV,
                "--input", str(self.write("history", self.data)), "--sha256", self.history.digest,
                "--scenarios", str(self.root / "side"), "--scenarios-sha256", projection.report["scenarios_sha256"],
                "--catalog", str(self.root / "catalog"), "--output-root", str(self.root / "output")]
        with patch.object(semantic_diff, "DECLARATIONS", self.declarations), contextlib.redirect_stdout(io.StringIO()):
            measurement_replay.main(args)
            self.archive()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                measurement_replay.main(args + ["--journal-root", str(self.root)])
            foreign = self.root / "foreign"
            foreign.mkdir(mode=0o700)
            self.write("foreign/plan.json", dict(format=2))
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
                measurement_replay.main(args + ["--journal-root", str(foreign)])
            self.assertNotIn(str(self.root), errors.getvalue())
            self.assertIn("Omit --journal-root", errors.getvalue())
        result, = (self.root / "output").glob("*/semantic-diff.json")
        self.assertEqual(json.loads(result.read_text())["observations"], "history")
        self.assertTrue(result.with_suffix(".md").exists())
