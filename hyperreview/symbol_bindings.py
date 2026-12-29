"""Validate a selection against independently pinned SpecLink exports."""

from dataclasses import dataclass
import re

from specification_core import PredicateSpec

from .measurements import count, hex_id, label, require, source_path


@dataclass(frozen=True, slots=True)
class Assignment:
    role: str
    element: str
    passport_role: str
    precise: str
    path: str
    line: int
    column: int
    symbol: str
    kind: str

    @classmethod
    def parse(cls, role, row):
        require(label(role) and label(row["element"]) and label(row["passportRole"])
                and source_path(row["path"]) and type(row["precise"]) is str and type(row["symbol"]) is str
                and row["kind"] == ("swift.method" if role == "binding" else "swift.func"))
        if role == "binding":
            require(row["passportRole"] == "binding")
        return cls(role, row["element"], row["passportRole"], row["precise"], row["path"],
                   count(row["line"], 1), count(row["column"], 1), row["symbol"], row["kind"])


@dataclass(frozen=True, slots=True)
class Selection:
    claims: frozenset[Assignment]
    bindings: frozenset[Assignment]


BOUND_SELECTION = PredicateSpec[Selection](
    lambda pair: pair.claims == pair.bindings
    and len({row.precise for row in pair.bindings}) == len(pair.bindings)
    and len({row.element for row in pair.bindings}) == len(pair.bindings),
    name="measurement_speclink_bound_selection",
)


_SLOTS = ("decision", "consumer", "output")
_PINS = {"passport.json", "plan.json", "mapping.json", "Catalog.json", "source-lock.json",
         "operations/bound/snapshot.json"}
_ADDRESS_FIELDS = {"element", "passportRole", "precise", "kind", "symbol", "path", "line", "column"}


def addresses(receipt):
    """Project the pinned roles when there is no separate, potentially untrusted selection."""
    roles = receipt["roles"]
    require(type(roles) is dict and set(roles) in (set(_SLOTS), set(_SLOTS) | {"binding"}))
    require(all(type(row) is dict and set(row) == _ADDRESS_FIELDS for row in roles.values()))
    return {"addresses": [dict(row, role=slot) for slot, row in roles.items()],
            "criterion": {"id": receipt["criterion"], "text": receipt["criterion_text"]},
            "binding": receipt["binding"], "module": receipt["module"],
            "graphTool": receipt["graph_tool"], "graphDigest": "sha256:" + receipt["graph_sha256"],
            "fixtureRevision": receipt["fixture_revision"], "admission": receipt["admission"]}


def _code(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", value)


def _operation(row, has_owner):
    require(type(row) is dict
            and set(row) == {"case", "operation", "delivery", "values", "verdicts", "evidence", "owner_entry"}
            and row["owner_entry"] is has_owner
            and _code(row["case"]) and hex_id(row["operation"]) and hex_id(row["evidence"]))
    values, verdicts = row["values"], row["verdicts"]
    require(type(values) is dict and type(verdicts) is dict
            and all(_code(value) or (value is None and slot not in verdicts) for slot, value in values.items())
            and all(v in ("match", "mismatch") for v in verdicts.values()))
    delivery = row["delivery"]
    if delivery == "refused":
        require(set(values) == {"decision"} and not verdicts)
    elif delivery == "unavailable":
        require(set(values) in (set(), {"decision"}, {"decision", "output"})
                and set(verdicts) == set(values) - {"output"})
    else:
        require(delivery in ("received", "changed") and set(values) in (set(_SLOTS), set(_SLOTS[:2]))
                and values.keys() == verdicts.keys()
                and (delivery == "received") == (values["decision"] == values["consumer"]))
    return row


def validate(receipt, pin, selection, repository, side):
    require(receipt["schema"] == "speclink.symbol_bindings.v1"
            and receipt["revision_source"] == "operator_manifest"
            and receipt["trust"] == "provider_reported" and receipt["admission"] == "not_evaluated"
            and receipt["repository"] == repository
            and all(receipt[key] == side[key] for key in ("revision", "profile", "variant", "graph_sha256"))
            and receipt["module"] == selection["module"] and receipt["graph_tool"] == selection["graphTool"]
            and receipt["fixture_revision"] == selection["fixtureRevision"]
            and receipt["criterion"] == selection["criterion"]["id"]
            and receipt["criterion_text"] == selection["criterion"]["text"]
            and receipt["binding"] == selection["binding"], "unbound_symbol_export")
    pins, roles = receipt["pins"], receipt["roles"]
    require(label(receipt["passport_id"]) and label(receipt["feature_id"])
            and hex_id(receipt["artifact_sha256"]) and type(pins) is dict and set(pins) == _PINS
            and all(hex_id(v) for v in pins.values()))
    require(type(selection["addresses"]) is list and len(selection["addresses"]) == len(roles))
    assignments = Selection(
        frozenset(Assignment.parse(row["role"], row) for row in selection["addresses"]),
        frozenset(Assignment.parse(slot, row) for slot, row in roles.items()))
    require(BOUND_SELECTION.is_satisfied_by(assignments), "symbol_role_mismatch")
    rows = receipt["observations"]
    require(type(rows) is list and len(rows) <= 32)
    observations = [_operation(row, "binding" in roles) for row in rows]
    require(all(len({r[key] for r in observations}) == len(observations)
                for key in ("operation", "case")), "duplicate_observation")
    return {"receipt_sha256": pin, "pins": pins, "artifact_sha256": receipt["artifact_sha256"],
            "passport_id": receipt["passport_id"], "feature_id": receipt["feature_id"],
            "trust": receipt["trust"], "admission": receipt["admission"],
            "observations": observations}


def attach(result, before, after):
    require(all(before[key] == after[key] for key in ("feature_id", "passport_id")),
            "different_passports")
    result["role_source"] = "speclink_export"
    result["bindings"] = {"before": before, "after": after}


def _actual(row, slot):
    if slot not in row["values"]:
        return "—"
    if row["values"][slot] is None:
        return "скрыто"
    mark = {"match": "✓", "mismatch": "✗", None: "?"}[row["verdicts"].get(slot)]
    return f"`{row['values'][slot]}` {mark}"


def _location(item, selected):
    if selected:
        return f"`{selected['path'].split('/')[-1]}:{item['line']}`"
    return "есть без привязки" if item else "нет в графе"


def _summary(rows):
    if not rows:
        return "Наблюдения после изменения не предоставлены."
    counts = {status: sum(r["delivery"] == status for r in rows)
              for status in ("received", "changed", "refused", "unavailable")}
    wrong = sum(r["verdicts"].get("output") == "mismatch" for r in rows)
    known = sum("output" in r["verdicts"] for r in rows)
    output = f"Расхождения результата — {wrong} из {known}." if known else "Результат не оценён."
    return (f"**После · всего операций — {len(rows)}.** Совпадений аргумента с решением — {counts['received']}, "
            f"расхождений — {counts['changed']}. Отказов — {counts['refused']}, "
            f"без данных о передаче — {counts['unavailable']}. {output}")


def render(result):
    lines = ["", _summary(result["bindings"]["after"]["observations"]), "",
             "<details>", "<summary>Привязки, передача решения и результаты обеих сборок</summary>", "",
             "### Привязки реализации", "",
             "| Элемент | Роль в паспорте | Назначение | Символ | До | После |",
             "|---|---|---|---|---|---|"]
    order = ("decision", "binding", "consumer", "output")
    for symbol in sorted(result["symbols"], key=lambda s: order.index(
            (s["selection_after"] or s["selection_before"])["role"])):
        old, new = symbol["selection_before"], symbol["selection_after"]
        fields = [" → ".join(dict.fromkeys(f"`{s[key]}`" for s in (old, new) if s))
                  for key in ("element", "passportRole", "role")]
        names = [r["name"] for r in (symbol["before"], symbol["after"]) if r]
        name = " → ".join(dict.fromkeys(f"`{n}`" if re.fullmatch(r"[A-Za-z0-9_.():]{1,100}", n)
                                        else "см. JSON" for n in names))
        lines.append(f"| {' | '.join(fields)} | {name} | {_location(symbol['before'], old)} "
                     f"| {_location(symbol['after'], new)} |")
    lines += ["", "### Получение решения и результат", "",
              "✓ и ✗ показывают сверку с ожиданием по отчёту поставщика. "
              "Знак ? означает, что сравнения нет. Прочерк означает отсутствие наблюдения. "
              "Если значение скрыто, событие зарегистрировано."]
    for side, title in (("after", "После"), ("before", "До")):
        rows = result["bindings"][side]["observations"]
        lines += ["", f"**{title}**", ""]
        if not rows:
            lines.append("Наблюдения не предоставлены.")
            continue
        entries = sum(row["owner_entry"] for row in rows)
        lines += [f"Вход в метод подготовки зарегистрирован в {entries} из {len(rows)} операций."
                  if entries else "Отдельных наблюдений входа в метод подготовки нет.", ""]
        lines += ["| Сценарий | Решение | Вход получателя | Передача | Результат |",
                  "|---|---|---|---|---|"]
        delivery = {"received": "совпало", "changed": "изменено", "refused": "отказ",
                    "unavailable": "нет полной цепочки"}
        for row in rows:
            lines.append(f"| `{row['case']}` | {_actual(row, 'decision')} | {_actual(row, 'consumer')} "
                         f"| {delivery[row['delivery']]} | {_actual(row, 'output')} |")
    lines += ["", "Проверены привязки к отдельным экспортам SpecLink. Наблюдения относятся к "
              "конкретным операциям (`provider_reported`). Приёмка не проводилась.", "", "</details>"]
    return "\n".join(lines) + "\n"
