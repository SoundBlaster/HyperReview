"""SpecLink M8. Only an independently reviewed single-build binding may leave replay."""

from dataclasses import asdict
import re

from . import intake
from .criterion_binding import Criterion, Mapping, checked_address, render_address
from .feedback import _parse_json_bytes
from .measurements import (EXPERIMENT, address_label, count, hex_id, label, observation, require, sha,
                           source_link, source_path)

REPORT_LIMIT = 4096
RECEIPT_LIMIT = 16384
_FIXED = {"kind": "criterion_evaluation", "trust": "provider_reported", "admission": "not_evaluated"}
_COMMON = _FIXED.keys() | {"reviewDigest", "result", "comparable"}
_REASONS = frozenset(("incompatible_comparison", "missing_policy", "report_mismatch", "policy_drift",
                      "target_drift", "invalid_policy", "invalid_target", "criterion_mismatch",
                      "context_mismatch", "invalid_holdout", "observation_mismatch", "missing_labels",
                      "zero_denominator"))
_IDENTITIES = {"context", "build", "run_link", "passport", "plan", "settings"}
_LABELS = {"resolver", "operation", "metric_version", "control"}
_GOALS = ("loss", "removal")
LEGACY = "single_build_goals.v1"
MAPPED = "single_build_goals.v2"


def decode(raw, expected_sha256, expected_review_digest):
    """Check the closed wire profile without a runtime JSON Schema dependency."""
    require(len(raw) <= REPORT_LIMIT and sha(raw) == expected_sha256, "report_mismatch")
    data = _parse_json_bytes(raw.decode("utf-8"))
    require(type(data) is dict and all(data[k] == v for k, v in _FIXED.items()))
    require(data["reviewDigest"] == expected_review_digest and
            re.fullmatch(r"sha256:[a-f0-9]{64}", expected_review_digest), "review_digest_mismatch")
    if data["result"] == "withheld":
        require(data.keys() == _COMMON | {"reason"} and data["reason"] in _REASONS
                and data["comparable"] is (data["reason"] != "incompatible_comparison"))
    else:
        require(data.keys() == _COMMON | set(_GOALS) and data["comparable"] is True)
        _check_goals(data)
    return data


def _check_goals(data):
    for key in _GOALS:
        goal = data[key]
        require(type(goal) is dict and goal.keys() == {"numerator", "denominator", "met"}
                and type(goal["met"]) is bool
                and count(goal["numerator"]) <= count(goal["denominator"], 1))
    require(data["result"] == ("met" if all(data[k]["met"] for k in _GOALS) else "unmet"))


def read_receipt(raw, grant, review):
    """Check the common single-build scope before decoding any producer report."""
    require(len(raw) <= RECEIPT_LIMIT and sha(raw) == grant["receipt_sha256"], "receipt_mismatch")
    data = _parse_json_bytes(raw.decode("utf-8"))
    require(data["profile"] == grant["profile"] and data["head_sha"] == review.head_sha
            and data["origin"] == "direct" and data["split"] == "holdout"
            and data["mode"] == "single_build" and data["build_matches_head"] is True
            and data["declaration_revision"] == grant["declaration_revision"]
            and hex_id(data["declaration_revision"], 40) and hex_id(data["producer_revision"], 40)
            and all(hex_id(data[k]) for k in _IDENTITIES) and all(label(data[k]) for k in _LABELS)
            and type(data["selector"]) is str and 1 <= len(data["selector"]) <= 256,
            "scope_mismatch")
    path = data["resolved_path"]
    require(type(path) is list and 1 <= len(path) <= 16 and all(label(v) for v in path)
            and path[-1] == data["control"] and count(data["resolved_count"]) == 1
            and data["criterion_matches_obligation"] is True, "ambiguous_mapping")
    return data


def bind_source(projection, data, grant, api):
    review = projection.review
    matched = [source for source in projection.sources if source["id"] == grant["source_id"]
               and source["side"] == "after" and source["revision"] == review.head_sha]
    addresses = projection.addresses("after", {grant["source_id"]})
    require(len(matched) == len(addresses) == 1 and addresses[0][0] == grant["architecture_id"]
            and address_label(addresses[0][1]), "ambiguous_mapping")
    source = matched[0]
    blobs = data["inputs"]
    require(blobs.keys() == {"map", "sheet", "implementation"}
            and blobs["map"]["path"].endswith(".hc") and blobs["sheet"]["path"].endswith(".hcs")
            and blobs["implementation"]["path"] == source["path"])
    entries = intake.tree(api, review.repository, review.head_sha)
    for key, pin in blobs.items():
        path = pin["path"]
        require(source_path(path) and intake.exclusion(path) in (None, "unsupported_format")
                and hex_id(pin["sha256"]) and hex_id(entries.get(path, {}).get("sha"), 40),
                "unverified_input")
        blob, error = intake.source(api, review.repository, review.head_sha, path, entries, 1048576)
        require(not error and blob["content_sha256"] == pin["sha256"], "unverified_input")
        if key == "implementation":
            lines = blob["content"].splitlines(keepends=True)
            start, end = source["line_start"], source["line_end"]
            require(1 <= start <= end <= len(lines) and "".join(lines[start-1:end]) == source["content"],
                    "source_mismatch")
    return source, addresses[0][1]


def collect(projection, receipt, raw, grant, api):
    """The operator pins the reviewed receipt and the projection mapping independently."""
    require(grant["review"] == asdict(projection.review) and grant["profile"] == EXPERIMENT
            and grant["display"] in (LEGACY, MAPPED), "attachment_mismatch")
    data = read_receipt(receipt, grant, projection.review)
    require(data["units"] == {"loss": "baseline_covered_ends", "removal": "labelled_background_points"}
            and hex_id(data["target"]) and hex_id(data["policy"]) and label(data["output"])
            and re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,6})?", data["factor"]), "scope_mismatch")
    report = decode(raw, data["report_sha256"], data["review_digest"])
    require(report["result"] != "withheld", "withheld")
    criterion = Criterion(data["declaration_revision"], data["spec"], data["pointer"], data["obligation"])
    values = {k: data[k] for k in ("control", "output", "factor")}
    if grant["display"] == MAPPED:
        values["address"] = checked_address(Mapping.parse(grant["mapping"]), data["passport"],
                                            data["plan"], criterion)
    else:
        # Legacy grants cover only the node and pointer. The receipt pins the declaration privately.
        values.update(spec=criterion.node_id, pointer=criterion.pointer)
    source, node = bind_source(projection, data, grant, api)
    values.update({k: report[k] for k in (*_GOALS, "result")})
    values.update(node=node, path=source["path"], line=source["line_start"])
    return observation(projection, EXPERIMENT, raw, {"receipt_sha256": sha(receipt),
                       "grant_sha256": intake.digest(grant), "declaration_revision": criterion.revision}, values)


def render(review, values):
    _check_goals(values)
    require(all(label(values[k]) for k in ("control", "output"))
            and address_label(values["node"])
            and re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,6})?", values["factor"]))
    experiment = values["control"] + " ×" + values["factor"] + " → " + values["output"]
    link = source_link(review, values["path"], values["line"], values["node"])
    if "address" in values:
        title = "SpecLink · одна сборка · " + experiment
        lines = ["**Локальный критерий** · " + values["result"] + " · " + link,
                 render_address(**values["address"]) + " · direct holdout"]
    else:
        # Preserve the exact bytes of already frozen v1 plans.
        require(label(values["spec"]) and re.fullmatch(r"/acceptance/(0|[1-9][0-9]{0,5})", values["pointer"]))
        title = "SpecLink · одна сборка · " + experiment + " · " + values["result"]
        lines = [link + " · `" + values["spec"] + "#" + values["pointer"] + "` · direct holdout"]
    for key, unit in zip(_GOALS, ("Потеряно ранее покрытых концов", "Исключено размеченных фоновых точек")):
        goal = values[key]
        outcome = "met" if goal["met"] else "unmet"
        lines.append(f"{unit} · {goal['numerator']}/{goal['denominator']} · {outcome}")
    if "address" in values:
        lines.append("**Результат для пользователя** · нет отдельного измерения в отчёте.")
    lines.append("`provider_reported` · `admission=not_evaluated`")
    return title, "\n\n".join(lines)
