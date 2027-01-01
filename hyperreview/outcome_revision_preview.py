"""Russian Markdown for a private, position-by-position revision comparison."""

from .criterion_binding import render_address
from .outcome_preview import _reading


CHANGES = {
    "regression": "Новая регрессия", "recovery": "Восстановление",
    "persistent_violation": "Нарушение сохранилось", "both_met": "Выполнено в обеих",
    "inconclusive": "Недостаточно наблюдений", "availability_changed": "Доступность изменилась",
    "unavailable": "Недоступно в обеих",
}


def _observation(row, unit=None):
    flags = []
    if unit and row["effect"] is not None:
        flags.append(_reading(row["effect"], unit))
    if row["decision_correct"] is False:
        flags.append("ошибка решения")
    if row["transferred"] is False:
        flags.append("расхождение передачи")
    return " · ".join([f"`{row['outcome']}`", *flags])


def _summary(result):
    base, head = result["base"], result["head"]
    focus = base["focus"]
    title = f"`{focus['criterion']}`"
    if focus["criterion"] != head["focus"]["criterion"]:
        title += f" → `{head['focus']['criterion']}`"
    lines = [f"### {title}", "",
             f"`{base['provenance']['repository']}` · base `{base['provenance']['commit'][:12]}` "
             f"→ head `{head['provenance']['commit'][:12]}`", "",
             "Выбранная попытка каждой активации · `local` · `provider_reported` · приёмка `not_evaluated`.", ""]
    if result["status"] == "not_comparable":
        lines.append("**Сравнение невозможно** · `not_comparable`. Причины — " +
                     ", ".join(f"`{key}`" for key in result["reasons"]) + ".")
        if "scenario_id_missing" in result["reasons"]:
            missing = [name for name in ("base", "head") if "scenario_id" not in result[name]["timeline"][0]]
            lines.append(f"В истории v1 ({', '.join(missing)}) отсутствует `scenario_id`.")
        if "scenario_id" in result["reasons"]:
            for left, right in zip(base["timeline"], head["timeline"]):
                if left["scenario_id"] != right["scenario_id"]:
                    lines.append(f"- №{left['sequence'] + 1} · base `{left['scenario_id']}` "
                                 f"→ head `{right['scenario_id']}`")
    else:
        unit = focus["unit"]
        expected = _reading(base["timeline"][0]["expected"], unit)
        column = "Код случая" if "bdd_verdict" in result else "Сценарий"
        lines.extend([f"`{focus['effect_role']}` · ожидается {expected}", "",
                      f"| № | Сборка | Base | Head | Изменение | {column} |", "|---:|---|---|---|---|---|"])
        for pair in result["pairs"]:
            i = pair["sequence"]
            left, right = base["timeline"][i], head["timeline"][i]
            lines.append(f"| {i + 1} | `{pair['build']}` | {_observation(left, unit)} | {_observation(right, unit)} "
                         f"| {CHANGES[pair['change']]} | `{pair['scenario_id']}` |")
    for name in ("base", "head"):
        empty = [r["criterion"] for r in result[name]["coverage"]
                 if not any(v["attempts"] for v in r["by_build"].values())]
        if empty:
            lines.extend(["", f"{name} · нет наблюдений — " + ", ".join(f"`{key}`" for key in empty)])
    return lines


def _details(name, side):
    pins, focus = side["provenance"], side["focus"]
    expected = _reading(side["timeline"][0]["expected"], focus["unit"])
    yield f"#### {name} · `{focus['criterion']}` · ожидалось {expected}"
    yield ""
    yield f"| № | Сборка | Функция | {focus['decision_role']} | {focus['consumer_role']} | " \
          f"{focus['effect_role']} | Результат | Пробел | {'Код случая' if 'bdd' in side else 'Сценарий'} |"
    yield "|---:|---|---|---:|---:|---:|---|---|---|"
    for case in side["timeline"]:
        state = "вкл" if case["enabled"] else "выкл"
        values = " | ".join(_reading(case[k], focus["unit"]) for k in ("decision", "received", "effect"))
        yield (f"| {case['sequence'] + 1} | `{case['build']}` | {state} | {values} "
               f"| {_observation(case)} | `{case['gap'] or '—'}` | `{case.get('scenario_id', '—')}` |")
    yield ""
    for row in side["coverage"]:
        address = render_address(pins["commit"], side["node"], row["pointer"])
        counts = ", ".join(f"`{k}` {v['tests']}/{v['attempts']}" for k, v in row["by_build"].items())
        yield f"- `{row['criterion']}` · {address} · тесты/попытки по сборке — {counts}"
    yield ""
    yield f"SHA-256 входа `{side['input_sha256']}` · replay `{pins['replay_sha256']}`."
    yield ""


def _bindings(result):
    if "bdd_verdict" not in result:
        return
    yield ""
    yield "Сценарии BDD выбранных попыток · `bdd_verdict=not_evaluated`."
    yield ""
    if "bdd_missing" in result["reasons"]:
        yield "У выбранной попытки хотя бы с одной стороны нет привязки к сценарию (∅)."
    if "bdd_mismatch" in result["reasons"]:
        yield "Для выбранных попыток различаются ID сценариев или пункты приёмки."
    if result["pairs"]:
        yield "| № | Код случая | ID сценария SpecGraph | Пункт |"
        yield "|---:|---|---|---|"
        for pair in result["pairs"]:
            for binding in pair["bdd"]:
                yield (f"| {pair['sequence'] + 1} | `{pair['scenario_id']}` | `{binding['id']}` "
                       f"| `{binding['acceptance']}` |")
    else:
        yield ""
        yield "| № | Ревизия | Код случая | ID сценария SpecGraph | Пункт |"
        yield "|---:|---|---|---|---|"
        for name in ("base", "head"):
            for case in result[name]["timeline"]:
                prefix = f"| {case['sequence'] + 1} | {name} | `{case['scenario_id']}`"
                if not case["bdd"]:
                    yield f"{prefix} | ∅ | — |"
                for binding in case["bdd"]:
                    yield f"{prefix} | `{binding['id']}` | `{binding['acceptance']}` |"
    for name in ("base", "head"):
        projection = result[name]["bdd"]
        empty = [r["id"] for r in projection["scenarios"] if not r["attempts"]]
        yield ""
        yield (f"{name} · попыток {projection['attempt_count']}, без привязки {len(projection['unmapped'])}, "
               f"сценариев без прямой привязки к попыткам {len(empty)}.")
        if empty:
            yield "Без прямой привязки к попыткам — " + ", ".join(f"`{name}`" for name in empty) + "."


def render(result):
    return "\n".join([*_summary(result), *_bindings(result), "", "<details>", "<summary>Наблюдения и охват</summary>", "",
                      *_details("base", result["base"]), *_details("head", result["head"]),
                      "</details>", ""])
