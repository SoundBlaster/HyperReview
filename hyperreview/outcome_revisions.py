"""Compare two independent local experiments at matching activation positions."""

from .measurements import require
from .outcome_comparison import REGRESSION, Transition, compare
from .outcome_history import History, ROLES


def _identities(history):
    pins = history.data["provenance"]
    yield from (pins[k] for k in ("run", "plan_sha256", "evidence_sha256", "replay_sha256"))
    for event in history.data["activations"]:
        yield event["id"]
        for row in event["obligations"]:
            for case in row["attempts"]:
                yield case["id"]
                yield case["operation"]
                yield case["journal_sha256"]


def _side(history):
    # Only reuse the independent observations. Build transitions within a run
    # are a different question and must never enter the cross-revision report.
    result = compare(history)
    for row, case in zip(result["timeline"], history.selected, strict=True):
        row["operation"] = case["operation"]
    return {key: result[key] for key in ("input_sha256", "provenance", "node", "focus",
                                         "builds", "coverage", "timeline")}


def _differences(base, head):
    if base["node"] != head["node"]:
        yield "node"
    for key in ("node_sha256", "passport_sha256", "policy_sha256"):
        if base["provenance"][key] != head["provenance"][key]:
            yield key
    if ({r["criterion"]: r["pointer"] for r in base["coverage"]} !=
            {r["criterion"]: r["pointer"] for r in head["coverage"]}):
        yield "criteria"
    for key in ("criterion", *ROLES, "unit", "conditions_sha256"):
        if base["focus"][key] != head["focus"][key]:
            yield key
    if base["timeline"][0]["expected"] != head["timeline"][0]["expected"]:
        yield "expected"
    before, after = ([a["build"] for a in s["timeline"]] for s in (base, head))
    if before != after:
        yield "schedule"
    if any("scenario_id" not in side["timeline"][0] for side in (base, head)):
        yield "scenario_id_missing"
    elif any(left["scenario_id"] != right["scenario_id"]
             for left, right in zip(base["timeline"], head["timeline"])):
        yield "scenario_id"
    old, new = ({b["id"]: b["configuration_sha256"] for b in s["builds"]} for s in (base, head))
    if any(old[k] != new[k] for k in old.keys() & new.keys()):
        yield "configuration_sha256"


def _change(left, right):
    if left["enabled"] != right["enabled"]:
        return "availability_changed"
    if not left["enabled"]:
        return "unavailable"
    transition = Transition(left["outcome"], right["outcome"])
    if "unknown" in (transition.before, transition.after):
        return "inconclusive"
    if REGRESSION.is_satisfied_by(transition):
        return "regression"
    if transition.before == "violated":
        return "recovery" if transition.after == "met" else "persistent_violation"
    return "both_met"


def compare_revisions(base: History, head: History, *, bdd=None):
    old, new = base.data, head.data
    require(old["provenance"]["repository"] == new["provenance"]["repository"]
            and old["provenance"]["commit"] != new["provenance"]["commit"]
            and old["feature"] == new["feature"] and old["passport_id"] == new["passport_id"],
            "invalid_revision_pair")
    require(set(_identities(base)).isdisjoint(_identities(head)), "reused_history_evidence")
    before, after = _side(base), _side(head)
    reasons = list(_differences(before, after))
    metadata = dict(schema="hyperreview.outcome_diff.v1")
    if bdd is not None:
        from . import outcome_scenarios
        outcome_scenarios.attach(before, bdd[0].report)
        outcome_scenarios.attach(after, bdd[1].report)
        reasons.extend(outcome_scenarios.differences(before, after, bdd))
        metadata.update(schema="hyperreview.outcome_diff.v2", bdd_verdict="not_evaluated")
    pairs = []
    if not reasons:
        for left, right in zip(before["timeline"], after["timeline"], strict=True):
            pairs.append(dict(sequence=left["sequence"], build=left["build"],
                              scenario_id=left["scenario_id"], change=_change(left, right)))
            if bdd is not None:
                pairs[-1]["bdd"] = left["bdd"]
    return dict(**metadata, status="not_comparable" if reasons else "comparable",
                reasons=reasons, base=before, head=after, pairs=pairs,
                **{k: old[k] for k in ("scope", "trust", "admission", "feature", "passport_id")})
