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
