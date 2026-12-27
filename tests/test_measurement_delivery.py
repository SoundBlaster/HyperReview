import json
from pathlib import Path
import plistlib
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from hyperreview import (ci_observations, intake, measurement_delivery as delivery,
                         measurement_sources as sources, measurement_worker as scheduler,
                         publication, publication_worker as publisher, tracking, worker)
from hyperreview.measurements import (STATIC, MeasurementError, render_suffix, sha)
from test_criterion_outcomes import paired
from test_feedback import make_bundle
from test_measurements import (BASE, HEAD, REPO, EXAMPLE, BlobAPI, archive, experiment,
                               projection, reports)
from test_model_contract import pack, source
from test_publication import FakeGitHub, RecordingWriter, confirmed_receipt


PROFILE = dict(profile=STATIC, display="project_and_functions.v1", contract_digest="f"*64,
               analyzer_sha="e"*40, branch="main", workflow=".github/workflows/metrics.yml")
GATE = f"https://github.com/{REPO}/pull/42#discussion_r42"


class GitHub(FakeGitHub):
    def __init__(self):
        super().__init__()
        self.pr["base_sha"] = BASE
        self.deadline = time.monotonic() + 60
        self.raw = archive(reports())
        self.blobs = BlobAPI()
        self.artifacts = [dict(id=23, name=f"specificationmetrics-pr-42-{HEAD}-1", expired=False,
                               digest="sha256:" + sha(self.raw), size_in_bytes=len(self.raw),
                               workflow_run=dict(id=10, head_branch="main", head_sha=BASE))]
        self.run = dict(id=10, event="workflow_run", head_branch="main", head_sha=BASE,
                        status="completed", conclusion="success", path=PROFILE["workflow"],
                        repository=REPO, head_repository=REPO, run_attempt=1)

    def get(self, endpoint, query="."):
        if "/git/" in endpoint:
            return self.blobs.get(endpoint)
        if endpoint.endswith("/actions/artifacts?per_page=100"):
            return self.artifacts
        if endpoint.endswith("/actions/runs/10"):
            return self.run
        if endpoint.endswith("/pulls/comments/42"):
            return dict(id=42, html_url=GATE, pull_request_url=f"https://api.github.com/repos/{REPO}/pulls/42",
                        user=intake.AUTHOR, body="<!-- hyperreview:review-gate:v1:abc -->",
                        path="test.py", line=1, commit_id=HEAD)
        return super().get(endpoint, query)


class LateMeasurements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "publisher"
        self.root.mkdir(mode=0o700)
        self.state = self.base / "broker"
        self.extra = self.base / "extra"
        self.api = GitHub()
        self.writer = RecordingWriter(self.api)
        self.publisher = dict(state_root=str(self.root), publication_state_root=str(self.state),
                              repositories=[REPO], mode="comment")
        self.publisher_path = self.base / "publisher.json"
        self.publisher_path.write_bytes(intake.encoded(self.publisher))
        self.publisher_path.chmod(0o600)
        self.path = self.base / "config.json"
        self.config = dict(schema=scheduler.SCHEMA, mode="update_existing", repository=REPO,
                           profiles=[PROFILE], published_since=int(time.time())-600,
                           publication_config=str(self.publisher_path), state_root=str(self.extra),
                           publication_config_sha256=sha(self.publisher_path.read_bytes()))
        self.configure()
        settings = (self.publisher, {"state_root": str(self.base / "preview")})
        for mock in (patch.object(publisher, "load_config", return_value=settings),
                     patch.object(publisher, "_api", return_value=self.api),
                     patch.object(publication, "GitHubPublisher", return_value=self.writer),
                     patch.object(sources, "_download", return_value=self.api.raw)):
            mock.start()
            self.addCleanup(mock.stop)
        self.bundle = self.root / "snapshots" / str(uuid4())
        *_, self.preview = make_bundle(self.bundle, pack(
            [source(side, "def check():\n    pass\n") for side in ("before", "after")], base_sha=BASE),
            single_node=True)
        (self.bundle / "tracking-receipt.json").write_bytes(intake.encoded(confirmed_receipt(self.bundle)))
        (self.bundle / "composition-plan.json").write_bytes(b"{}")
        self.bundle.chmod(0o700)
        for path in self.bundle.iterdir():
            path.chmod(0o600)

    def configure(self):
        self.path.write_bytes(intake.encoded(self.config))
        self.path.chmod(0o600)
        self.digest = sha(self.path.read_bytes())

    def publish_primary(self, ci=False, gate=False):
        snapshot = dict(schema=ci_observations.SCHEMA, repository=REPO, head_sha=HEAD,
                        retrieved_at="2026-12-26T00:00:00Z", checks=[], omissions=[])
        with patch.object(ci_observations, "collect", return_value=snapshot):
            directory, plan = publication.plan_publication(
                self.bundle, expected_preview_sha256=sha(self.preview), output_root=self.root / "plans",
                include_ci=ci, review_gate_url=GATE if gate else None, api=self.api)
        self.body = (directory / "comment.md").read_bytes()
        self.plan = plan
        self.row = dict(job="e"*64, repository=REPO, pr=42, state="published",
                        plan=directory.name, plan_digest=sha((directory / "plan.json").read_bytes()),
                        comment_digest=sha(self.body), comment_id=1, snapshot=self.bundle.name,
                        identity_digest=publisher._snapshot_identity(self.bundle),
                        event_digest=intake.digest(tracking.build_event(self.bundle)),
                        updated_at=int(time.time()), review_gate_url=GATE if gate else None)
        self.broker(directory)
        with worker._state(self.root) as db:
            publisher._setup(db, self.publisher)
            db.execute("INSERT INTO deliveries (" + ",".join(self.row) + ") VALUES (" +
                       ",".join("?" * len(self.row)) + ")", tuple(self.row.values()))
            db.commit()
        self.writer.calls.clear()
        self.primary = self.state / (sha(f"{REPO}#42".encode()) + ".json")
        self.receipt = self.primary.read_bytes()

    def broker(self, directory, grant=None):
        return publication.publish_comment(
            directory, expected_plan_sha256=sha((directory / "plan.json").read_bytes()),
            expected_comment_sha256=sha((directory / "comment.md").read_bytes()),
            authorized_repository=REPO, authorized_mode="comment", state_root=self.state,
            measurement_grant_sha256=grant, api=self.api, writer=self.writer)

    def prepare(self):
        projection, *original = delivery.load_original(self.root, self.row)
        obs = sources.collect(projection, PROFILE, self.api)
        return delivery.plan_update(self.row, *original, [obs], self.digest, self.extra)[0]

    def test_closed_review_preserves_ci_gate_tracking_and_matches_id(self):
        self.publish_primary(ci=True, gate=True)
        self.api.pr["state"] = "closed"
        self.assertEqual(scheduler.tick(self.path)["status"], "published")
        self.assertEqual(scheduler.tick(self.path)["status"], "idle")
        self.assertEqual(len(self.writer.calls), 1)
        _, _, updated, comment_id = self.writer.calls[0]
        self.assertEqual(comment_id, 1)
        self.assertEqual(len(self.api.comments), 1)
        self.assertLess(updated.index("SpecificationMetrics"), updated.index("CI ·"))
        self.assertLess(updated.index("CI ·"), updated.index(GATE))
        self.assertIn(self.preview.decode(), updated)
        self.assertEqual(self.primary.read_bytes(), self.receipt)
        self.assertEqual(intake.digest(tracking.build_event(self.bundle)), self.row["event_digest"])

    def test_launchd_plan_pins_settings_and_never_runs(self):
        path = scheduler.launchd_plan(self.path, Path(sys.executable).resolve(), self.base / "launch")
        plan = plistlib.loads((path / "agent.plist").read_bytes())
        self.assertFalse(plan["RunAtLoad"])
        self.assertEqual(plan["ProgramArguments"][-1], self.digest)
        self.assertFalse((self.extra / "journal.sqlite3").exists())
        with self.assertRaises(MeasurementError):
            scheduler.tick(self.path, expected_digest="0"*64)
        self.assertFalse(self.writer.calls)

    def test_dry_run_never_writes_or_reuses_grant(self):
        self.config["mode"] = "dry_run"
        self.configure()
        self.publish_primary()
        self.assertEqual(scheduler.tick(self.path, number=43)["status"], "idle")
        result = scheduler.tick(self.path, number=42)
        self.assertEqual(result["status"], "preview_ready")
        self.assertTrue((self.extra / "plans" / result["plan"] / "comment.md").exists())
        self.config["mode"] = "update_existing"
        self.configure()
        with self.assertRaises(MeasurementError):
            scheduler.tick(self.path)
        self.assertEqual(self.writer.calls, [])

    def test_missing_artifact_then_success(self):
        self.publish_primary()
        old, self.api.artifacts = self.api.artifacts, []
        self.assertEqual(scheduler.tick(self.path)["status"], "waiting")
        self.api.artifacts = old
        self.assertEqual(scheduler.tick(self.path)["status"], "idle")
        with patch.object(scheduler.time, "time", return_value=time.time()+301):
            self.assertEqual(scheduler.tick(self.path)["status"], "published")
        self.assertEqual(len(self.writer.calls), 1)

    def test_speclink_uses_private_pinned_inputs_and_rejects_a_moved_mapping(self):
        target, api = projection(), BlobAPI()
        receipt, grant = experiment(target, api)
        for name, data in (("receipt", intake.encoded(receipt)), ("report", EXAMPLE)):
            path = self.base / (name + ".json")
            path.write_bytes(data)
            path.chmod(0o600)
            grant[name] = str(path)
        record = sources.collect(target, grant, api)
        self.assertIn("direct holdout", render_suffix(target.review, [record]))
        with self.assertRaises(MeasurementError):
            sources.collect(target, dict(grant, architecture_id="#different"), api)
        Path(grant["receipt"]).write_bytes(intake.encoded(dict(receipt, factor="1.50")))
        with self.assertRaises(MeasurementError):
            sources.collect(target, grant, api)

    def test_scoped_counts_replay_one_patch_with_the_original_gate_and_ci(self):
        self.publish_primary(ci=True, gate=True)
        target, *_ = delivery.load_original(self.root, self.row)
        report, receipt, grant = paired(target, self.api.blobs)
        grant.update(source_id=next(s["id"] for s in target.sources if s["side"] == "after"),
                     architecture_id="#App")
        for key, data in (("report", report), ("receipt", receipt)):
            path = self.base / (key + ".json")
            path.write_bytes(intake.encoded(data))
            path.chmod(0o600)
            grant[key] = str(path)
        self.config["profiles"].append(grant)
        self.configure()
        self.assertIsNone(sources.collect(target, dict(grant, review=dict(grant["review"], pr=43)), self.api))
        self.assertEqual(scheduler.tick(self.path, expected_digest=self.digest)["status"], "published")
        directory, = (self.extra / "plans").iterdir()
        plan = json.loads((directory / "plan.json").read_bytes())
        self.assertEqual(plan["measurement_renderer"], 2)
        self.broker(directory, self.digest)
        self.assertEqual(len(self.writer.calls), 1)
        body = self.writer.calls[0][2]
        self.assertIn(self.preview.decode(), body)
        self.assertLess(body.index("CorrectItems"), body.index("CompleteResults"))
        self.assertLess(body.index("CompleteResults"), body.index("CI ·"))
        self.assertLess(body.index("CI ·"), body.index(GATE))
        self.assertEqual(self.primary.read_bytes(), self.receipt)
        self.assertNotIn(str(self.base), body)
        plan["measurement_renderer"] = 1
        (directory / "plan.json").write_bytes(intake.encoded(plan))
        with self.assertRaises(publication.PublicationError):
            self.broker(directory, self.digest)

    def test_grants_never_promote_a_metric_or_mix_experiment_profiles(self):
        target, api = projection(), BlobAPI()
        _, _, grant = paired(target, api)
        grant.update(receipt=str(self.path), report=str(self.path))
        for change in (dict(display="single_build_goals.v1"), dict(declaration_revision=BASE),
                       dict(metrics=dict(grant["metrics"], consumer=grant["metrics"]["local"]))):
            with self.assertRaises(MeasurementError):
                sources.check_profile(dict(grant, **change))
        _, other = experiment(target, api)
        self.config["profiles"] = [grant, dict(other, receipt=str(self.path), report=str(self.path))]
        self.configure()
        with self.assertRaises(MeasurementError):
            scheduler.load_config(self.path)

    def test_untrusted_run_and_duplicate_artifacts_are_rejected(self):
        self.publish_primary()
        target, *_ = delivery.load_original(self.root, self.row)
        for change in (dict(event="pull_request"), dict(head_repository="foreign/fork"),
                       dict(path=".github/workflows/unrelated.yml"), dict(head_sha=HEAD),
                       dict(conclusion="failure"), dict(run_attempt=2)):
            with self.subTest(change=change), patch.dict(self.api.run, change), \
                    self.assertRaises(MeasurementError):
                sources.collect(target, PROFILE, self.api)
        with self.assertRaises(MeasurementError):
            sources.collect(target, dict(PROFILE, analyzer_sha=BASE), self.api)
        with patch.dict(self.api.artifacts[0], digest="sha256:" + "0"*64):
            with self.assertRaises(MeasurementError):
                sources.collect(target, PROFILE, self.api)
        self.api.artifacts *= 2
        self.assertEqual(scheduler.tick(self.path)["status"], "unavailable")
        self.assertFalse(self.writer.calls)

    def test_missing_edited_or_superseded_comment_never_creates_or_overwrites(self):
        self.publish_primary()
        directory = self.prepare()
        saved = self.api.comments[0]
        for comments in ([], [dict(saved, body=saved["body"] + " edited")],
                         [dict(saved, id=2)], [dict(saved, user="another")]):
            self.api.comments = comments
            with self.assertRaises(publication.PublicationBlockedBeforeWrite):
                self.broker(directory, self.digest)
        self.api.comments = [saved]
        self.api.pr["head_sha"] = "d" * 40
        with self.assertRaises(publication.PublicationBlockedBeforeWrite):
            self.broker(directory, self.digest)
        self.assertFalse(self.writer.calls)
        self.assertEqual(self.primary.read_bytes(), self.receipt)

    def test_budget_and_wrong_grants_fail_before_any_write(self):
        self.publish_primary()
        projection, *original = delivery.load_original(self.root, self.row)
        record = sources.collect(projection, PROFILE, self.api)
        limit = len(self.body) + len(render_suffix(projection.review, [record]).encode())
        with patch.object(publication, "MAX_COMMENT_BYTES", limit-1), self.assertRaises(MeasurementError):
            delivery.plan_update(self.row, *original, [record], self.digest, self.extra)
        with patch.object(publication, "MAX_COMMENT_BYTES", limit):
            directory = self.prepare()
        for digest in (None, "0"*64):
            with self.assertRaises(publication.PublicationError):
                self.broker(directory, digest)
        data = json.loads((directory / "plan.json").read_bytes())
        data["measurements"][0]["values"]["totals"]["U"] = 500
        (directory / "plan.json").write_bytes(intake.encoded(data))
        with self.assertRaises(publication.PublicationError):
            self.broker(directory, self.digest)
        self.assertFalse(self.writer.calls)

    def test_lost_response_and_inventory_failure_reuse_exact_patch(self):
        self.publish_primary()
        original = self.writer.write_comment

        def lost(*args):
            original(*args)
            self.api.pages = {1: intake.IntakeError("offline")}
            raise publication.PublicationError("lost response")

        with patch.object(self.writer, "write_comment", side_effect=lost):
            self.assertEqual(scheduler.tick(self.path)["status"], "delivery_failed")
        self.api.pages = None
        self.api.artifacts.clear()
        with patch.object(scheduler.time, "time", return_value=time.time()+301), \
                patch.object(sources, "collect", side_effect=AssertionError("unexpected replan")):
            self.assertEqual(scheduler.tick(self.path)["status"], "published")
        self.assertEqual(len(self.writer.calls), 1)
        self.assertEqual(self.primary.read_bytes(), self.receipt)

    def test_stale_source_receipt_and_expired_window(self):
        self.publish_primary()
        directory = self.prepare()
        self.primary.write_bytes(intake.encoded(dict(json.loads(self.receipt), comment_id=2)))
        with self.assertRaises(publication.PublicationBlockedBeforeWrite):
            self.broker(directory, self.digest)
        with patch.object(scheduler.time, "time", return_value=time.time()+86401):
            self.assertEqual(scheduler.tick(self.path)["status"], "idle")
        self.assertFalse(self.writer.calls)
