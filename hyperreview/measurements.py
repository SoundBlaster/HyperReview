"""Revision-bound supporting observations. No model, tracking or publication calls."""

from dataclasses import asdict, dataclass
import hashlib
import re
from typing import final

from specification_core import Specification, TraceRecorder

from . import intake
from .feedback import _parse_json_bytes, _read_bounded_regular, _safe_bundle


class MeasurementError(ValueError):
    """Closed reason codes only. Never include source or producer text."""


def require(condition, code="invalid_measurement"):
    if not condition:
        raise MeasurementError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def hex_id(value, length=64):
    return type(value) is str and re.fullmatch("[0-9a-f]{%d}" % length, value) is not None


def label(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.-]{0,95}", value)


def address_label(value):
    return type(value) is str and re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_-]{0,95}(?:#[A-Za-z][A-Za-z_0-9.-]{0,126})?", value)


def source_path(path):
    return (type(path) is str and len(path) <= 240
            and all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in (".", "..")
                    for part in path.split("/")))


def count(value, minimum=0):
    require(type(value) is int and minimum <= value < 2**63)
    return value


def private_input(path, limit):
    from .worker import _private_file
    return _read_bounded_regular(_private_file(path), limit)


@dataclass(frozen=True, slots=True)
class Review:
    repository: str
    pr: int
    base_sha: str
    merge_base_sha: str
    head_sha: str
    preview_sha256: str
    request_digest: str
    result_digest: str

    def __post_init__(self):
        require(self.repository in intake.ALLOWLIST)
        count(self.pr, 1)
        require(all(hex_id(x, 40) for x in (self.base_sha, self.merge_base_sha, self.head_sha)))
        require(all(hex_id(x) for x in (self.preview_sha256, self.request_digest, self.result_digest)))

    @classmethod
    def from_plan(cls, plan):
        return cls(**{key: plan[key] for key in cls.__annotations__})


@dataclass(frozen=True, slots=True)
class Projection:
    review: Review
    sources: tuple
    nodes: tuple
    before_hc: str = ""
    after_hc: str = ""

    def addresses(self, side, refs):
        matched = [node for node in self.nodes if refs.intersection(node[side + "_refs"])]
        if len(matched) != 1:
            return []
        node = matched[0]
        role, identity = node[side + "_role"], node["architecture_id"]
        if sum(item[side + "_role"] == role for item in self.nodes) > 1:
            # A private identity is not necessarily a visible Hypercode selector.
            role += identity
            hc = self.before_hc if side == "before" else self.after_hc
            if sum(line.strip() == role for line in hc.splitlines()) != 1:
                return []
        return [(identity, role)]


def read_projection(bundle, preview_sha256):
    from . import publication
    bundle = _safe_bundle(bundle)
    event, request, result, _, _ = publication._read_local_preview(bundle, preview_sha256)
    evidence = _parse_json_bytes(_read_bounded_regular(bundle / "evidence.json", 262144))
    metadata = event["metadata"]
    require(evidence.pop("evidence_digest") == intake.digest(evidence)
            == metadata["evidence_digest"] == request["evidence_digest"]
            and all(evidence[key] == request[key] for key in
                    ("repository", "pr", "head_sha", "merge_base_sha")), "snapshot_mismatch")
    review = Review(request["repository"], request["pr"], evidence["base_sha"],
                    request["merge_base_sha"], request["head_sha"], preview_sha256,
                    metadata["request_digest"], metadata["result_digest"])
    return Projection(review, tuple(request["sources"]), tuple(result["identity_map"]),
                      result["before_hc"], result["after_hc"])


@dataclass(frozen=True, slots=True)
class Comparison:
    review: Review
    repository: str
    pr: int
    base: str
    head: str


@final
class SameRevisionPair(Specification[Comparison]):
    """v1 producers compare branch tips. A diverged base has a different scope."""
    __slots__ = ()

    def __init__(self):
        super().__init__("measurement_same_revision_pair")
        self._seal()

    def _evaluate(self, candidate: Comparison, recorder: TraceRecorder | None) -> bool:
        del recorder
        target = candidate.review
        return (candidate.repository == target.repository and type(candidate.pr) is int
                and candidate.pr == target.pr and candidate.head == target.head_sha
                and candidate.base == target.base_sha == target.merge_base_sha)


STATIC = "SpecificationMetrics.v12"
EXPERIMENT = "SpecLink.criterion_evaluation.v1"
OUTCOMES = "HyperReview.paired_counts.v1"


def observation(projection, profile, raw, pins, values):
    return {"schema": "hyperreview.measurement.v1", "profile": profile,
            "review": asdict(projection.review), "input_sha256": sha(raw),
            "provenance": pins, "values": values}


def renderer_version(observations):
    return 2 if any(item["profile"] == OUTCOMES or
                    (item["profile"] == EXPERIMENT and "address" in item["values"])
                    for item in observations) else 1


def render_suffix(review, observations):
    """Only producer-specific fixed renderers may serialize display fields."""
    from . import paired_counts, speclink, specification_metrics
    renderers = {STATIC: specification_metrics.render, EXPERIMENT: speclink.render,
                 OUTCOMES: paired_counts.render}
    require(type(observations) is list and 1 <= len(observations) <= 2)
    if len(observations) == 2:
        require(sum(item["profile"] == STATIC for item in observations) == 1, "duplicate_channel")
    blocks = []
    for item in observations:
        profile = item["profile"]
        require(item["schema"] == "hyperreview.measurement.v1" and profile in renderers
                and item["review"] == asdict(review) and hex_id(item["input_sha256"]))
        blocks.append(renderers.pop(profile)(review, item["values"]))
    return "".join("\n\n<details>\n<summary>" + title + "</summary>\n\n" +
                   text + "\n\n</details>" for title, text in blocks)


def source_link(review, path, line, title):
    require(source_path(path) and (label(title) or address_label(title)))
    count(line, 1)
    return f"[`{title}`](https://github.com/{review.repository}/blob/{review.head_sha}/{path}#L{line})"


def outcome_bundle(history, previous=None):
    """Return a private replay bundle, separate from all review suffix renderers."""
    from . import outcome_comparison, outcome_preview
    result = outcome_comparison.compare(history, previous)
    sketches = outcome_comparison.sketches(result)
    return {"outcomes.json": intake.encoded(result),
            "outcomes.md": outcome_preview.render(result, sketches).encode(),
            **{name: value.encode() for name, value in sketches.items()}}
