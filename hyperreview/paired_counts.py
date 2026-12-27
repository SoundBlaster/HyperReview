"""Operator-exported counts at two boundaries of a single controlled experiment."""

from dataclasses import asdict

from . import intake, speclink
from .criterion_binding import Criterion, Mapping, checked_address, render_address
from .feedback import _parse_json_bytes
from .measurements import OUTCOMES, address_label, count, hex_id, label, observation, require, sha, source_link

DISPLAY = "scoped_counts.v1"
_SCOPES = {"local": "Локальная метрика", "consumer": "Результат для пользователя"}
_ENVIRONMENTS = {"synthetic": "Симуляция", "lab": "Стенд", "field": "Пользовательские сессии"}
_FIXED = {"kind": "paired_counts", "trust": "provider_reported", "admission": "not_evaluated"}
_PINS = {"head_sha", "build", "run_link", "context", "settings", "cohort", "environment",
         "declaration_revision", "passport", "plan", "metric_version"}
_COUNTS = {"baseline", "variant", "denominator"}


def check_metrics(grant):
    """Only the operator assigns a metric to a boundary and approves its public label."""
    metrics = grant["metrics"]
    require(grant["display"] == DISPLAY and type(metrics) is dict and metrics
            and metrics.keys() <= _SCOPES.keys())
    mapping = Mapping.parse(grant["mapping"])
    reviewed = {c.criterion for c in mapping.criteria}
    for item in metrics.values():
        require(type(item) is dict and item.keys() == {"criterion", "metric"}
                and label(item["metric"]) and label(item["criterion"]) and item["criterion"] in reviewed)
    for key in ("criterion", "metric"):
        require(len({item[key] for item in metrics.values()}) == len(metrics), "ambiguous_mapping")
    return mapping


def _check_counts(row):
    require(label(row["metric"]) and max(count(row["baseline"]), count(row["variant"]))
            <= count(row["denominator"], 1), "invalid_counts")


def _rows(report, metrics, mapping):
    rows = report["rows"]
    require(type(rows) is list and 1 <= len(rows) <= len(metrics))
    result = {}
    for row in rows:
        require(type(row) is dict and row.keys() == _COUNTS | {
            "scope", "criterion", "node_id", "pointer", "metric"})
        scope = row["scope"]
        require(type(scope) is str and scope in metrics and scope not in result
                and metrics[scope] == {"metric": row["metric"], "criterion": row["criterion"]},
                "scope_mismatch")
        _check_counts(row)
        criterion = Criterion(report["declaration_revision"], row["node_id"], row["pointer"], row["criterion"])
        address = checked_address(mapping, report["passport"], report["plan"], criterion)
        result[scope] = dict(address=address, metric=row["metric"], baseline=row["baseline"],
                             variant=row["variant"], denominator=row["denominator"])
    return result


def collect(projection, receipt, raw, grant, api):
    require(grant["profile"] == OUTCOMES and grant["review"] == asdict(projection.review),
            "attachment_mismatch")
    mapping = check_metrics(grant)
    data = speclink.read_receipt(receipt, grant, projection.review)
    require(len(raw) <= speclink.REPORT_LIMIT and sha(raw) == data["report_sha256"], "report_mismatch")
    report = _parse_json_bytes(raw.decode("utf-8"))
    require(type(report) is dict and report.keys() == _FIXED.keys() | _PINS | {"rows", "comparable"}
            and all(report[k] == v for k, v in _FIXED.items()) and report["comparable"] is True
            and all(report[k] == data[k] for k in _PINS)
            and hex_id(data["cohort"]) and type(data["environment"]) is str
            and data["environment"] in _ENVIRONMENTS, "scope_mismatch")
    rows = _rows(report, grant["metrics"], mapping)
    source, node = speclink.bind_source(projection, data, grant, api)
    values = dict(node=node, path=source["path"], line=source["line_start"], control=data["control"],
                  environment=report["environment"], rows=rows)
    return observation(projection, OUTCOMES, raw, {"receipt_sha256": sha(receipt),
                       "grant_sha256": intake.digest(grant)}, values)


def format_counts(row):
    _check_counts(row)
    total = row["denominator"]
    return f"`{row['metric']}` · {row['baseline']}/{total} → {row['variant']}/{total}"


def render(review, values):
    rows = values["rows"]
    require(type(rows) is dict and rows and rows.keys() <= _SCOPES.keys()
            and label(values["control"]) and address_label(values["node"]))
    environment = _ENVIRONMENTS[values["environment"]]
    title = environment + " · одна сборка · " + values["control"] + " · контроль → вариант"
    link = source_link(review, values["path"], values["line"], values["node"])
    lines = [link + " · " + environment + " · direct holdout"]
    for scope, caption in _SCOPES.items():
        if scope not in rows:
            lines.append(f"**{caption}** · нет отдельного измерения в отчёте.")
            continue
        row = rows[scope]
        lines.append(f"**{caption}** · {format_counts(row)}  \n" + render_address(**row["address"]))
    lines.append("`provider_reported` · `admission=not_evaluated`")
    return title, "\n\n".join(lines)
