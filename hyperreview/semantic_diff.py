"""One Player.resume recording, two manually aligned presentation selectors."""

from collections import Counter
from dataclasses import dataclass

from specification_core import PredicateSpec

from . import outcome_scenarios, player_journal
from .intake import digest
from .measurements import require


NODE = "SPECLINK-SPEC-0052"
POSITION = "player.resume.preserves-position"
POINTER = "/acceptance/0"
TOLERANCE_MS = 500
SPEC_REVISION = "3279a9a0637d50f0dbb1f3e3d24fe4b4ce3cfba8"
PROPOSAL_REVISION = "6c2383fdba7277ef3c7869a21d39a7b104a2d6a8"
POLICY = "882871db9c2174f01f85290fc718e5a1ceaf1b306fc1b5f9f628a11852e481e7"
SOURCES = {
    ".specgraph-workspace/specs/nodes/SPECLINK-SPEC-0052.yaml": "2368547b39286ebc76192e7eb1b3f82c74358ac145f50e72316cf6b8918033bb",
    "Experiments/PlayerResume/passport.json": "429a0c4c6541c45b2068104976ea39acd244035bedd4d909660bf7e0573ea289",
    "Experiments/PlayerResume/pilot.py": "57ba174a81da89b0ea9c0c48314c3cb9963fe313b0a87e69ef2bd671435308f4",
}
SCENARIO_MAP = "sha256:72ff3beb5ab88a0ccf4bdad12df429aef81cb5822987c7b2c68afbf1f5cd9d86"
# Each reviewed generator revision pins a complete set of inputs.
CATALOG_INPUTS = (
    {
        "Examples/PlayerResume/scenarios.json": SCENARIO_MAP,
        "Experiments/OutcomeGeneration/bindings.json": "sha256:7d26fd63e793750606157ce0f42813bc558d3d9ef0c796461d91e85eeac99375",
        "Experiments/OutcomeGeneration/contracts.json": "sha256:1b09cb0955f3e6cc65cb89a30d9923ef607b63d7a934e22a9122e11b02688f93",
    },
    {
        "Examples/PlayerResume/scenarios.json": SCENARIO_MAP,
        "Experiments/OutcomeGeneration/bindings.json": "sha256:78fd804c581c7283b3196dd7f2ba1c87216de8c0a719358ec4bc44695cabb905",
        "Experiments/OutcomeGeneration/contracts.json": "sha256:d2a6e8420b9a0be0f766062d3d36048a7cd1084b868487f626d66f6778c8df98",
    },
)
# Compact sorted JSON over id -> [address, criteria, sorted cases, digest([title, steps])].
DECLARATIONS = "9f11c17fda4407fb25403ac6fa92e658874d022eb238eed18d022f06f2de2541"


def validate_catalog(catalog, inputs):
    profile = dict(nodeID=NODE, passportID="fp.speclink.player.resume", criterion=POSITION,
                   criterionPointer=POINTER, namespace="ResumePosition", host="Player", member="resume",
                   probe="present", binding="resume-position", profile="resume", status="outlined", gate="none")
    require(all(catalog[k] == v for k, v in profile.items()) and inputs in CATALOG_INPUTS
            and {catalog[k + "Path"]: catalog[k + "Digest"] for k in ("node", "passport", "plan")}
            == {key: "sha256:" + value for key, value in SOURCES.items()}, "foreign_resume_binding")


def _align(data, projection):
    focus = data["focus"]
    require(data["provenance"]["repository"] == "0al-spec/SpecLink" and data["feature"] == "feature.player.resume"
            and data["provenance"]["policy_sha256"] == POLICY
            and focus == dict(criterion=POSITION, unit="ms", conditions_sha256=focus["conditions_sha256"],
                              feature_role="PlayerResume", decision_role="PositionSelection",
                              consumer_role="PlaybackDelivery", effect_role="FirstPresentedFrame")
            and data["criteria"] == [
                dict(id=POSITION, pointer=POINTER),
                dict(id="player.resume.handles-expired-token", pointer="/acceptance/3")],
            "unaligned_player_resume")
    rows = projection.report["scenarios"]
    require(digest({r["id"]: [r["acceptance"], r["criteria"], sorted(r["cases"]),
                              projection.declaration_hashes[r["id"]]] for r in rows}) == DECLARATIONS,
            "unresolved_player_scenarios")


@dataclass(frozen=True, slots=True)
class Reading:
    target: int
    position: int
    same_media: bool


MATCH = PredicateSpec[Reading](
    lambda frame: frame.same_media and abs(frame.position - frame.target) <= TOLERANCE_MS,
    name="measurement_resume_frame_matches",
)


def compare(target, frames, *, complete=False):
    """The pilot supplies positive observations but no completeness assertion."""
    first, witness = "unknown", None
    for frame in frames:
        matched = MATCH.is_satisfied_by(Reading(target, frame["ms"], frame["same_media"]))
        if frame["slot"] == "first":
            first = "met" if matched else "violated"
        if matched and witness is None:
            witness = frame["slot"]
    any_frame = "met" if witness else ("violated" if complete else "unknown")
    return first, any_frame, witness


def _interpret(attempt, evidence):
    first = attempt["outcome"]
    if first == "unavailable":
        return dict(first=first, any_frame=first, reason="disabled")
    if evidence is None:
        # The original provider verdict survives projection. First implies Any.
        if first == "met":
            require(abs(attempt["effect"] - attempt["expected"]) <= TOLERANCE_MS, "impossible_first_match")
        any_frame = "met" if first == "met" else "unknown"
        return dict(first=first, any_frame=any_frame, reason="history_only")
    actual, any_frame, witness = compare(attempt["expected"], evidence["frames"])
    require(first == actual, "contradictory_first_frame")
    if first == "unknown":
        reason = "missing_first"
    elif first == "met":
        reason = "matching_first"
    elif witness:
        reason = "late_match"
    else:
        reason = "incomplete_window"
    return dict(first=first, any_frame=any_frame, witness=witness, reason=reason)


def review(history, projection, root=None):
    data = history.data
    _align(data, projection)
    evidence = iter(player_journal.read(root, history, SOURCES)) if root is not None else None
    rows = []
    for event in data["activations"]:
        bound, silent = event["obligations"]
        require(not silent["attempts"], "foreign_resume_evidence")
        for attempt in bound["attempts"]:
            facts = next(evidence, None) if evidence is not None else None
            require(facts is not None or evidence is None, "missing_resume_evidence")
            row = dict(sequence=event["sequence"], build=event["build"], scenario_id=attempt["scenario_id"],
                       attempt=attempt["id"], journal_sha256=attempt["journal_sha256"],
                       recorded=attempt["outcome"], target_ms=attempt["expected"], received_ms=attempt["received"],
                       decision_ms=attempt["decision"], first_ms=attempt["effect"],
                       decision_correct=attempt["decision_correct"], transferred=attempt["transferred"],
                       **_interpret(attempt, facts))
            if facts is not None:
                row.update(facts)
            rows.append(row)
    require(evidence is None or next(evidence, None) is None)
    outcome_scenarios.attach(dict(timeline=rows), projection.report)
    counterexamples = [r["scenario_id"] for r in rows if r["first"] == "violated" and r["any_frame"] == "met"]
    counts = Counter((r["first"], r["any_frame"]) for r in rows)
    return dict(schema="hyperreview.semantic_diff.v1", scope="local", trust="provider_reported",
                admission="not_evaluated", bdd_verdict="not_evaluated", intent="unconfirmed",
                implementation_change="not_evaluated", whole_specification="not_evaluated",
                history_sha256=history.digest, catalog_sha256=projection.report["catalog_sha256"],
                scenarios_sha256=projection.report["scenarios_sha256"],
                provenance={key: value for key, value in data["provenance"].items() if key != "run"},
                builds=data["builds"],
                declaration=dict(revision=SPEC_REVISION, node=NODE, criterion=POSITION,
                                 passport_id=data["passport_id"], pointer=POINTER, catalog_inputs=projection.catalog_inputs),
                hypothetical=dict(revision=PROPOSAL_REVISION, proposal="0016", selector="Any"),
                current_selector="First", inclusive_ms=TOLERANCE_MS, window="resume_entry_through_return",
                target="known_same_session_same_video_including_zero_else_api",
                implication="first_match_is_a_witness_for_any",
                alignment="manual", observed_relation="weaker" if counterexamples else "no_counterexample_found",
                coverage="unconfirmed", observations="history" if root is None else "journals",
                attempt_count=len(rows), attempts=rows, counterexamples=counterexamples,
                unobserved_criteria=projection.report["unobserved_criteria"],
                counts=[dict(first=k[0], any_frame=k[1], attempts=n) for k, n in sorted(counts.items())],
                stronger_checks=[dict(id=r["id"], acceptance=r["acceptance"])
                                 for r in projection.report["scenarios"] if r["acceptance"] == "/acceptance/1"],
                question="Допустимо ли начать с неверного кадра и исправить позицию до возврата из resume()?")


def render(report):
    rows = report["attempts"]
    origin = "https://github.com/0al-spec/SpecLink/blob"
    first_rule = f"{origin}/{SPEC_REVISION}/.specgraph-workspace/specs/nodes/{NODE}.yaml#L22-L26"
    any_rule = f"{origin}/{PROPOSAL_REVISION}/.specgraph-workspace/docs/proposals/0016-semantic-diff.md"
    lines = ["# Player.resume() · первый кадр или любой подходящий?", ""]
    if report["counterexamples"]:
        lines.append("**Предложенная формулировка допускает неверный старт.**")
        for row in rows:
            if row["scenario_id"] in report["counterexamples"]:
                first, later = row["frames"]
                video = "" if first["same_media"] else " другого видео"
                source = "API" if row["target_source"] == "api" else "плеера"
                lines.append(f"\n**Сборка {row['build']}, активация №{row['sequence'] + 1}** · `{row['scenario_id']}`. "
                             f"Цель из данных {source} — {row['target_ms'] / 1000:g} с, "
                             f"play получил {row['received_ms'] / 1000:g} с. Первый кадр{video} показал "
                             f"{first['ms'] / 1000:g} с. Позже плеер показал нужное видео на "
                             f"{later['ms'] / 1000:g} с. Замена First на Any засчитала бы "
                             "эту попытку при том же неверном старте.")
                links = ", ".join(f"`{link['id']}` ({link['acceptance']})" for link in row["bdd"])
                lines.append(f"Связанные проверки — {links}." if links else "Для попытки нет прямой привязки к BDD.")
    else:
        lines.append("Среди доступных наблюдений контрпример не найден. Эквивалентность остаётся открытой.")
    lost = sum(r["first"] == "unknown" and r["any_frame"] == "met" for r in rows)
    lines.extend(["", f"Подтверждённых контрпримеров — {len(report['counterexamples'])} из {len(rows)} попыток."])
    if lost:
        lines.append(f"Попыток без наблюдения первого кадра, но с подходящим кадром позже — {lost}. "
                     "Для них результат First неизвестен.")
    lines.extend(["", "**Вопрос владельцу.** " + report["question"], "",
                  f"**{NODE}#{POINTER}** · `{POSITION}`. [First]({first_rule}) проверяет первый кадр после resume. "
                  f"[Гипотеза Any из предложения 0016]({any_rule}) допускает любой подходящий кадр этой операции до возврата.",
                  "", "Совпадение на первом кадре всегда удовлетворяет Any. "
                  "Для обоих правил берём известную позицию этого видео в текущем сеансе, включая ноль, "
                  f"иначе позицию API. Допуск ±{report['inclusive_ms']} мс включительно. Другой ролик не подходит.",
                  "", "Более строгие проверки первого кадра сохраняются в /acceptance/1 — " +
                  ", ".join(f"`{item['id']}`" for item in report["stronger_checks"]) + ".",
                  "", f"## Наблюдения · {len(rows)} попыток", "",
                  "| Попытка | Цель, мс | Решение, мс | play, мс | Первый, мс | Позже, мс | First | Any |",
                  "|---|---:|---:|---:|---:|---:|---|---|"])
    for row in rows:
        frames = {f["slot"]: str(f["ms"]) + ("" if f["same_media"] else " (другое видео)")
                  for f in row.get("frames", [])}
        source = {"api": "API", "player": "плеер"}.get(row.get("target_source"), "")
        first = frames.get("first", row["first_ms"] if row["first_ms"] is not None else "—")
        decision = row["decision_ms"] if row["decision_ms"] is not None else "—"
        received = row["received_ms"] if row["received_ms"] is not None else "—"
        lines.append(f"| `{row['scenario_id']}` | {row['target_ms']} {source} | {decision} | {received} | {first} | "
                     f"{frames.get('later', '—')} | {row['first']} | {row['any_frame']} |")
    if report["observations"] == "history":
        lines.extend(["", "В экспорте есть оценка первого кадра. Для поиска поздней коррекции нужен журнал."])
    else:
        lines.extend(["", "Таблица показывает наблюдения из журналов этой записи в порядке показа кадров."])
    lines.extend(["", "Без наблюдения первого кадра First остаётся unknown даже при совпадении позже. "
                  "При отсутствии совпадения для Any не хватает подтверждения полноты окна. "
                  "Отключение функции отмечено как unavailable.",
                  "", "Обе оценки относятся к одной записи. Намерение автора требует подтверждения. "
                  "Изменения реализации и всей спецификации здесь не оценивались.",
                  "", "`provider_reported` · `bdd_verdict=not_evaluated` · `admission=not_evaluated`", ""])
    return "\n".join(lines)
