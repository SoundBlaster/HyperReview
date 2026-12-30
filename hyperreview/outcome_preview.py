"""Private Markdown projection of a checked outcome comparison."""

from difflib import unified_diff

from .criterion_binding import render_address


CHANGE = {"regression": "Регрессия", "recovery": "Восстановление",
          "unchanged": "Статус сохранился", "inconclusive": "Недостаточно наблюдений"}


def _reading(value, unit):
    if value is None:
        return "—"
    if unit == "ms" and value % 1000 == 0:
        return f"{value // 1000} с"
    return f"{value} {unit}"


def _comparison(result, sketches):
    focus, timeline = result["focus"], result["timeline"]
    if not sketches:
        return ["**Нет двух активных сборок для сравнения.**"]
    pair = result["highlighted_transition"]
    left, right = (timeline[pair[side]] for side in ("before", "after"))
    lines = [f"**{CHANGE[pair['change']]} · `{left['build']}` → `{right['build']}`** "
             f"· `{focus['criterion']}` · №{left['sequence'] + 1} → №{right['sequence'] + 1}", ""]
    diff = list(unified_diff(sketches["before.hc"].splitlines(), sketches["after.hc"].splitlines(),
                             lineterm=""))
    if diff:
        lines.extend(["```diff", *diff[3:], "```", ""])
    else:
        lines.extend(["```text", sketches["after.hc"].rstrip(), "```", ""])
    lines.extend([f"| Наблюдение | `{left['build']}` | `{right['build']}` |", "|---|---:|---:|"])
    if "scenario_id" in left:
        lines.append(f"| Сценарий | `{left['scenario_id']}` | `{right['scenario_id']}` |")
    for field, name in (("expected", "Ожидалось"), ("decision", focus["decision_role"]),
                        ("received", focus["consumer_role"]), ("effect", focus["effect_role"])):
        lines.append(f"| {name} | {_reading(left[field], focus['unit'])} "
                     f"| {_reading(right[field], focus['unit'])} |")
    if (pair["change"] == "regression" and all(c["decision_correct"] and c["transferred"]
            for c in (left, right)) and left["received"] == right["received"]):
        lines.extend(["", "Обе сборки передали одинаковое корректное решение. "
                      f"Расхождение видно на этапе `{focus['effect_role']}`."])
    return lines


def _summary(result, sketches):
    lines = _comparison(result, sketches)
    timeline = result["timeline"]
    regressions, returns = [], []
    for pair in result["transitions"]:
        left, right = timeline[pair["before"]], timeline[pair["after"]]
        if pair["change"] == "regression":
            regressions.append(f"`{left['build']}` → `{right['build']}` (№{pair['after'] + 1})")
        if right["reactivated"]:
            returns.append(pair["after"])
    if len(regressions) > 1:
        lines.extend(["", f"Регрессии ({len(regressions)}) — " + ", ".join(regressions) + "."])

    last = result["last_enabled"]
    if last is None:
        return lines + ["", "Нет проверок с включённой функцией."]
    for index in returns:
        if index != last and timeline[index]["outcome"] == "violated":
            lines.extend(["", f"Неудачный возврат к `{timeline[index]['build']}` (№{index + 1})."])
    case = timeline[last]
    label = f"`{case['build']}` (№{last + 1})"
    if last in returns:
        prefix = "Неудачный возврат к" if case["outcome"] == "violated" else "После возврата к"
        label = f"{prefix} {label}"
    value = (_reading(case["effect"], result["focus"]["unit"]) if case["effect"] is not None
             else "нет наблюдения")
    lines.extend(["", f"Последняя проверка с включённой функцией · {label} — {value} · `{case['outcome']}`."])
    return lines


def _controls(result):
    focus = result["focus"]
    rows = [c for c in result["controls"] if c["criterion"] == focus["criterion"]
            and (c["outcome"] != "met" or not c["transferred"] or not c["decision_correct"])]
    if not rows:
        return []
    lines = ["", f"Другие попытки с расхождениями или без результата ({focus['unit']}). "
             "Они не участвуют в сравнении сборок.", "",
             "| Активация / попытка | Цель | Решение | Получено | Эффект | Статус | Причина |",
             "|---|---:|---:|---:|---:|---|---|"]
    for row in rows:
        values = " | ".join("—" if row[k] is None else str(row[k])
                            for k in ("expected", "decision", "received", "effect"))
        reason = row["gap"] or ("transfer_mismatch" if not row["transferred"] else "decision_mismatch")
        scenario = f" · `{row['scenario_id']}`" if "scenario_id" in row else ""
        lines.append(f"| {row['sequence'] + 1} / {row['index'] + 1}{scenario} | {values} "
                     f"| `{row['outcome']}` | `{reason}` |")
    return lines


def _details(result):
    pins, focus = result["provenance"], result["focus"]
    lines = ["", "<details>", "<summary>Активации, охват и основания</summary>", "",
             f"`{pins['repository']}` · `{pins['commit'][:12]}` · `{result['passport_id']}`", "",
             f"| № | Сборка | Функция | Решение ({focus['unit']}) | Получено | Эффект | Статус | Причина |",
             "|---:|---|---|---:|---:|---:|---|---|"]
    for case in result["timeline"]:
        returned = " ↩" if case["reactivated"] else ""
        scenario = f" · `{case['scenario_id']}`" if "scenario_id" in case else ""
        state = "вкл" if case["enabled"] else "выкл"
        values = " | ".join("—" if case[k] is None else str(case[k]) for k in ("decision", "received", "effect"))
        lines.append(f"| {case['sequence'] + 1} | `{case['build']}`{returned}{scenario} | {state} | {values} "
                     f"| `{case['outcome']}` | `{case['gap'] or '—'}` |")
    lines.extend(["", "↩ Повторное включение ранее наблюдавшейся сборки. "
                  "В таблице по одной выбранной попытке на активацию.", *_controls(result), "",
                  "Все попытки, включая контрольные сценарии — " +
                  ", ".join(f"`{key}` {value}" for key, value in result["totals"].items()) + ".", ""])
    for row in result["coverage"]:
        address = render_address(pins["commit"], result["node"], row["pointer"])
        counts = ", ".join(f"`{k}` {v['tests']}/{v['attempts']}" for k, v in row["by_build"].items())
        lines.append(f"- `{row['criterion']}` · {address} · тесты/попытки по сборке — {counts}")
    lines.extend(["", "Варианты сборки", ""])
    for build in result["builds"]:
        lines.append(f"- `{build['id']}` · binary `{build['artifact_sha256'][:12]}` "
                     f"· config `{build['configuration_sha256'][:12]}`")
    delta = result["inventory_delta"]
    if delta:
        lines.extend(["", f"Адреса относительно `{delta['revision'][:12]}`. "
                      f"Паспорт {'изменился' if delta['passport_changed'] else 'совпадает по хешу'}, "
                      f"узел {'изменился' if delta['node_changed'] else 'совпадает по хешу'}.", ""])
        for item in delta["criteria"]:
            path = " → ".join(f"`{a[1]}#{a[2]}`" if a else "—" for a in (item["before"], item["after"]))
            change = path if item["status"] != "same_address" else "адрес сохранён"
            lines.append(f"- `{item['criterion']}` · {change}")
    lines.extend(["", f"Условия `{focus['conditions_sha256'][:12]}` · replay `{pins['replay_sha256'][:12]}` "
                  f"· вход `{result['input_sha256'][:12]}`.", "",
                  "Локальный эксперимент · `provider_reported` · приёмка `not_evaluated`. "
                  "Классы Hypercode описывают выбранные наблюдения. Порядок узлов не задаёт исполнение.",
                  "", "</details>"])
    return lines


def render(result, sketches):
    lines = _summary(result, sketches)
    for row in result["coverage"]:
        if not any(x["attempts"] for x in row["by_build"].values()):
            lines.extend(["", f"`{row['criterion']}` — нет наблюдений."])
    return "\n".join(lines + _details(result)) + "\n"
