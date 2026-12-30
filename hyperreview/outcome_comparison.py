"""Keep outcomes scoped to one selected case within one measured experiment."""

from collections import Counter
from dataclasses import dataclass

from specification_core import PredicateSpec

from .criterion_binding import correspondence
from .measurements import require
from .outcome_history import History, OUTCOMES


@dataclass(frozen=True, slots=True)
class Transition:
    before: str
    after: str


REGRESSION = PredicateSpec[Transition](
    lambda t: t.before == "met" and t.after == "violated",
    name="measurement_observed_regression",
)


def _change(left, right):
    transition = Transition(left["outcome"], right["outcome"])
    if "unknown" in (transition.before, transition.after):
        return "inconclusive"
    if REGRESSION.is_satisfied_by(transition):
        return "regression"
    return "unchanged" if transition.before == transition.after else "recovery"


def _inventory_delta(previous, current):
    old, new = previous.data, current.data
    require(old["provenance"]["repository"] == new["provenance"]["repository"]
            and old["feature"] == new["feature"] and old["passport_id"] == new["passport_id"],
            "foreign_inventory")
    return dict(input_sha256=previous.digest, revision=old["provenance"]["commit"],
                passport_changed=old["provenance"]["passport_sha256"] != new["provenance"]["passport_sha256"],
                node_changed=old["provenance"]["node_sha256"] != new["provenance"]["node_sha256"],
                criteria=correspondence(previous.criteria, current.criteria))


def _coverage(history):
    events = history.data["activations"]
    for index, criterion in enumerate(history.criteria):
        by_build = {}
        for event in events:
            row = event["obligations"][index]
            counts = by_build.setdefault(event["build"], dict(tests=row["tests"], attempts=0))
            counts["attempts"] += len(row["attempts"])
        yield dict(criterion=criterion.criterion, pointer=criterion.pointer, by_build=by_build)


def _controls(event):
    for row in event["obligations"]:
        for index, case in enumerate(row["attempts"]):
            if not case["selected"]:
                yield dict(sequence=event["sequence"], index=index, criterion=row["criterion"],
                           **{k: case[k] for k in ("scenario_id", "expected", "decision", "received", "effect",
                                                   "decision_correct", "transferred", "outcome", "gap") if k in case})


def compare(history: History, previous: History | None = None):
    data = history.data
    timeline, changes, seen = [], [], set()
    prior = None
    totals = Counter()
    for event, case in zip(data["activations"], history.selected, strict=True):
        build = event["build"]
        for row in event["obligations"]:
            totals.update(a["outcome"] for a in row["attempts"])
        current = dict(build=build, sequence=event["sequence"], enabled=event["enabled"],
                       activation=event["id"], attempt=case["id"], journal_sha256=case["journal_sha256"],
                       reactivated=event["enabled"] and build in seen, **{k: case[k] for k in (
                           "expected", "decision", "decision_correct", "received", "transferred",
                           "effect", "outcome", "last", "gap")})
        if "scenario_id" in case:
            current["scenario_id"] = case["scenario_id"]
        timeline.append(current)
        if not event["enabled"]:
            continue
        if prior is not None and prior["build"] != build:
            changes.append(dict(before=prior["sequence"], after=event["sequence"],
                                change=_change(prior, current)))
        seen.add(build)
        prior = current

    # Select once for the Markdown and both sketches. A later recovery is a
    # separate observation, not a reason to discard the regression.
    highlight = next((p for p in reversed(changes) if p["change"] == "regression"),
                     changes[-1] if changes else None)
    return dict(schema="hyperreview.outcome_comparison.v1", input_sha256=history.digest,
                highlighted_transition=highlight, last_enabled=prior["sequence"] if prior else None,
                inventory_delta=_inventory_delta(previous, history) if previous else None,
                coverage=list(_coverage(history)), timeline=timeline, transitions=changes,
                controls=[c for event in data["activations"] for c in _controls(event)],
                totals={key: totals[key] for key in OUTCOMES},
                **{k: data[k] for k in ("trust", "scope", "admission", "feature", "passport_id",
                                         "node", "focus", "provenance", "builds")})


def sketch(focus, case):
    """Hypercode class annotations describe this observation, never execution order."""
    decision = "" if case["decision_correct"] else ".Incorrect"
    transfer = "" if case["transferred"] else ".Mismatch"
    return (f'{focus["feature_role"]}\n'
            f'  {focus["decision_role"]}{decision}\n'
            f'  {focus["consumer_role"]}{transfer}\n'
            f'  {focus["effect_role"]}.{case["outcome"].capitalize()}\n')


def sketches(result):
    pair = result["highlighted_transition"]
    if pair is None:
        return {}
    return {side + ".hc": sketch(result["focus"], result["timeline"][pair[side]])
            for side in ("before", "after")}
