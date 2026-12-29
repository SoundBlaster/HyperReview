"""Exact correspondence within one symbol namespace. No inferred renames or calls."""

from dataclasses import dataclass

from specification_core import PredicateSpec

from .measurements import require


@dataclass(frozen=True, slots=True)
class Scope:
    module: str
    language: str
    generator: str
    platform_digest: str
    format_digest: str
    profile: str


@dataclass(frozen=True, slots=True)
class Pair:
    before: Scope
    after: Scope
    base: str
    head: str
    expected_base: str
    expected_head: str


COMPARABLE_SYMBOLS = PredicateSpec[Pair](
    lambda pair: pair.before == pair.after and pair.base != pair.head
    and (pair.base, pair.head) == (pair.expected_base, pair.expected_head),
    name="measurement_comparable_symbol_graphs",
)


def _counts(before, after):
    return {"before": len(before), "after": len(after), "matched": len(before & after),
            "before_only": len(before - after), "after_only": len(after - before)}


def match(pair, before, after, selected_before=None, selected_after=None):
    """Inputs are unique precise-ID indexes. A selection is a view, never a join key."""
    require(COMPARABLE_SYMBOLS.is_satisfied_by(pair), "incompatible_graphs")
    require((selected_before is None) == (selected_after is None), "incomplete_selection")
    left, right = before.keys(), after.keys()
    require(all(before[key]["kind"] == after[key]["kind"] for key in left & right),
            "symbol_kind_mismatch")
    result = {"module_counts": _counts(left, right)}
    if selected_before is not None:
        require(selected_before.keys() <= left and selected_after.keys() <= right)
        result["selection_counts"] = _counts(selected_before.keys(), selected_after.keys())
        keys = selected_before.keys() | selected_after.keys()
    else:
        keys = left | right
    # Preserve both module occurrences even when one side dropped out of the selection.
    result["symbols"] = [
        {"precise": key, "before": before.get(key), "after": after.get(key),
         **({"selection_before": selected_before.get(key), "selection_after": selected_after.get(key)}
            if selected_before is not None else {})}
        for key in sorted(keys)
    ]
    return result
