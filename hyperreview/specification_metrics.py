"""Bounded reader for paired SpecificationMetrics collection artifacts."""

import io
import re
import stat
import zipfile
import zlib

from .feedback import _parse_json_bytes
from .measurements import (STATIC, Comparison, MeasurementError, SameRevisionPair, address_label,
                           count, hex_id, label, observation, require, sha, source_link, source_path)

ARCHIVE_LIMIT = 4 * 1024 * 1024
_LIMITS = {"before.json": 8 << 20, "after.json": 8 << 20, "diff.json": 1 << 20,
           "provenance.json": 16384, "collection-config.toml": 65536, "scope-manifest.toml": 65536}
_PRIMARY = {"S": "specification_definitions", "U": "remaining_opportunities"}
_COMPLEXITY = {"Σ CC": "cc_sum", "Σ Cog": "cog_sum", "SLOC": "sloc"}
_DUPLICATION = {"пары клонов": "clone_pairs"}
_FUNCTION = {"CC": ("cyclomatic", "cc"), "Cog": ("cognitive", "cog")}


def _archive(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            require(len(entries) == len(_LIMITS) and set(archive.namelist()) == _LIMITS.keys())
            reports = {}
            for entry in entries:
                limit = _LIMITS[entry.filename]
                require(entry.orig_filename == entry.filename and entry.file_size <= limit
                        and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG)
                        and not entry.flag_bits & 1 and entry.compress_type in (0, 8))
                if entry.filename.endswith(".json"):
                    with archive.open(entry) as stream:
                        data = stream.read(limit + 1)
                    require(len(data) == entry.file_size)
                    reports[entry.filename[:-5]] = _parse_json_bytes(data)
            return reports
    except (zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError, OSError):
        raise MeasurementError("invalid_archive") from None


def _total_changes(before, after, diff):
    totals = {}
    for key, field in _PRIMARY.items():
        start, end = (count(x["primary"][field]) for x in (before, after))
        pair = diff["primary"][field]
        require(count(pair["before"]) == start and count(pair["after"]) == end
                and type(pair["delta"]) is int and pair["delta"] == end - start)
        totals[key] = end - start
    for name, fields in (("python_complexity", _COMPLEXITY), ("duplication", _DUPLICATION)):
        old, new, change = (x.get("supplementary", {}).get(name, {}) for x in (before, after, diff))
        if change.get("status") != "comparable":
            continue
        require(old["status"] == new["status"] == "complete" and old["versions"]
                and old["versions"] == new["versions"] and old.get("settings") == new.get("settings"))
        for key, field in fields.items():
            delta = count(new["summary"][field]) - count(old["summary"][field])
            value = change["delta"][field]
            require(type(value) in (int, float) and value == delta)
            totals[key] = delta
    return totals


def _address(projection, snapshot, side, point, metric):
    path, name, line = point["path"], point["name"], count(point["line"], 1)
    sites = snapshot.get("opportunity_sites") or {}
    if (not source_path(path) or not label(name) or sites.get("version") != 1
            or sites.get("repo_prefix") != "" or path not in sites.get("verified_paths", [])):
        return None
    data = snapshot["supplementary"]["python_complexity"]["files"].get(path, {})
    group, field = _FUNCTION[metric]
    matches = [row for row in data.get(group, ()) if row["name"] == name]
    if (len(matches) != 1 or count(matches[0]["line"], 1) != line
            or count(matches[0][field]) != count(point["value"])):
        return None
    refs = set()
    for source in projection.sources:
        if (source["side"] == side and source["revision"] == snapshot["primary"]["source_revision"]
                and source["path"] == path and source["line_start"] <= line <= source["line_end"]):
            lines = source["content"].split("\n")
            offset = line - source["line_start"]
            if offset < len(lines) and re.match(r"\s*(?:async\s+)?def\s+" + re.escape(name)
                                                + r"\s*\(", lines[offset]):
                refs.add(source["id"])
    addresses = projection.addresses(side, refs)
    return addresses[0] if len(addresses) == 1 else None


def _functions(projection, before, after, changes):
    if changes.get("version") != 1 or changes.get("status") not in ("complete", "provisional"):
        return []
    rows = changes["rows"]
    if type(rows) is not list or len(rows) > 512:
        return []
    by_location = {}
    for row in rows:
        metric = row["metric"]
        if (metric not in _FUNCTION or row["correspondence"] != "same_path_and_unique_reported_name"):
            continue
        old, new = row["before"], row["after"]
        if old["path"] != new["path"] or old["name"] != new["name"]:
            continue
        left = _address(projection, before, "before", old, metric)
        right = _address(projection, after, "after", new, metric)
        if not left or not right or left[0] != right[0] or not address_label(right[1]):
            continue
        require(type(row["delta"]) is int and row["delta"] == new["value"] - old["value"])
        key = (right[0], new["path"], new["line"], new["name"])
        entry = by_location.setdefault(key, {"node": right[1], "architecture_id": right[0],
                                            "path": new["path"],
                                            "line": new["line"], "name": new["name"], "metrics": {}})
        require(metric not in entry["metrics"])
        entry["metrics"][metric] = [old["value"], new["value"]]
    return list(by_location.values())[:5]


def collect(projection, raw, expected_sha256):
    require(len(raw) <= ARCHIVE_LIMIT and sha(raw) == expected_sha256, "artifact_mismatch")
    reports = _archive(raw)
    p = reports["provenance"]
    require(count(p["schema_version"]) == 1 and hex_id(p["analyzer_sha"], 40)
            and hex_id(p["trusted_workflow_sha"], 40)
            and all(re.fullmatch(r"[1-9][0-9]{0,19}", p[key]) for key in
                    ("collection_run_id", "collection_attempt", "upstream_ci_run_id")))
    pair = Comparison(projection.review, p["repository"], p["pr_number"], p["base_sha"], p["head_sha"])
    require(SameRevisionPair().is_satisfied_by(pair), "revision_mismatch")
    before, after, diff = (reports[k] for k in ("before", "after", "diff"))
    require(hex_id(diff["contract_digest"]))
    for report in (before, after, diff):
        require(count(report["schema_version"]) == 1 and report["project"] == pair.repository
                and report["contract_digest"] == diff["contract_digest"], "contract_mismatch")
    for side, report, revision in (("before", before, pair.base), ("after", after, pair.head)):
        primary = report["primary"]
        require(count(primary["schema_version"]) == 1 and primary["counting_rule_version"] == 12
                and primary["source_revision"] == revision and hex_id(primary["source_digest"])
                and primary["source_digest"] == diff[side + "_source_digest"]
                and report["status"] in ("complete", "partial", "provisional")
                and primary["provisional"] is (report["status"] == "provisional"), "source_mismatch")
    status = "complete" if before["status"] == after["status"] == "complete" else "provisional"
    require(diff["status"] == status)
    unknown = [count(x["primary"]["unknown_specifications"]) for x in (before, after)]
    require(type(diff["primary"]["unknown_specifications_delta"]) is int
            and diff["primary"]["unknown_specifications_delta"] == unknown[1] - unknown[0])
    totals = _total_changes(before, after, diff)
    functions = (_functions(projection, before, after, diff.get("function_changes", {}))
                 if "Σ CC" in totals else [])
    pins = {key: p[key] for key in ("analyzer_sha", "trusted_workflow_sha", "collection_run_id",
                                   "collection_attempt", "upstream_ci_run_id")}
    pins.update({key: diff[key] for key in ("contract_digest", "before_source_digest", "after_source_digest")})
    return observation(projection, STATIC, raw, pins,
                       {"status": status, "totals": totals, "functions": functions, "unknown": unknown})


def render(review, values):
    status, totals, functions = values["status"], values["totals"], values["functions"]
    require(status in ("complete", "provisional") and type(functions) is list and len(functions) <= 5)
    require(_PRIMARY.keys() <= totals.keys() <= (_PRIMARY | _COMPLEXITY | _DUPLICATION).keys())
    changes = []
    for field in _PRIMARY | _COMPLEXITY | _DUPLICATION:
        if field in totals:
            delta = totals[field]
            require(type(delta) is int and abs(delta) < 2**63)
            changes.append(f"{field} {delta:+d}" if delta else f"{field} 0")
    lines = ["**Проект** · " + " · ".join(changes)]
    before, after = values["unknown"]
    if count(before) + count(after):
        lines.append(f"Использование спецификаций не установлено · {before} → {after}.")
    for row in functions:
        require(address_label(row["node"]) and row["metrics"] and row["metrics"].keys() <= _FUNCTION.keys())
        link = source_link(review, row["path"], row["line"], row["name"])
        metrics = [f"{key} {count(old)} → {count(new)}" for key, (old, new) in row["metrics"].items()]
        lines.append("`" + row["node"] + "` · " + link + " · " + " · ".join(metrics))
    lines.append("S — определения спецификаций, U — оставшиеся кандидаты. "
                 "Значения функций относятся к указанным объявлениям.")
    return "Изменения в коде · SpecificationMetrics v12 · " + status, "\n\n".join(lines)
