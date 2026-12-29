import fcntl
import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from hyperreview import intake, worker
from hyperreview.launchd import write_launchd_plan
from hyperreview.worker_task_eligibility import WorkerTaskContext, WorkerTaskEligibility
from test_intake import FakeGitHub, PR, REPO
from test_model_contract import pack as model_pack


class WorkerGitHub(FakeGitHub):
    def __init__(self, *, revision_changed=False, **kwargs):
        super().__init__(**kwargs)
        self.revision_changed = revision_changed

    def get(self, endpoint, query="."):
        if "/pulls?" in endpoint:
            self.calls.append(endpoint)
            return [dict(PR)]
        value = super().get(endpoint, query)
        if self.revision_changed and endpoint.endswith("/pulls/761"):
            return {**value, "head_sha": "c" * 40}
        return value


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.state = self.root / "state"
        self.config = worker.create_config(repositories=[REPO], state_root=self.state,
                                           output_root=self.root / "configs") / "config.json"

    def tick(self, timestamp=10000, api=None):
        with patch("hyperreview.worker.time.time", return_value=timestamp):
            return worker.tick(self.config, api=api or WorkerGitHub())

    def test_tick_prepares_pinned_request_and_deduplicates_next_cycle(self):
        result = self.tick()
        self.assertEqual(result["status"], "request_prepared")
        bundle = Path(result["bundle"])
        request = json.loads((bundle / "request.json").read_text())
        metadata = json.loads((bundle / "metadata.json").read_text())
        self.assertEqual(request["head_sha"], PR["head_sha"])
        self.assertEqual(metadata["request_digest"], request["request_digest"])
        self.assertEqual(metadata["model_calls"], 0)
        self.assertEqual(metadata["github_writes"], 0)
        self.assertEqual((bundle / "request.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.tick(10300)["status"], "idle")
        self.assertEqual(len(worker.status(self.config)["handoffs"]), 1)

    def repositories(self, values):
        config = json.loads(self.config.read_text())
        self.config.write_text(json.dumps({**config, "repositories": values}))

    def test_reenabled_repository_restores_retained_handoff_without_collection(self):
        first = self.tick()
        self.repositories(["SoundBlaster/SessionMonitor"])
        self.tick(10300)
        self.assertEqual(worker.status(self.config)["handoffs"], [])
        self.repositories([REPO])
        with patch("hyperreview.worker.intake.collect") as collect:
            self.tick(10600)
            collect.assert_not_called()
        restored = worker.status(self.config)["handoffs"]
        self.assertEqual(restored[0]["bundle"], first["bundle"])
        with worker._state(self.state) as db:
            self.assertEqual(db.execute("SELECT attempts FROM tasks").fetchone()[0], 1)

    def test_pipeline_rollback_restores_original_candidate(self):
        with patch("hyperreview.worker._pipeline", return_value="a" * 64):
            first = self.tick()
        with patch("hyperreview.worker._pipeline", return_value="b" * 64):
            self.tick(10300)
        with patch("hyperreview.worker._pipeline", return_value="a" * 64), \
                patch("hyperreview.worker.intake.collect") as collect:
            self.tick(10600)
            collect.assert_not_called()
        self.assertEqual(worker.status(self.config)["handoffs"][0]["bundle"], first["bundle"])

    def test_explicit_declarative_grant_changes_candidate_and_is_bound_to_config(self):
        from test_declarative_intake import grant
        first = self.tick()
        config = json.loads(self.config.read_text())
        config["declarative_grants"] = [grant()]
        self.config.write_text(json.dumps(config))
        self.assertEqual(worker.load_config(self.config)["declarative_grants"], [grant()])
        second = self.tick(10300)
        self.assertEqual(second["status"], "request_prepared")
        self.assertNotEqual(first["candidate"], second["candidate"])
        evidence = json.loads((Path(second["bundle"]) / "evidence.json").read_text())
        self.assertEqual(evidence["declarative_evidence"][0]["reason"], "not_in_change_inventory")

    def test_declarative_grant_must_be_within_worker_repository_authority(self):
        from test_declarative_intake import grant
        config = json.loads(self.config.read_text())
        config["declarative_grants"] = [{**grant(), "repository": "SoundBlaster/Hunter"}]
        self.config.write_text(json.dumps(config))
        with self.assertRaises(worker.WorkerError):
            worker.load_config(self.config)

    def test_worker_passes_only_granted_facts_to_model(self):
        from test_declarative_intake import DeclaredGitHub, grant

        class DeclaredWorker(DeclaredGitHub):
            def get(self, endpoint, query="."):
                if "/pulls?" in endpoint:
                    self.calls.append(endpoint)
                    return [dict(PR)]
                return super().get(endpoint, query)

        config = json.loads(self.config.read_text())
        config["declarative_grants"] = [grant()]
        self.config.write_text(json.dumps(config))
        outcome = self.tick(api=DeclaredWorker())
        self.assertEqual(outcome["status"], "request_prepared")
        bundle = Path(outcome["bundle"])
        evidence = json.loads((bundle / "evidence.json").read_text())
        request = json.loads((bundle / "request.json").read_text())
        self.assertEqual(evidence["declarative_evidence"][0]["status"], "extracted")
        self.assertNotIn("declarative_evidence", request)
        self.assertEqual(len(request["declared_facts"]), 2)
        self.assertEqual(request["declared_facts"][0]["subject"], "proposal::0244-product-graph-lenses")

    def test_reenabled_candidate_without_artifacts_retries_with_remaining_budget(self):
        self.tick()
        self.repositories(["SoundBlaster/SessionMonitor"])
        self.tick(10300)
        with worker._state(self.state) as db:
            db.execute("UPDATE tasks SET artifact=NULL")
            db.commit()
        self.repositories([REPO])
        self.assertEqual(self.tick(10600)["status"], "request_prepared")
        with worker._state(self.state) as db:
            self.assertEqual(db.execute("SELECT attempts FROM tasks").fetchone()[0], 2)

    def test_reenabling_does_not_reset_exhausted_attempt_budget(self):
        self.tick()
        self.repositories(["SoundBlaster/SessionMonitor"])
        self.tick(10300)
        with worker._state(self.state) as db:
            db.execute("UPDATE tasks SET artifact=NULL,attempts=2")
            db.commit()
        self.repositories([REPO])
        with patch("hyperreview.worker.intake.collect") as collect:
            self.assertEqual(self.tick(10600)["status"], "idle")
            collect.assert_not_called()
        with worker._state(self.state) as db:
            self.assertEqual(tuple(db.execute("SELECT state,attempts,failure_code FROM tasks").fetchone()),
                             ("failed", 2, "attempts_exhausted"))

    def test_interval_and_live_process_lock_prevent_duplicate_work(self):
        self.tick()
        api = WorkerGitHub()
        self.assertEqual(self.tick(10001, api)["status"], "not_due")
        self.assertEqual(api.calls, [])
        with (self.state / "worker.lock").open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.tick(10300, api)["status"], "busy")
        self.assertEqual(api.calls, [])

    def test_collection_retries_stop_after_two_attempts(self):
        with patch("hyperreview.worker.intake.collect", side_effect=intake.IntakeError("private")) as collect:
            self.assertEqual(self.tick()["status"], "failed")
            self.assertEqual(self.tick(10300)["status"], "failed")
            self.assertEqual(self.tick(10600)["status"], "idle")
            self.assertEqual(collect.call_count, 2)
        with worker._state(self.state) as db:
            row = db.execute("SELECT attempts,failure_code FROM tasks").fetchone()
            self.assertEqual(tuple(row), (2, "collection_or_request_failed"))
            self.assertNotIn("private", str(db.execute("SELECT * FROM events").fetchall()))

    def empty_evidence(self, reasons):
        return model_pack(sources=[], omissions=[{"side": "both", "reason": reason} for reason in reasons],
                          pr=PR["number"], base_sha=PR["base_sha"], head_sha=PR["head_sha"])

    def test_permanent_empty_input_is_saved_and_never_collected_again(self):
        evidence = self.empty_evidence(["operator_file"])
        with patch("hyperreview.worker.intake.collect", return_value=evidence) as collect:
            first = self.tick()
            self.assertEqual(first["status"], "skipped")
            self.assertEqual(first["omission_reasons"], ["operator_file"])
            self.assertEqual(first["model_calls"], 0)
            self.assertEqual(first["github_writes"], 0)
            self.assertEqual(self.tick(10300)["status"], "idle")
            self.assertEqual(collect.call_count, 1)
        status = worker.status(self.config)
        self.assertEqual(status["handoffs"], [])
        self.assertEqual(status["counts"], {"skipped": 1})
        self.assertEqual(status["skipped_tasks"][0]["evidence_digest"], evidence["evidence_digest"])
        self.assertEqual(status["skipped_tasks"][0]["omission_reasons"], ["operator_file"])
        with worker._state(self.state) as db:
            row = db.execute("SELECT attempts,retry_after,failure_code,artifact,request_digest FROM tasks").fetchone()
            self.assertEqual(tuple(row), (1, 0, None, None, None))

    def test_reenabled_stale_skip_is_restored_without_collection_or_attempt_reset(self):
        with patch("hyperreview.worker.intake.collect", return_value=self.empty_evidence(["input_byte_limit"])):
            first = self.tick()
        self.repositories(["SoundBlaster/SessionMonitor"])
        self.tick(10300)
        self.assertEqual(worker.status(self.config)["skipped_tasks"], [])
        self.repositories([REPO])
        with patch("hyperreview.worker.intake.collect") as collect:
            self.assertEqual(self.tick(10600)["status"], "idle")
            collect.assert_not_called()
        restored = worker.status(self.config)["skipped_tasks"]
        self.assertEqual(restored[0]["candidate"], first["candidate"])
        self.assertEqual(restored[0]["omission_reasons"], ["input_byte_limit"])
        with worker._state(self.state) as db:
            self.assertEqual(tuple(db.execute("SELECT state,attempts FROM tasks").fetchone()), ("skipped", 1))

    def assert_empty_failure_retries(self, reasons):
        with patch("hyperreview.worker.intake.collect", return_value=self.empty_evidence(reasons)) as collect:
            self.assertEqual(self.tick()["status"], "failed")
            self.assertEqual(self.tick(10300)["status"], "failed")
            self.assertEqual(self.tick(10600)["status"], "idle")
            self.assertEqual(collect.call_count, 2)
        self.assertEqual(worker.status(self.config)["skipped_tasks"], [])
        with worker._state(self.state) as db:
            self.assertEqual(tuple(db.execute("SELECT state,attempts,failure_code FROM tasks").fetchone()),
                             ("failed", 2, "source_evidence_unavailable"))
            self.assertEqual(db.execute("SELECT count(*) FROM intake_skips").fetchone()[0], 0)

    def test_mixed_empty_input_keeps_the_bounded_failure_retry_path(self):
        self.assert_empty_failure_retries(["operator_file", "source_read_failure"])

    def test_unknown_empty_input_reason_keeps_the_bounded_failure_retry_path(self):
        self.assert_empty_failure_retries(["future_reason"])

    def test_unexplained_empty_input_keeps_the_bounded_failure_retry_path(self):
        self.assert_empty_failure_retries([])

    def test_changed_revisions_do_not_create_a_handoff(self):
        result = self.tick(api=WorkerGitHub(revision_changed=True))
        self.assertEqual(result["status"], "stale")
        self.assertEqual(worker.status(self.config)["handoffs"], [])

    def test_interrupted_collection_recovers_without_resetting_attempts(self):
        with patch("hyperreview.worker.intake.collect", side_effect=OSError("interruption")):
            with self.assertRaises(OSError):
                self.tick()
        with worker._state(self.state) as db:
            self.assertEqual(tuple(db.execute("SELECT state,attempts FROM tasks").fetchone()),
                             ("collecting", 1))
        self.assertEqual(self.tick(10300)["status"], "request_prepared")
        with worker._state(self.state) as db:
            self.assertEqual(db.execute("SELECT attempts FROM tasks").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE failure_code='interrupted'")
                             .fetchone()[0], 1)

    def test_expiry_recovers_deleted_bundle_reference_and_keeps_receipt(self):
        result = self.tick()
        bundle = Path(result["bundle"])
        for path in bundle.iterdir():
            path.unlink()
        bundle.rmdir()
        self.assertEqual(worker.status(self.config)["handoffs"], [])
        with worker._state(self.state) as db:
            worker._expire_artifacts(db, self.state, 11000)
            row = db.execute("SELECT artifact,request_digest,state FROM tasks").fetchone()
            self.assertIsNone(row["artifact"])
            self.assertIsNotNone(row["request_digest"])
            self.assertEqual(row["state"], "request_prepared")

    def test_retention_removes_only_expired_owned_bundles(self):
        result = self.tick()
        bundle = Path(result["bundle"])
        os.utime(bundle, (1, 1))
        with worker._state(self.state) as db:
            worker._expire_artifacts(db, self.state, worker.RETENTION_SECONDS + 2)
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 1)
        self.assertFalse(bundle.exists())

    def test_queue_capacity_retains_page_cursor(self):
        api = WorkerGitHub()
        original = api.get

        def get(endpoint, query="."):
            if "/pulls?" in endpoint:
                return [dict(PR), {**PR, "number": 762}]
            return original(endpoint, query)

        api.get = get
        with patch("hyperreview.worker.MAX_PENDING", 1):
            result = self.tick(api=api)
        self.assertTrue(result["queue_full"])
        with worker._state(self.state) as db:
            self.assertEqual(worker._meta(db, "page:" + REPO, 1), 1)

    def test_config_rejects_added_authority_and_symlinks(self):
        config = json.loads(self.config.read_text())
        self.config.write_text(json.dumps({**config, "publish": True}))
        with self.assertRaises(worker.WorkerError):
            worker.load_config(self.config)
        self.config.write_text(json.dumps(config))
        link = self.config.with_name("link.json")
        link.symlink_to(self.config)
        with self.assertRaises(worker.WorkerError):
            worker.load_config(link)
        self.config.chmod(0o644)
        with self.assertRaises(worker.WorkerError):
            worker.load_config(self.config)

    def test_pure_retry_policy_has_explicit_terminal_and_not_due_cases(self):
        policy = WorkerTaskEligibility()
        for state, attempts, due, expected in (
            ("queued", 0, 0, True), ("failed", 1, 100, True),
            ("failed", 2, 0, False), ("request_prepared", 1, 0, False),
            ("stale", 0, 0, False), ("failed", 1, 101, False),
        ):
            with self.subTest(state=state, attempts=attempts, due=due):
                self.assertEqual(policy.is_satisfied_by(WorkerTaskContext(state, attempts, due, 100)),
                                 expected)

    def test_launchd_plan_has_only_read_only_tick_argv_and_is_not_installed(self):
        plan = write_launchd_plan(config_path=self.config, python=Path(sys.executable),
                                 output_root=self.root / "plans")
        data = plistlib.loads((plan / "agent.plist").read_bytes())
        self.assertEqual(data["ProgramArguments"], [sys.executable, "-B", "-m", "hyperreview",
                                                    "worker-run", "--config", str(self.config)])
        self.assertEqual(data["StartInterval"], worker.WAKE_SECONDS)
        self.assertFalse(data["RunAtLoad"])
        self.assertNotIn("KeepAlive", data)
        self.assertNotIn("GH_TOKEN", data["EnvironmentVariables"])
        self.assertEqual((plan / "agent.plist").stat().st_mode & 0o777, 0o600)

    def test_launchd_plan_precreates_private_log_targets(self):
        for name in worker._LOG_FILES:
            (self.state / "logs" / name).unlink()
        write_launchd_plan(config_path=self.config, python=Path(sys.executable),
                           output_root=self.root / "plans")
        for name in worker._LOG_FILES:
            target = self.state / "logs" / name
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.read_bytes(), b"")

    def test_rotation_leaves_private_current_and_previous_log_files(self):
        target = self.state / "logs/worker.stdout.log"
        content = b"x" * 65536
        target.write_bytes(content)
        worker._rotate_logs(self.state)
        self.assertEqual(target.read_bytes(), b"")
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        previous = target.with_name(target.name + ".previous")
        self.assertEqual(previous.read_bytes(), content)
        self.assertEqual(previous.stat().st_mode & 0o777, 0o600)

    def test_plan_normalizes_existing_private_logs_to_writable_mode(self):
        for name, mode in zip(worker._LOG_FILES, (0o400, 0o000)):
            (self.state / "logs" / name).chmod(mode)
        write_launchd_plan(config_path=self.config, python=Path(sys.executable),
                           output_root=self.root / "plans")
        for name in worker._LOG_FILES:
            self.assertEqual((self.state / "logs" / name).stat().st_mode & 0o777, 0o600)

    def test_log_creation_and_rotation_override_restrictive_umask(self):
        for name in worker._LOG_FILES:
            (self.state / "logs" / name).unlink()
        previous_mask = os.umask(0o777)
        try:
            worker._prepare_logs(self.state)
            target = self.state / "logs/worker.stdout.log"
            target.write_bytes(b"x" * 65536)
            worker._rotate_logs(self.state)
        finally:
            os.umask(previous_mask)
        for name in worker._LOG_FILES:
            self.assertEqual((self.state / "logs" / name).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
