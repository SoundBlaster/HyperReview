"""One asynchronous enrichment tick. Never schedules intake, inference or review gates."""

import argparse
from itertools import islice
import json
from pathlib import Path
import plistlib
import sqlite3
import time
from uuid import UUID

from . import (intake, measurement_delivery, measurement_sources, publication,
               publication_worker, tracking, worker)
from .feedback import FeedbackError, _parse_json_bytes
from .measurements import STATIC, count, hex_id, private_input, require, sha
from .storage import StorageError, write_bundle

SCHEMA = "hyperreview.measurement-worker.v1"
_WINDOW = 86400
_RETRY = 300
_ERRORS = (FeedbackError, StorageError, worker.WorkerError, publication.PublicationError,
           tracking.TrackingError, intake.IntakeError, ValueError, TypeError, OSError, KeyError,
           AttributeError, RecursionError, OverflowError, sqlite3.Error)


def load_config(path):
    worker._private_directory(Path(path).parent)
    raw = private_input(path, 65536)
    config = _parse_json_bytes(raw)
    require(config.keys() == {"schema", "repository", "mode", "publication_config",
                              "publication_config_sha256", "state_root", "profiles", "published_since"}
            and config["schema"] == SCHEMA and config["mode"] in ("dry_run", "update_existing"))
    count(config["published_since"], 1)
    publisher_path = worker._private_file(config["publication_config"])
    source, preview = publication_worker.load_config(publisher_path)
    require(sha(private_input(publisher_path, 65536)) == config["publication_config_sha256"]
            and config["repository"] in source["repositories"])
    root = worker._path(config["state_root"])
    for other in (source["state_root"], source["publication_state_root"], preview["state_root"]):
        directory = worker._path(other)
        require(root != directory and root not in directory.parents and directory not in root.parents)
    profiles = config["profiles"]
    require(type(profiles) is list and 1 <= len(profiles) <= 2)
    for grant in profiles:
        measurement_sources.check_profile(grant)
        if grant["profile"] != STATIC:
            require(grant["review"]["repository"] == config["repository"])
    if len(profiles) == 2:
        require(sum(grant["profile"] == STATIC for grant in profiles) == 1, "duplicate_channel")
    return config, source, sha(raw)


def _deliveries(config, publisher, now):
    """The primary journal and snapshots are read-only to this process."""
    root = worker._private_directory(publisher["state_root"])
    path = worker._private_file(root / "journal.sqlite3")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        db.row_factory = sqlite3.Row
        require(worker._meta(db, "publication_grant") == intake.digest(publisher))
        rows = db.execute("""SELECT * FROM deliveries WHERE state='published'
                          AND repository=? AND updated_at BETWEEN ? AND ?
                          ORDER BY updated_at DESC, rowid DESC LIMIT ?""",
                          (config["repository"], max(config["published_since"], now - _WINDOW),
                           now, worker.MAX_RECEIPTS)).fetchall()
        latest = {}
        for row in rows:
            latest.setdefault(row["pr"], dict(row))
        return latest.values()
    finally:
        db.close()


def _setup(db, digest):
    require(worker._meta(db, "measurement_grant", digest) == digest, "grant_changed")
    worker._set_meta(db, "measurement_grant", digest)
    db.execute("""CREATE TABLE IF NOT EXISTS enrichments (
        job TEXT PRIMARY KEY, state TEXT NOT NULL, next_try INTEGER NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, plan TEXT, plan_digest TEXT, comment_digest TEXT,
        failure_code TEXT)""")
    db.commit()


def _expire(db, root, now):
    directory = worker._path(root / "plans")
    if not directory.exists():
        return
    worker._private_directory(directory)
    retained = {row[0] for row in db.execute(
        "SELECT plan FROM enrichments WHERE state IN ('delivering','needs_attention')")}
    for path in islice(directory.iterdir(), worker.MAX_RECEIPTS * 2):
        require(str(UUID(path.name)) == path.name)
        worker._private_directory(path)
        if path.name in retained or path.stat().st_mtime >= now - worker.RETENTION_SECONDS:
            continue
        files = list(islice(path.iterdir(), 3))
        require(len(files) <= 2 and all(f.name in ("plan.json", "comment.md") for f in files))
        for item in files:
            worker._private_file(item).unlink()
        path.rmdir()


def _choose(db, rows, now, number):
    for row in rows:
        if number is not None and row["pr"] != number:
            continue
        require(hex_id(row["job"]))
        prior = db.execute("SELECT * FROM enrichments WHERE job=?", (row["job"],)).fetchone()
        if prior is None or (prior["state"] == "discovering" and prior["next_try"] <= now):
            return row
    return None


def _preflight(publisher, row, plan, api):
    """A dry run checks publication authority but cannot acquire a write receipt."""
    repo, number = row["repository"], row["pr"]
    key = sha(f"{repo}#{number}".encode())
    measurement_delivery.confirm_original(Path(publisher["publication_state_root"]) / (key + ".json"), {
        **plan, "comment_id": row["comment_id"], "original_plan_sha256": row["plan_digest"],
        "original_comment_sha256": row["comment_digest"]})
    account, _ = publication._live_publication_state(api, repo, number, plan)
    if row["review_gate_url"]:
        gate = publication._review_gate_reference(api, repo, number, account, row["review_gate_url"])
        require(gate == plan["review_gate"] and gate["commit_id"] == plan["head_sha"])
    try:
        comments = publication._comments(api, repo, number, account)
    except publication._CommentInventoryError:
        raise intake.IntakeError("Comment inventory unavailable") from None
    marked = [c for c in comments if c["user"] == account and publication.COMMENT_MARKER in c["body"]]
    if (len(marked) != 1 or marked[0]["id"] != row["comment_id"]
            or sha(marked[0]["body"].encode()) != row["comment_digest"]):
        raise publication.PublicationBlockedBeforeWrite("Review comment changed")


def _prepare(db, root, config, publisher, row, digest, now):
    job = row["job"]
    with db:
        db.execute("INSERT OR REPLACE INTO enrichments (job,state,next_try) VALUES (?,?,?)",
                   (job, "discovering", now + _RETRY))
    projection, original, body, preview = measurement_delivery.load_original(
        Path(publisher["state_root"]), row)
    api = publication_worker._api()
    observations = []
    omitted = False
    for grant in config["profiles"]:
        try:
            item = measurement_sources.collect(projection, grant, api)
            if item is not None:
                observations.append(item)
        except _ERRORS:
            omitted = True
    if not observations:
        return {"status": "unavailable" if omitted else "waiting", "pr": row["pr"]}
    # Give a second explicitly bound producer two more discovery ticks. Only
    # the optional addition waits, never the original review or its gate.
    expected = sum(grant["profile"] == STATIC or grant["review"] == observations[0]["review"]
                   for grant in config["profiles"])
    if len(observations) < expected and now - row["updated_at"] < 2 * _RETRY:
        return {"status": "waiting", "pr": row["pr"]}
    _preflight(publisher, row, original, api)
    directory, plan, comment = measurement_delivery.plan_update(
        row, original, body, preview, observations, digest, root / "plans")
    dry_run = config["mode"] == "dry_run"
    with db:
        db.execute("""UPDATE enrichments SET state=?,plan=?,plan_digest=?,comment_digest=?,
                   next_try=?,failure_code=? WHERE job=?""",
                   ("preview_ready" if dry_run else "delivering", directory.name, plan, comment,
                    now, "producer_omitted" if omitted else None, job))
    if dry_run:
        return {"status": "preview_ready", "pr": row["pr"], "plan": directory.name}
    return None


def _deliver(db, root, config, publisher, pending, digest, now):
    require(config["mode"] == "update_existing" and str(UUID(pending["plan"])) == pending["plan"])
    job = pending["job"]
    if pending["attempts"] >= publication_worker.MAX_ATTEMPTS:
        with db:
            db.execute("UPDATE enrichments SET state='needs_attention' WHERE job=?", (job,))
        return {"status": "needs_attention", "job": job}
    attempts = pending["attempts"] + 1
    with db:
        db.execute("UPDATE enrichments SET attempts=?,next_try=? WHERE job=?", (attempts, now + _RETRY, job))
    try:
        result = publication.publish_comment(
            root / "plans" / pending["plan"], expected_plan_sha256=pending["plan_digest"],
            expected_comment_sha256=pending["comment_digest"], authorized_repository=config["repository"],
            authorized_mode=publisher["mode"], state_root=publisher["publication_state_root"],
            measurement_grant_sha256=digest, api=publication_worker._api())
        status = result["status"]
        state = "delivering" if status == "stale_reconciliation_pending" else status
    except publication.PublicationBlockedBeforeWrite:
        status = state = "blocked"
    except _ERRORS:
        status, state = "delivery_failed", "delivering"
    if state == "delivering" and attempts >= publication_worker.MAX_ATTEMPTS:
        state = "needs_attention"
    with db:
        db.execute("UPDATE enrichments SET state=? WHERE job=?", (state, job))
    return {"status": state if state == "needs_attention" else status, "job": job}


def tick(path, *, number=None, expected_digest=None):
    config, publisher, digest = load_config(path)
    require(expected_digest is None or digest == expected_digest, "grant_changed")
    require(number is None or (config["mode"] == "dry_run" and count(number, 1)))
    root = worker._private_directory(config["state_root"], create=True)
    now = int(time.time())
    with worker._state(root) as db:
        if db is None:
            return {"status": "busy"}
        _setup(db, digest)
        if (root / "logs").exists():
            worker._rotate_logs(root)
        _expire(db, root, now)
        pending = db.execute("""SELECT * FROM enrichments WHERE state='delivering'
                             AND next_try<=? ORDER BY next_try LIMIT 1""", (now,)).fetchone()
        if pending is None:
            row = _choose(db, _deliveries(config, publisher, now), now, number)
            if row is None:
                return {"status": "idle"}
            if (db.execute("SELECT count(*) FROM enrichments").fetchone()[0] >= worker.MAX_RECEIPTS
                    and not db.execute("SELECT 1 FROM enrichments WHERE job=?", (row["job"],)).fetchone()):
                return {"status": "capacity_reached"}
            try:
                result = _prepare(db, root, config, publisher, row, digest, now)
            except publication.PublicationStateError:
                with db:
                    db.execute("UPDATE enrichments SET state='blocked' WHERE job=?", (row["job"],))
                return {"status": "blocked"}
            if result:
                return result
            pending = db.execute("SELECT * FROM enrichments WHERE job=?", (row["job"],)).fetchone()
        # Recheck both grants after any network reads and immediately before the broker.
        require(load_config(path) == (config, publisher, digest), "grant_changed")
        return _deliver(db, root, config, publisher, pending, digest, now)


def launchd_plan(path, python, output):
    """Write an optional timer plan. Installation is a separate operator action."""
    from . import launchd
    config, _, digest = load_config(path)
    executable = launchd._absolute(python, "Python")
    launchd._executable(executable)
    root = worker._private_directory(config["state_root"], create=True)
    logs = worker._prepare_logs(root)
    plan = dict(Label="com.hyperreview.measurements", StartInterval=60, RunAtLoad=False,
                ProgramArguments=[str(executable), "-B", "-m", "hyperreview.measurement_worker",
                                  "--config", str(path), "--expected-config-sha256", digest],
                ProcessType="Background", Umask=63, WorkingDirectory=str(root),
                StandardOutPath=str(logs / "worker.stdout.log"),
                StandardErrorPath=str(logs / "worker.stderr.log"),
                EnvironmentVariables={"PATH": launchd._PATH, "PYTHONDONTWRITEBYTECODE": "1"})
    return write_bundle({"agent.plist": plistlib.dumps(plan, sort_keys=True)},
                        worker._private_directory(output, create=True))


def main():
    from .launchd import LaunchdError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--pr", type=int, help="Select one retained PR in dry_run mode")
    parser.add_argument("--expected-config-sha256")
    parser.add_argument("--launchd-plan", type=Path, help="Only write a private LaunchAgent plan")
    parser.add_argument("--python", type=Path, help="Installed Python for the LaunchAgent plan")
    args = parser.parse_args()
    try:
        if args.launchd_plan:
            require(args.python and args.pr is None and args.expected_config_sha256 is None)
            print(launchd_plan(args.config, args.python, args.launchd_plan))
            return
        require(args.python is None)
        print(json.dumps(tick(args.config, number=args.pr, expected_digest=args.expected_config_sha256),
                         sort_keys=True))
    except _ERRORS + (LaunchdError,):
        parser.error("Measurement input, delivery state or grant unavailable")


if __name__ == "__main__":
    main()
