"""Read only the pinned plan and JSON observations from a private PlayerResume archive."""

import json
import math
from uuid import UUID

from .feedback import _parse_json_bytes
from .measurements import count, private_input, require, sha
from .outcome_history import LIMIT
from .worker import _private_directory


# Directory names belong to the format 2 adapter, never to the supplied plan.
EPISODES = ("initial", "disabled", "enabled", "rollback")
TAGS = {"clip-a": 42, "clip-b": 21}


def _digest(value):
    return sha((json.dumps(value, allow_nan=False, sort_keys=True, indent=2) + "\n").encode())


def _identity(value, seen=None):
    require(type(value) is str and str(UUID(value)) == value.lower())
    identity = sha(value.lower().encode("ascii"))
    if seen is not None:
        require(identity not in seen, "reused_player_identity")
        seen.add(identity)
    return identity


def _read(path, pin):
    raw = private_input(path, LIMIT)
    require(sha(raw) == pin, "foreign_player_evidence")
    return _parse_json_bytes(raw.decode("utf-8"))


def _frame(frame, slot, operation, previous):
    fields = "slot operation media marker positionMS presentedTime droppedBeforePresentation"
    require(frame.keys() == set(fields.split()) and frame["slot"] == slot and frame["operation"] == operation)
    time = frame["presentedTime"]
    require(type(time) in (float, int) and previous < time < math.inf, "invalid_frame_order")
    position = count(frame["positionMS"])
    # The observer encodes a six-bit clip tag followed by ten ticks in 100 ms units.
    require(position <= 60000 and position % 100 == 0 and count(frame["droppedBeforePresentation"]) < 5
            and frame["marker"] == f"{TAGS[frame['media']]:06b}{position // 100:010b}", "invalid_frame")
    return time


def _target(case, journal, claim, seen):
    media, prior = case["media"], case["prior"]
    source, target, time = "api", count(case["apiMS"]), 0
    require(media in TAGS)
    if prior is not None:
        require(prior["media"] in TAGS)
    if prior is None:
        require("prior" not in journal)
    elif prior["positionMS"] is None:
        require(journal["prior"] == dict(media=prior["media"], slot="prior"))
    else:
        previous = journal["prior"]
        require(previous["media"] == prior["media"] and previous["positionMS"] == count(prior["positionMS"])
                and _identity(previous["operation"], seen) != claim["operation"])
        time = _frame(previous, "prior", previous["operation"], time)
        if previous["media"] == media:
            source, target = "player", previous["positionMS"]
    require(count(case["expected"]["ms"]) == target and case["expected"] == dict(source=source, ms=target)
            and claim["expected"] == target,
            "inconsistent_player_target")
    return source, time


def _delivery(journal, claim, source, seen):
    samples = journal["samples"]
    require(journal["source"] in ("api", "player") and journal["handoff"] == "linked"
            and count(journal["calls"]) == 1 and count(journal["entryMS"]) == claim["received"]
            and claim["decision_correct"] is (source == journal["source"] and claim["decision"] == claim["expected"]))
    require(type(samples) is list and len(samples) == 3)
    after = None
    _identity(samples[0]["call"], seen)
    for item, point in zip(samples, ("decision", "input", "output"), strict=True):
        require(item["operation"] == journal["operation"] and item["call"] == samples[0]["call"]
                and item["point"] == point and item.get("after") == after)
        _identity(item["event"], seen)
        after = item["event"]
    decision, argument, accepted = (count(item["code"]) for item in samples)
    errors = journal.keys() & {"firstError", "laterError"}
    require(decision == claim["decision"] and argument == claim["received"] and accepted + len(errors) == 1
            and ("firstError" not in errors or journal.keys().isdisjoint({"frame", "later"}))
            and ("laterError" not in errors or "later" not in journal))


def _observe(journal, case, claim, enabled, seen):
    if not enabled:
        require(journal["source"] == "disabled" and count(journal["calls"]) == 0 and journal["samples"] == []
                and journal.keys().isdisjoint({"prior", "entryMS", "handoff", "frame", "later", "firstError", "laterError"}))
        return dict(target_source=None, decision_source=None, frames=[])
    source, time = _target(case, journal, claim, seen)
    _delivery(journal, claim, source, seen)
    frames = []
    for key, slot in (("frame", "first"), ("later", "later")):
        if key in journal:
            frame = journal[key]
            time = _frame(frame, slot, journal["operation"], time)
            frames.append(dict(slot=slot, same_media=frame["media"] == case["media"], ms=frame["positionMS"]))
    require(journal.get("frame", {}).get("positionMS") == claim["effect"], "first_frame_mismatch")
    # Keep pre-decision inputs, including zero. The consumer argument is not an oracle.
    return dict(target_source=source, decision_source=journal["source"], api_ms=case["apiMS"],
                known_ms=claim["expected"] if source == "player" else None, frames=frames)


def read(root, history, sources):
    """Join in plan order. Names locate files only after binding the trusted attempt."""
    root = _private_directory(root)
    pins = history.data["provenance"]
    plan = _read(root / "plan.json", pins["plan_sha256"])
    comparison = _read(root / "outcomes.json", pins["evidence_sha256"])
    require(comparison["plan"] == pins["plan_sha256"] and type(comparison["attempts"]) is list)
    evidence = iter(comparison["attempts"])
    require(plan["format"] == 2 and plan["dirty"] is False and plan["commit"] == pins["commit"]
            and _identity(plan["run"]) == pins["run"] and _digest(plan["policy"]) == pins["policy_sha256"]
            and _digest(plan["sources"]) == pins["sources_sha256"] and len(plan["sources"]) == pins["source_count"]
            and all(plan["sources"][path] == digest for path, digest in sources.items()), "foreign_player_plan")
    policy = plan["policy"]
    journal_fields = set(policy["journal"])
    sample_fields = set(policy["sample"])
    seen = {pins["run"]}
    for name, planned, event in zip(EPISODES, plan["history"], history.data["activations"], strict=True):
        require(planned["name"] == name and _identity(planned["id"], seen) == event["id"]
                and planned["build"] == event["build"] and planned["enabled"] is event["enabled"])
        claims = event["obligations"][0]["attempts"]
        for case, claim in zip(planned["cases"], claims, strict=True):
            conditions = {k: case[k] for k in ("mode", "media", "apiMS", "prior", "expected")}
            require(case["name"] == claim["scenario_id"] and _identity(case["attempt"], seen) == claim["id"]
                    and _digest(conditions) == claim["conditions_sha256"])
            scope = next(evidence, None)
            require(scope is not None and scope["artifact"] == event["artifact_sha256"]
                    and scope["journal"] == claim["journal_sha256"] and scope["activation"] == planned["id"]
                    and scope["attempt"] == case["attempt"] and scope["outcome"] == claim["outcome"],
                    "foreign_player_artifact")
            journal = _read(root / name / (claim["scenario_id"] + ".json"), claim["journal_sha256"])
            require(type(journal) is dict and journal.keys() <= journal_fields and type(journal["samples"]) is list
                    and all(type(item) is dict and item.keys() <= sample_fields for item in journal["samples"])
                    and all(journal[key] in policy["observerErrors"]
                            for key in journal.keys() & {"firstError", "laterError"}),
                    "foreign_player_observation")
            require(journal["run"] == plan["run"] and journal["activation"] == planned["id"]
                    and journal["attempt"] == case["attempt"] and _identity(journal["operation"], seen) == claim["operation"]
                    and journal["operation"] == scope["operation"] and journal["freshProcess"] is True
                    and journal["build"] == event["build"]
                    and journal["enabled"] is event["enabled"] and journal["media"] == case["media"] in TAGS
                    and count(journal["apiMS"]) == case["apiMS"] and journal["mode"] == case["mode"],
                    "foreign_player_operation")
            _identity(journal["session"], seen)
            facts = _observe(journal, case, claim, event["enabled"], seen)
            yield dict(facts, requested_media=case["media"], session_scope="fresh_process")
    require(next(evidence, None) is None, "extra_player_evidence")
