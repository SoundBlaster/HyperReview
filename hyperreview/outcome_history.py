"""Decode a pinned, local SpecLink history. No Git, model or artifact execution."""

from dataclasses import dataclass
import re

from .criterion_binding import Criterion
from .feedback import _parse_json_bytes
from .measurements import count, hex_id, label, require, sha


LIMIT = 128 * 1024
ROLES = ("feature_role", "decision_role", "consumer_role", "effect_role")
OUTCOMES = ("met", "violated", "unavailable", "unknown")
V2 = "speclink.outcome_history.v2"


@dataclass(frozen=True, slots=True)
class History:
    data: dict
    digest: str
    criteria: tuple[Criterion, ...]
    selected: tuple[dict, ...]


def _fields(data, names):
    require(type(data) is dict and data.keys() == set(names.split()), "invalid_history_fields")


def _unique(value, seen):
    require(hex_id(value) and value not in seen, "ambiguous_history_identity")
    seen.add(value)


def _provenance(pins, repository, revision):
    _fields(pins, "repository commit source_count run passport_sha256 node_sha256 plan_sha256 "
            "replay_sha256 sources_sha256 policy_sha256 evidence_sha256")
    require(type(repository) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,39}/[A-Za-z0-9_.-]{1,100}", repository)
            and pins["repository"] == repository and pins["commit"] == revision
            and hex_id(revision, 40), "history_revision_mismatch")
    count(pins["source_count"], 1)
    require(all(hex_id(v) for k, v in pins.items() if k == "run" or k.endswith("_sha256")))


def _inventory(data, revision):
    rows = data["criteria"]
    require(type(rows) is list and 1 <= len(rows) <= 128)
    criteria = []
    for row in rows:
        _fields(row, "id pointer")
        criteria.append(Criterion(revision, data["node"], row["pointer"], row["id"]))
    require(len(rows) == len({c.criterion for c in criteria}) == len({c.address for c in criteria}),
            "ambiguous_mapping")
    focus = data["focus"]
    _fields(focus, "criterion conditions_sha256 unit feature_role decision_role consumer_role effect_role")
    require(focus["criterion"] in [c.criterion for c in criteria] and hex_id(focus["conditions_sha256"])
            and label(focus["unit"]) and all(type(focus[k]) is str and
            re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", focus[k]) for k in ROLES)
            and len(set(focus[k] for k in ROLES)) == len(ROLES), "invalid_history_focus")
    return tuple(criteria)


def _builds(rows):
    require(type(rows) is list and len(rows) >= 2)
    artifacts = {}
    for row in rows:
        _fields(row, "id artifact_sha256 configuration_sha256 test_bundle_sha256")
        require(label(row["id"]) and all(hex_id(v) for k, v in row.items() if k != "id"))
        artifacts[row["id"]] = row["artifact_sha256"]
    require(len(rows) == len(artifacts) == len(set(artifacts.values())), "ambiguous_build")
    return artifacts


def _scenario(value):
    require(type(value) is str and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value), "invalid_scenario_id")
    return value


def _attempt(item, enabled, seen, scenarios):
    _fields(item, "id operation journal_sha256 conditions_sha256 expected decision received effect "
            "executed selected decision_correct transferred outcome gap last" +
            (" scenario_id" if scenarios is not None else ""))
    if scenarios is not None:
        scenario = _scenario(item["scenario_id"])
        require(scenario not in scenarios, "duplicate_scenario_id")
        scenarios.add(scenario)
    for key in ("id", "operation", "journal_sha256"):
        _unique(item[key], seen)
    count(item["expected"])
    status, gap = item["outcome"], item["gap"]
    require(item["executed"] is enabled and type(item["selected"]) is bool
            and hex_id(item["conditions_sha256"]) and label(item["last"]) and status in OUTCOMES
            and (gap is None if status == "met" else label(gap)))
    if not enabled:
        require(status == "unavailable" and all(item[k] is None for k in
                ("decision", "received", "effect", "decision_correct", "transferred")))
        return
    decision, received = count(item["decision"]), count(item["received"])
    require(type(item["decision_correct"]) is bool and item["transferred"] is (decision == received)
            and status != "unavailable")
    if status == "unknown":
        require(item["effect"] is None)
    else:
        # The producer owns the oracle (including tolerances and non-numeric conditions).
        count(item["effect"])


def _activations(data, criteria, artifacts):
    events, focus = data["activations"], data["focus"]
    planned = data["schema"] == V2
    require(type(events) is list)
    seen, tests, selected = set(), {}, []
    for index, event in enumerate(events):
        _fields(event, "id sequence build artifact_sha256 enabled obligations" +
                (" selected_scenario_id" if planned else ""))
        if planned:
            _scenario(event["selected_scenario_id"])
        _unique(event["id"], seen)
        build, rows = event["build"], event["obligations"]
        require(count(event["sequence"]) == index and label(build) and build in artifacts
                and event["artifact_sha256"] == artifacts[build] and type(event["enabled"]) is bool
                and type(rows) is list and len(rows) == len(criteria), "invalid_activation")
        for criterion, row in zip(criteria, rows):
            _fields(row, "criterion tests attempts")
            require(row["criterion"] == criterion.criterion and type(row["attempts"]) is list,
                    "history_inventory_mismatch")
            key = (build, criterion.criterion)
            require(tests.setdefault(key, count(row["tests"])) == row["tests"], "changed_build_tests")
            scenarios = set() if planned else None
            for item in row["attempts"]:
                _attempt(item, event["enabled"], seen, scenarios)
            picks = [a for a in row["attempts"] if a["selected"]]
            require(len(picks) == int(criterion.criterion == focus["criterion"]), "ambiguous_focus")
            if picks:
                if planned:
                    require(picks[0]["scenario_id"] == event["selected_scenario_id"], "scenario_selection_mismatch")
                require(picks[0]["conditions_sha256"] == focus["conditions_sha256"]
                        and (not selected or selected[0]["expected"] == picks[0]["expected"]),
                        "different_conditions")
                selected.append(picks[0])
    require({e["build"] for e in events} == artifacts.keys(), "unactivated_build")
    return tuple(selected)


def decode(raw, digest, repository, revision):
    require(len(raw) <= LIMIT and hex_id(digest) and sha(raw) == digest, "history_digest_mismatch")
    data = _parse_json_bytes(raw.decode("utf-8"))
    _fields(data, "schema trust admission scope feature passport_id node criteria builds activations "
            "focus provenance")
    require(data["schema"] in ("speclink.outcome_history.v1", V2) and data["trust"] == "provider_reported"
            and data["scope"] == "local" and data["admission"] == "not_evaluated"
            and label(data["feature"]) and label(data["passport_id"]), "invalid_history")
    _provenance(data["provenance"], repository, revision)
    criteria = _inventory(data, revision)
    selected = _activations(data, criteria, _builds(data["builds"]))
    return History(data, digest, criteria, selected)
