import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hyperreview import automatic_review_gate as gate, worker_preview
from test_worker import REPO


class GateReplyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {"repositories": [REPO], "review_gate": {
            "repositories": [REPO], "eta_seconds": 600, "state_root": str(self.root / "gates")}}
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        gate._setup(self.db)
        worker_preview._setup(self.db)
        self.job = "a" * 64
        self.task = {"candidate": "b" * 64, "repository": REPO, "pr": 761,
                     "base_sha": "c" * 40, "head_sha": "d" * 40}
        values = (self.job, self.task["candidate"], REPO, 761, self.task["base_sha"], self.task["head_sha"],
                  json.dumps([REPO]), "SoundBlaster", "e" * 20, "source.py", 1, "later", "now",
                  "plan", "a" * 64, "b" * 64, "c" * 64, "thread-node", "https://example.test/gate",
                  "needs_attention", 1, gate._grant(self.config))
        self.db.execute("""INSERT INTO automatic_review_gates
           (job,candidate,repository,pr,base_sha,head_sha,grant_repositories,account,gate_id,path,line,
            expected_completion,started_at,plan_dir,plan_sha256,comment_sha256,body_sha256,thread_id,url,
            status,updated_at,grant_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        self.db.execute("INSERT INTO preview_jobs(job,candidate,settings,state,updated_at) VALUES (?,?,?,?,?)",
                        (self.job, self.task["candidate"], "s", "preview_ready", 1))
        self.db.execute("UPDATE automatic_review_gates SET reply_attempts=1 WHERE job=?", (self.job,))
        self.db.execute("INSERT INTO automatic_gate_replies VALUES (?,?)", (self.job, "preview_ready"))
        self.db.commit()

    def uncertain_reply(self, *args):
        gate._set(self.db, self.job, status="needs_attention", failure_code="reply_unconfirmed")
        raise gate.GateError("review_gate_write_uncertain")

    def resolve(self, db, record, **kwargs):
        gate._set(db, self.job, status="completed", completion_outcome="preview_ready", failure_code=None)

    def test_unconfirmed_reply_resolves_without_reposting(self):
        with patch.object(gate, "_api", return_value=object()), \
             patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_reply_once", side_effect=self.uncertain_reply), \
             patch.object(gate, "_write_rest") as post, \
             patch.object(gate, "_resolve", side_effect=self.resolve) as resolve:
            self.assertEqual(gate.complete(self.db, self.root, self.config, self.task, self.job, "success"),
                             "https://example.test/gate")
            resolve.assert_called_once()
            post.assert_not_called()
        self.assertEqual(self.db.execute("select reason from automatic_gate_recoveries").fetchone()[0],
                         "unconfirmed_reply_after_preview")
        self.assertEqual(self.db.execute("select status from automatic_review_gates").fetchone()[0], "completed")

    def test_crash_after_remote_resolve_recovers_without_fabricating_reply(self):
        with patch.object(gate, "_api", return_value=object()), patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_reply_once", side_effect=self.uncertain_reply), \
             patch.object(gate, "_resolve", side_effect=gate.GateError("review_gate_unavailable")):
            with self.assertRaises(gate.GateError):
                gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
        with patch.object(gate, "_api", return_value=object()), patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", True)), \
             patch.object(gate, "_reply_once") as reply, patch.object(gate, "_write_rest") as post:
            gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
            reply.assert_not_called()
            post.assert_not_called()
        self.assertEqual(self.db.execute("select status from automatic_review_gates").fetchone()[0], "completed")

    def test_missing_preview_never_releases_gate(self):
        self.db.execute("update preview_jobs set state='failed'")
        with patch.object(gate, "_resolve") as resolve:
            with self.assertRaises(gate.GateError) as error:
                gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
        self.assertEqual(error.exception.code, "review_gate_preview_not_committed")
        resolve.assert_not_called()

    def test_changed_revision_does_not_resolve(self):
        with patch.object(gate, "_api", return_value=object()), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_fresh", side_effect=gate.GateError("review_gate_binding_changed")), \
             patch.object(gate, "_resolve") as resolve:
            with self.assertRaises(gate.GateError):
                gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
            resolve.assert_not_called()
        self.assertEqual(self.db.execute("select count(*) from automatic_gate_recoveries").fetchone()[0], 0)

    def test_missing_recorded_reply_attempt_does_not_resolve(self):
        self.db.execute("update automatic_review_gates set reply_attempts=0")
        with patch.object(gate, "_api", return_value=object()), patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_reply_once", side_effect=self.uncertain_reply), \
             patch.object(gate, "_resolve") as resolve:
            with self.assertRaises(gate.GateError):
                gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
            resolve.assert_not_called()

    def test_reserved_reply_missing_in_inventory_is_not_reposted(self):
        with patch.object(gate, "_api", return_value=object()), patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_find_reply", return_value=None), \
             patch.object(gate, "_write_rest") as post, \
             patch.object(gate, "_resolve", side_effect=self.resolve):
            gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
            post.assert_not_called()
        self.assertEqual(self.db.execute("select count(*) from automatic_gate_replies").fetchone()[0], 1)
        self.assertEqual(self.db.execute("select status from automatic_review_gates").fetchone()[0], "completed")

    def test_gate_resolution_enqueues_only_explicitly_authorized_workflow(self):
        self.config["gate_refresh"] = {REPO: {"workflow": "stack-gate.yml", "ref": "main"}}
        with patch.object(gate, "_api", return_value=object()), patch.object(gate, "_fresh"), \
             patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
             patch.object(gate, "_find_reply", return_value=None), \
             patch.object(gate, "_resolve", side_effect=self.resolve):
            gate.complete(self.db, self.root, self.config, self.task, self.job, "success")
        row = self.db.execute("select repository,workflow,ref,sent from automatic_gate_refreshes").fetchone()
        self.assertEqual(tuple(row), (REPO, "stack-gate.yml", "main", 0))

    def test_failed_reply_survives_restart_without_private_diagnostics(self):
        self.db.execute("UPDATE automatic_review_gates SET comment_id=23,status='completing'")
        record = self.db.execute("SELECT * FROM automatic_review_gates").fetchone()
        worker_preview._transition(self.db, self.job, "failed", 2, "codex_timeout",
                                   diagnostics=SimpleNamespace(attempts=[{"code": "root_count",
                                                                        "location": "private"}]))
        worker_preview._setup(self.db)
        body = gate._reply_body(record, "failed_released", db=self.db)
        self.assertIn("root_count", body)
        self.assertIn("codex_timeout", body)
        self.assertNotIn("private", body)
        comment = {"user": record["account"], "id": 44, "body": body, "in_reply_to_id": 23,
                   "html_url": gate._comment_url(REPO, self.task["pr"], 44)}
        with patch.object(gate, "_comments", return_value=[comment]), patch.object(gate, "_write_rest") as post:
            gate._mark_resolved_after_recovery(self.db, record, object(), outcome="failed")
            post.assert_not_called()
        self.assertEqual(self.db.execute("SELECT status FROM automatic_review_gates").fetchone()[0],
                         "failed_released")

    def test_unknown_diagnostics_never_enter_public_replies_and_legacy_body_is_stable(self):
        record = {"job": self.job}
        legacy = gate._reply_body(record, "failed_released")
        worker_preview._transition(self.db, self.job, "failed", 2, "private message",
                                   diagnostics=SimpleNamespace(attempts=[{"code": "private"}]))
        self.assertEqual(gate._reply_body(record, "failed_released", db=self.db), legacy)
        self.db.execute("UPDATE preview_jobs SET first_issue='root_count'")
        self.assertNotIn("private", gate._reply_body(record, "failed_released", db=self.db))

    def _replacement_pair(self):
        self.db.execute("UPDATE automatic_review_gates SET status='stale',completion_outcome='stale',"
                        "comment_id=10,mutation_attempts=2,recovery_attempts=2,updated_at=99")
        self.db.execute("UPDATE preview_jobs SET state='stale'")
        record = dict(self.db.execute("SELECT * FROM automatic_review_gates").fetchone())
        record.update(job="e" * 64, candidate="f" * 64, head_sha="1" * 40, status="failed_released",
                      completion_outcome="failed", thread_id="new", comment_id=11, updated_at=1)
        self.db.execute("INSERT INTO automatic_review_gates VALUES (" + ",".join("?" for _ in record) + ")",
                        tuple(record.values()))
        self.db.execute("INSERT INTO preview_jobs(job,candidate,settings,state,updated_at) VALUES (?,?,'s','failed',1)",
                        (record["job"], record["candidate"]))
        self.db.execute("CREATE TABLE tasks AS SELECT candidate,repository,pr,base_sha,head_sha,"
                        "'stale' state FROM automatic_review_gates")
        self.db.commit()
        return record

    def test_reconcile_failed_replacement_retires_older_stale_gate_once(self):
        current = self._replacement_pair()
        response = {"resolveReviewThread": {"thread": {"id": "thread-node", "isResolved": True}}}
        with patch.object(gate, "_api"), patch.object(gate, "_fresh") as fresh, \
                patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
                patch.object(gate, "_reply_once") as reply, patch.object(gate, "_graphql", return_value=response) as resolve:
            for pending in (1, 0, 0):
                status = gate.reconcile(self.db, self.root, self.config)
                self.assertEqual(status["pending"], pending)
            resolve.assert_called_once()
            self.assertEqual(resolve.call_args.args[1], {"threadId": "thread-node"})
            reply.assert_called_once()
            self.assertEqual(reply.call_args.args[-1], "replacement_failed")
            self.assertNotIn("success", gate._reply_body(current, "replacement_failed"))
            self.assertEqual([call.args[1]["head_sha"] for call in fresh.call_args_list], [current["head_sha"]] * 2)
        self.assertEqual([tuple(row) for row in self.db.execute(
            "SELECT status,completion_outcome FROM automatic_review_gates ORDER BY rowid")],
            [("superseded", "replacement_failed"), ("failed_released", "failed")])

    def test_failure_never_releases_active_same_revision_or_unrelated_gates(self):
        current = self._replacement_pair()
        for column, value in (("account", "other"), ("pr", 41), ("grant_digest", "other"),
                              ("head_sha", current["head_sha"]), ("candidate", "other")):
            with self.subTest(column=column):
                self.db.execute(f"UPDATE automatic_review_gates SET {column}=? WHERE job=?", (value, self.job))
                self.assertFalse(gate._schedule_older(self.db, current))
                self.db.rollback()
        for state in ("queued", "analyzing", "preview_ready", "failed"):
            self.db.execute("UPDATE preview_jobs SET state=? WHERE job=?", (state, self.job))
            self.assertFalse(gate._schedule_older(self.db, current))
        self.db.rollback()
        self.db.execute("UPDATE automatic_review_gates SET status='completed',completion_outcome='preview_ready' WHERE job=?",
                        (self.job,))
        self.db.execute("UPDATE preview_jobs SET state='preview_ready' WHERE job=?", (self.job,))
        self.db.execute("UPDATE automatic_review_gates SET status='open' WHERE job=?", (current["job"],))
        self.assertFalse(gate._schedule_older(self.db, {"job": self.job}))

    def test_resolution_rechecks_latest_head_and_replacement_state(self):
        current = self._replacement_pair()
        self.assertTrue(gate._schedule_older(self.db, current))
        old = self.db.execute("SELECT * FROM automatic_review_gates WHERE job=?", (self.job,)).fetchone()
        with patch.object(gate, "_fresh", side_effect=[None, gate.GateError("review_gate_binding_changed")]), \
                patch.object(gate, "_bound_thread", return_value=("thread-node", "SoundBlaster", False)), \
                patch.object(gate, "_reply_once"), patch.object(gate, "_resolve") as resolve:
            with self.assertRaises(gate.GateError):
                gate._finish_older(self.db, old, self.config, object())
            resolve.assert_not_called()
        self.db.execute("UPDATE preview_jobs SET state='queued' WHERE job=?", (current["job"],))
        with self.assertRaises(gate.GateError) as error:
            gate._finish_older(self.db, old, self.config, object())
        self.assertEqual(error.exception.code, "review_gate_preview_not_committed")
