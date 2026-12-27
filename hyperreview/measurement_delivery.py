"""Derive one opt-in PATCH plan from a confirmed immutable publication."""

from uuid import UUID

from . import intake, measurements, publication, publication_worker, tracking, worker
from .feedback import FeedbackError, _parse_json_bytes
from .measurements import (Review, count, hex_id, private_input, read_projection, require, sha)
from .storage import write_bundle


def _directory(root, key):
    require(type(key) is str and str(UUID(key)) == key)
    return worker._private_directory(root / key)


def load_original(root, row):
    """Read retained data without cleaning, refreshing, or replanning any artifacts."""
    require(row["state"] == "published" and hex_id(row["job"]))
    count(row["comment_id"], 1)
    directory = _directory(root / "plans", row["plan"])
    raw = private_input(directory / "plan.json", 262144)
    body = private_input(directory / "comment.md", publication.MAX_COMMENT_BYTES)
    require(sha(raw) == row["plan_digest"] and sha(body) == row["comment_digest"], "plan_mismatch")
    original = _parse_json_bytes(raw)
    require(original["schema"] == publication.PLAN_SCHEMA and original["status"] == "ready"
            and original["tracking_status"] == "confirmed" and original["repository"] == row["repository"]
            and original["pr"] == row["pr"] and original["comment_id"] in (None, row["comment_id"])
            and (original["review_gate"] or {}).get("url") == row["review_gate_url"])
    bundle = _directory(root / "snapshots", row["snapshot"])
    require(publication_worker._snapshot_identity(bundle, cleanup=False) == row["identity_digest"])
    event = tracking.build_event(bundle)
    require(intake.digest(event) == row["event_digest"]
            and publication._tracking_state(bundle, event)[0] == "confirmed")
    projection = read_projection(bundle, original["preview_sha256"])
    require(projection.review == Review.from_plan(original), "snapshot_mismatch")
    preview = private_input(bundle / "preview-compact.md", publication.MAX_COMMENT_BYTES)
    require(sha(preview) == projection.review.preview_sha256)
    return projection, original, body, preview


def plan_update(row, original, body, preview, observations, grant_sha256, output_root):
    review = Review.from_plan(original)
    prefix = (publication.COMMENT_MARKER + "\n\n").encode() + preview
    require(body.startswith(prefix) and sha(preview) == review.preview_sha256
            and sha(body) == row["comment_digest"] and hex_id(grant_sha256))
    suffix = measurements.render_suffix(review, observations).encode()
    updated = prefix + suffix + body[len(prefix):]
    require(len(updated) <= publication.MAX_COMMENT_BYTES, "comment_budget")
    plan = dict(original, schema=publication.MEASURED_PLAN, action="update",
                comment_id=count(row["comment_id"], 1), original_plan_sha256=row["plan_digest"],
                original_comment_sha256=row["comment_digest"], measurement_grant_sha256=grant_sha256,
                measurements=observations, measurement_renderer=measurements.renderer_version(observations))
    raw = intake.encoded(plan)
    require(len(raw) <= 262144, "plan_budget")
    directory = write_bundle({"plan.json": raw, "comment.md": updated},
                             worker._private_directory(output_root, create=True))
    return directory, sha(raw), sha(updated)


def strip_suffix(plan, body, preview_body, grant_sha256):
    """Reverse the rendered suffix after the broker removed the gate and CI blocks."""
    try:
        require(plan["action"] == "update" and plan["measurement_grant_sha256"] == grant_sha256
                and hex_id(grant_sha256) and hex_id(plan["original_plan_sha256"])
                and count(plan["measurement_renderer"]) == measurements.renderer_version(plan["measurements"]))
        suffix = measurements.render_suffix(Review.from_plan(plan), plan["measurements"])
        require(preview_body.endswith(suffix))
        clean = preview_body[:-len(suffix)]
        start = len(publication.COMMENT_MARKER + "\n\n") + len(clean)
        require(sha((body[:start] + body[start+len(suffix):]).encode()) == plan["original_comment_sha256"])
        return clean
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise publication.PublicationError("Invalid measurement attachment") from None


def confirm_original(path, plan):
    """Only the currently completed primary receipt may authorize this patch."""
    try:
        receipt = _parse_json_bytes(private_input(path, 65536))
        require(receipt["schema"] == "hyperreview.publication-receipt.v1"
                and receipt["status"] == "completed"
                and all(receipt[k] == plan[k] for k in ("repository", "pr", "comment_id"))
                and receipt["plan_sha256"] == plan["original_plan_sha256"]
                and receipt["comment_sha256"] == plan["original_comment_sha256"])
    except (FeedbackError, worker.WorkerError, OSError, KeyError, TypeError, ValueError):
        raise publication.PublicationBlockedBeforeWrite("Primary receipt changed") from None
