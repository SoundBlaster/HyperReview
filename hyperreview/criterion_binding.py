"""Match a provider's claim to an independently reviewed SpecLink v2 pointer list."""

from dataclasses import dataclass
import re

from specification_core import PredicateSpec

from .measurements import count, hex_id, label, require


def valid_address(revision, node_id, pointer):
    return (hex_id(revision, 40) and label(node_id) and type(pointer) is str
            and re.fullmatch(r"/acceptance/(0|[1-9][0-9]{0,5})", pointer) is not None)


@dataclass(frozen=True, slots=True)
class Criterion:
    revision: str
    node_id: str
    pointer: str
    criterion: str

    def __post_init__(self):
        require(valid_address(self.revision, self.node_id, self.pointer) and label(self.criterion),
                "invalid_criterion")

    @property
    def address(self):
        return self.revision, self.node_id, self.pointer


@dataclass(frozen=True, slots=True)
class Mapping:
    revision: str
    passport: str
    plan: str
    criteria: tuple[Criterion, ...]

    @classmethod
    def parse(cls, data):
        require(type(data) is dict and data.keys() == {
            "schema_version", "revision", "passport_digest", "plan_digest", "pointers"}
            and count(data["schema_version"]) == 2
            and type(data["pointers"]) is list and 1 <= len(data["pointers"]) <= 128,
            "invalid_mapping")
        pins = (data["passport_digest"], data["plan_digest"])
        require(all(type(pin) is str and re.fullmatch(r"sha256:[0-9a-f]{64}", pin) for pin in pins))
        rows = []
        for row in data["pointers"]:
            require(type(row) is dict and row.keys() == {"node_id", "pointer", "criterion"})
            rows.append(Criterion(data["revision"], **row))
        require(len(rows) == len({r.criterion for r in rows}) == len({r.address for r in rows}),
                "ambiguous_mapping")
        return cls(data["revision"], pins[0][7:], pins[1][7:], tuple(rows))


@dataclass(frozen=True, slots=True)
class Claim:
    mapping: Mapping
    passport: str
    plan: str
    criterion: Criterion


REVIEWED_CRITERION = PredicateSpec[Claim](
    lambda claim: claim.passport == claim.mapping.passport and claim.plan == claim.mapping.plan
    and claim.criterion in claim.mapping.criteria,
    name="measurement_reviewed_criterion",
)


def checked_address(mapping, passport, plan, criterion):
    require(REVIEWED_CRITERION.is_satisfied_by(Claim(mapping, passport, plan, criterion)),
            "criterion_mismatch")
    return dict(revision=criterion.revision, node_id=criterion.node_id, pointer=criterion.pointer)


def render_address(revision, node_id, pointer):
    require(valid_address(revision, node_id, pointer))
    return f"`{node_id}#{pointer}` · rev `{revision[:12]}`"


def correspondence(before: tuple[Criterion, ...], after: tuple[Criterion, ...]):
    """Within one feature/passport identity, follow IDs and retain both addresses."""
    old, new = ({c.criterion: c for c in items} for items in (before, after))
    require(len(old) == len(before) and len(new) == len(after), "ambiguous_mapping")
    rows = []
    for key in sorted(old.keys() | new.keys()):
        left, right = old.get(key), new.get(key)
        if left is None:
            status = "added"
        elif right is None:
            status = "removed"
        else:
            status = "same_address" if left.address[1:] == right.address[1:] else "moved"
        rows.append(dict(criterion=key, status=status, before=left.address if left else None,
                         after=right.address if right else None))
    return rows
