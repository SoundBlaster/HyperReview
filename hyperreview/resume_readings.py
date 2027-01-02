"""M11. Read the same bounded presentations under five manually aligned clauses."""

from dataclasses import dataclass

from specification_core import PredicateSpec

from . import resume_witness
from .measurements import hex_id, require


TOLERANCE_MS = 500
M11_REVISION = "2f0414695dfa76add9e14027ddd7fc0ea6c82c58"
ROADMAP = ".specgraph-workspace/docs/proposals/0017-swiftproof-roadmap.md"
PROPOSAL = ".specgraph-workspace/docs/proposals/0016-semantic-diff.md"


@dataclass(frozen=True, slots=True)
class Reading:
    target: int
    position: int
    same_media: bool
    tolerance_ms: int


MATCH = PredicateSpec[Reading](
    lambda frame: frame.same_media and abs(frame.position - frame.target) <= frame.tolerance_ms,
    name="measurement_resume_frame_matches",
)


def compare(target, frames, *, complete=False, tolerance_ms=TOLERANCE_MS):
    """The pilot supplies positive observations but no completeness assertion."""
    require(type(complete) is bool)
    first, witness = "unknown", None
    for frame in frames:
        matched = MATCH.is_satisfied_by(Reading(target, frame["ms"], frame["same_media"], tolerance_ms))
        if frame["slot"] == "first":
            first = "met" if matched else "violated"
        if matched and witness is None:
            witness = frame["slot"]
    any_frame = "met" if witness else ("violated" if complete else "unknown")
    return first, any_frame, witness


# The aliases refer to the same pinned address. No row changes the requested video or operation.
@dataclass(frozen=True, slots=True)
class Rule:
    selector: str = "first"
    inclusive_ms: int = TOLERANCE_MS
    priority: str = "player"


RULES = {
    "adopted": Rule(),
    "selector": Rule(selector="any"),
    "tolerance": Rule(inclusive_ms=0),
    "position": Rule(priority="api"),
    "combined": Rule(selector="any", inclusive_ms=0),
}


def _evaluate(row, rule):
    if row["recorded"] == "unavailable":
        return "unavailable"
    target = row.get("api_ms") if rule.priority == "api" else row["target_ms"]
    if target is None:
        return "unknown"
    if "frames" not in row:
        # The history projects no clip identity. Only reuse the exact provider finding
        # and implications it entails. A time alone does not identify a matching video.
        if rule == RULES["adopted"]:
            return row["first"]
        # An exact match of this first frame would satisfy the inclusive rule.
        # Its recorded failure excludes that match regardless of the cause.
        if (row["first"] == "violated" and rule.selector == "first" and target == row["target_ms"]
                and rule.inclusive_ms <= TOLERANCE_MS):
            return "violated"
        if row["first"] == "met":
            matched = MATCH.is_satisfied_by(Reading(target, row["first_ms"], True, rule.inclusive_ms))
            if matched or rule.selector == "first":
                return "met" if matched else "violated"
        return "unknown"
    first, later, _ = compare(target, row["frames"], tolerance_ms=rule.inclusive_ms,
                              complete=row.get("complete", False))
    return first if rule.selector == "first" else later


def _evaluate_row(row):
    values = {key: _evaluate(row, rule) for key, rule in RULES.items()}
    if row["recorded"] is not None:
        require(values["adopted"] == row["recorded"] and values["selector"] == row["any_frame"],
                "inconsistent_resume_projection")
    return values


def _missing(row):
    if row["readings"]["adopted"] == "unavailable":
        return []
    gaps = []
    if row["readings"]["adopted"] == "unknown":
        gaps.append("first_presentation")
    if "frames" not in row:
        gaps.extend(("media_and_order", "independent_api_input"))
    if row["readings"]["selector"] == "unknown" or row["readings"]["combined"] == "unknown":
        gaps.append("matching_presentation_or_complete_window")
    return gaps


def _controls():
    # Closed examples have a declared last slot, unlike the journal's partially observed window.
    for name, prior, complete, positions in (
            ("restart", None, True, (0, 42000)), ("inclusive_limit", None, True, (41500,)),
            ("limit_open", None, False, (41500,)),
            ("known_zero", 0, True, (0,)), ("saved_start", 0, True, (42000,)),
            ("first_unobserved", None, False, (None, 42000)), ("open_window", None, False, (0,))):
        frames = [dict(slot=slot, same_media=True, ms=ms)
                  for slot, ms in zip(("first", "later"), positions) if ms is not None]
        target = 42000 if prior is None else prior
        values = _evaluate_row(dict(recorded=None, target_ms=target, api_ms=42000, frames=frames, complete=complete))
        yield dict(scenario_id=name, kind="synthetic", complete=complete, api_ms=42000,
                   known_ms=prior, positions_ms=positions, readings=values)


def _search(attempts, key):
    """Only fully decided, opposed answers distinguish two rules."""
    accepts, rejects, unresolved = [], [], []
    for row in attempts:
        actual, proposal = row["readings"]["adopted"], row["readings"][key]
        if (actual, proposal) == ("violated", "met"):
            accepts.append(row["scenario_id"])
        elif (actual, proposal) == ("met", "violated"):
            rejects.append(row["scenario_id"])
        elif "unknown" in (actual, proposal):
            unresolved.append(row["scenario_id"])
    return dict(accepted_only_by_edit=accepts, accepted_only_by_original=rejects, unresolved=unresolved,
                result="difference" if accepts or rejects else "no_distinguishing_observation")


def _position_scope(rows, requested):
    """This only selects a search for a missing position witness. Never hide full results."""
    if requested is None:
        return rows
    require(requested and all(hex_id(key) for key in requested) and len(set(requested)) == len(requested),
            "invalid_position_selection")
    selected = set(requested)
    found = [row for row in rows if row["attempt"] in selected]
    require(len(found) == len(selected)
            and all(r["recorded"] != "unavailable" and "api_ms" in r for r in found), "unscoped_position_selection")
    return found


def _position_search(rows):
    result = _search(rows, "position")
    result["attempt_count"] = len(rows)
    result["attempts"] = [dict(attempt=r["attempt"], scenario_id=r["scenario_id"]) for r in rows]
    inputs = {key: [] for key in ("missing", "api_only", "agree", "differ")}
    for row in rows:
        if row["recorded"] == "unavailable":
            continue
        if "api_ms" not in row:
            category = "missing"
        elif row["known_ms"] is None:
            category = "api_only"
        else:
            category = "agree" if row["known_ms"] == row["api_ms"] else "differ"
        inputs[category].append(row["scenario_id"])
    result["inputs"] = inputs
    return result


def assess(report, projection, witness, position_attempts=None):
    rows = report["attempts"]
    for row in rows:
        row["readings"] = _evaluate_row(row)
        row["missing"] = _missing(row)
        row["unchanged_first_requirement"] = row["first"]
    retained = _position_search(rows)
    selected = _position_scope(rows, position_attempts)
    search = _position_search(selected) if position_attempts is not None else retained
    attempts = list(rows)
    if witness is not None:
        witness = dict(witness, scenario_id="reviewed-swift-priority", scope="separate_swift_run", bdd=[])
        witness["readings"] = _evaluate_row(witness)
        witness["missing"] = _missing(witness)
        attempts.append(witness)
    controls = list(_controls())
    relations = {}
    for name, rule in RULES.items():
        if name == "adopted":
            continue
        relation = _search(attempts, name)
        relation["deltas"] = {field: [getattr(RULES["adopted"], field), getattr(rule, field)]
                              for field in ("selector", "inclusive_ms", "priority")
                              if getattr(rule, field) != getattr(RULES["adopted"], field)}
        relation["controls"] = _search(controls, name)
        relation["code"] = "model_interpretation" if name == "tolerance" else "proposal"
        relations[name] = relation
    if witness is not None:
        status = "observed"
    elif search["result"] == "no_distinguishing_observation":
        status = "unexecuted"
    else:
        status = "already_distinguished"
    # Count First once per attempt, including a separately observed provider row.
    # A match on a later presentation changes none of these quantities.
    original = [r["readings"]["adopted"] for r in attempts]
    off = original.count("unavailable")
    unknown = original.count("unknown")
    return dict(schema="hyperreview.resume_readings.v1", alignment="pinned_manual_mapping", meaning="pending_owner",
                attempt_count=len(attempts), retained_attempts=len(rows), replay_added=0,
                enabled_attempts=len(attempts) - off, unavailable_attempts=off,
                observed_first_frames=len(attempts) - off - unknown, unknown_first_frames=unknown,
                relations=relations, controls=controls, targeted=witness, retained_position_search=retained,
                position_scope=dict(mode="explicit" if position_attempts is not None else "entire_recording",
                                    retained=search, with_targeted=_position_search(selected + [witness]) if witness else None,
                                    claim="local_priority_probe_only"),
                priority_example=dict(state=status, sha256=resume_witness.EXAMPLE_SHA256,
                                      expectations_ms=resume_witness.EXPECTED),
                missing=_gaps(report), sources=_sources(report, projection),
                bounded_search="all_authorized_attempts_plus_one_optional_independent_observation",
                controls_counted_as_executions=0, build_comparison="separate_outcome_diff_required")


def _gaps(report):
    gaps = ["window_coverage_unconfirmed"]
    if report["observations"] == "history":
        gaps.extend(("missing_later_frames", "missing_target_inputs"))
    if any(row["first"] == "unknown" for row in report["attempts"]):
        gaps.append("first_presentation_unobserved")
    return gaps


def _sources(report, projection):
    declaration = report["declaration"]
    provenance = report["provenance"]
    profile = dict(node=declaration["node"], revision=declaration["revision"],
                   node_sha256=provenance["node_sha256"], passport_sha256=provenance["passport_sha256"],
                   criterion=declaration["criterion"], passport_id=declaration["passport_id"],
                   pointer=declaration["pointer"], mapping=declaration["catalog_inputs"], scenarios=[],
                   baseline="adopted", candidates=list(RULES)[1:], mapping_status="unique",
                   unchanged="video_session_operation_and_window",
                   affected=dict(selector=["presentation"], tolerance=["tolerance"],
                                 position=["target_source"], combined=["presentation", "tolerance"]))
    for row in sorted(projection.report["scenarios"], key=lambda r: r["id"]):
        name = row["id"]
        profile["scenarios"].append(dict(id=name, acceptance=row["acceptance"], criteria=row["criteria"],
                                         changed_clause=row["acceptance"] == declaration["pointer"],
                                         declaration_sha256=projection.declaration_hashes[name],
                                         steps_sha256=list(projection.ordered_steps[name])))
    # These are reviewed public excerpts. Provider titles, steps and notes never enter the preview.
    return dict(binding=profile, existing="owner_adopted", alternative="proposed_not_confirmed",
                excerpts=[
                    dict(id="adopted", revision=declaration["revision"], sha256=profile["node_sha256"],
                         path=f".specgraph-workspace/specs/nodes/{declaration['node']}.yaml", lines="22-26",
                         words="For player.resume.preserves-position, the first frame shown after resume of the same video must be within 0.5 seconds inclusive of the expected media time. Fix the expectation independently before resume. Use a known player position, including zero, for this video in the current app session. If this video has no known player position in this session, use the saved API position."),
                    dict(id="selector", revision=report["hypothetical"]["revision"],
                         sha256="c21c2d323b3afe001c574435133118f97d4b9ff1f0d94074735f3ab81291a769",
                         path=PROPOSAL, lines="47-48", words="At least one frame presented by this operation must satisfy that same match. This is the proposed alternative for the comparison."),
                    dict(id="combined", revision=M11_REVISION, path=ROADMAP, lines="75",
                         sha256="c1bf304015b992cbff72c8853ad51e927dbeceb49d40b987ec4d6f74f140de0b",
                         words="Accept any exact match"),
                    dict(id="position", revision=M11_REVISION, path=ROADMAP, lines="76",
                         sha256="c1bf304015b992cbff72c8853ad51e927dbeceb49d40b987ec4d6f74f140de0b",
                         words="Prefer saved time over known player time")],
                adoption=dict(revision=declaration["revision"], sha256="b589a234e7bb58a76c5cdb29d06d75a18c1ac90b67eab41f387b4a127ba0b08a",
                              path=".specgraph-workspace/docs/reviews/player-resume-adoption.md"),
                review_requirement=dict(revision="4ffe6841ffa9d938ad9f2e2f0db928aad9808e14",
                                        sha256="44c1760a8f9b667cf587c2cbe4eeb87a23726b0d6622ded99af3ac95b3823c8c",
                                        path=".specgraph-workspace/specs/nodes/SPECLINK-SPEC-0057.yaml",
                                        node="SPECLINK-SPEC-0057", scope="review_only", gate="none"),
                draft=dict(revision=M11_REVISION, id="SPECLINK-SPEC-0057", state="pre_canonical",
                           sha256="7bf27bcaf662fac91e39ac826135dba2a2cb172317a7737795c33fe951f2a588",
                           path=".specgraph-workspace/docs/drafts/0017/SPECLINK-SPEC-0057.yaml"))


def render(report):
    detail = report["review"]
    sources = detail["sources"]
    lines = ["", "## Какие условия меняются", "",
             "Владелец подтвердил 0052. Альтернативы остаются гипотезами. "
             "Критерий и адрес /acceptance/0 общие. Для всех вариантов сохраняются видео, сеанс, "
             "операция и границы наблюдения. Проверка регрессии из /acceptance/1 сохраняет первый кадр.",
             ""]
    for source in sources["excerpts"]:
        link = f"https://github.com/0al-spec/SpecLink/blob/{source['revision']}/{source['path']}"
        lines.append(f"- [{source['id']}]({link}#L{source['lines'].replace('-', '-L')}) · “{source['words']}”")
    obligation = sources["review_requirement"]
    rule = f"https://github.com/0al-spec/SpecLink/blob/{obligation['revision']}/{obligation['path']}"
    lines.extend(["", f"[0057]({rule}) задаёт порядок проверки. Владелец решает, менять ли 0052."])
    if sources["intent"]["status"] == "projection_supplied":
        lines.append("Предоставлены адреса источников SpecDraft. Точные цитаты доступны локально через "
                     "`Experiments/ResumePriority/intent.py --show-words`.")
    else:
        lines.append("Локальная сверка с заметками SpecDraft отсутствует. Сравнение опирается на публичные тексты.")
    lines.extend(["", f"## Как меняется оценка · всего попыток {detail['attempt_count']}", "",
                  f"Функция включена — {detail['enabled_attempts']}, выключена — {detail['unavailable_attempts']}. "
                  f"Среди активных попыток первый кадр зафиксирован — {detail['observed_first_frames']}, "
                  f"наблюдение первого кадра отсутствует — {detail['unknown_first_frames']}.", "",
                  "В колонке «Сначала API» сохраняются первый кадр и допуск ±500 мс. "
                  "Без допуска требуется точное совпадение позиции.", "",
                  "| Попытка | Запись | Первый ±500 мс | Любой ±500 мс | Первый без допуска | Сначала API | Любой без допуска |",
                  "|---|---|---|---|---|---|---|"])
    attempts = list(report["attempts"])
    if detail["targeted"]:
        attempts.append(detail["targeted"])
    for attempt in attempts:
        row = attempt["readings"]
        lines.append(f"| `{attempt['scenario_id']}` | {attempt['recorded'] or '—'} | {row['adopted']} | "
                     f"{row['selector']} | {row['tolerance']} | {row['position']} | {row['combined']} |")
    lines.extend(["", "## Наблюдаемые различия", ""])
    for key, relation in detail["relations"].items():
        plus = ", ".join(relation["accepted_only_by_edit"]) or "—"
        minus = ", ".join(relation["accepted_only_by_original"]) or "—"
        lines.append(f"- **{key}**. Только новая трактовка — {plus}. Только исходная — {minus}. "
                     f"Недостаточно наблюдений — {len(relation['unresolved'])}.")
    lines.extend(["", "### Связанные проверки", ""])
    for row in sources["binding"]["scenarios"]:
        lines.append(f"- `{row['id']}` · `{row['acceptance']}` · шагов в исходном порядке — "
                     f"{len(row['steps_sha256'])}.")
    lines.append("В /acceptance/1 поздний подходящий кадр не исправляет неверный старт. "
                 "Для каждой попытки здесь сохраняется исходная оценка первого кадра.")
    lines.extend(["", "## Синтетические примеры без запуска", "",
                  "Если первый кадр подходит, среди показанных кадров этой операции уже есть хотя бы один подходящий. "
                  "Обратное неверно. При цели 42 с в окне [0 с, 42 с] подходит только поздний кадр. "
                  "Точное совпадение входит в допуск ±500 мс. В полном окне с единственным кадром на 41,5 с "
                  "First выполняется, а Any с точным совпадением нарушается. Замена обоих условий меняет ответ в обе стороны.",
                  "", "Сравним только два приоритета при первом кадре с допуском ±500 мс. "
                  "Плеер помнит ноль, API хранит 42 с. Старт на нуле подходит только при приоритете плеера, "
                  "старт на 42 с — только при приоритете API. Эти примеры не входят в число попыток.", "",
                  "## Недостающие факты и решение владельца", ""])
    status = detail["priority_example"]["state"]
    scope = detail["position_scope"]
    if scope["mode"] == "explicit":
        selected = scope["retained"]
        full = detail["retained_position_search"]
        lines.append(f"Для подбора примера приоритета оператор выбрал {selected['attempt_count']} "
                     f"из {full['attempt_count']} попыток. Все выводы по полной записи сохранены.")
        lines.extend(f"- `{entry['scenario_id']}` · `{entry['attempt']}`" for entry in selected["attempts"])
        for label, group in (("Выборка до проверки", selected), ("Полная исходная запись", full),
                             ("Выборка с отдельной попыткой Swift", scope["with_targeted"])):
            if group is None:
                continue
            names = group["accepted_only_by_edit"] + group["accepted_only_by_original"]
            lines.append(f"- {label} · {group['attempt_count']} попыток. "
                         f"Различающие примеры — {', '.join(names) or 'не найдены'}.")
    inputs = detail["retained_position_search"]["inputs"]
    lines.append(f"Сохранённые входы для приоритета позиции. Цели совпадают — {len(inputs['agree'])}, "
                 f"различаются — {len(inputs['differ'])}, известна только позиция API — {len(inputs['api_only'])}, "
                 f"исходные данные отсутствуют — {len(inputs['missing'])}.")
    if status == "unexecuted":
        lines.append("В заданной области поиска нет различающего примера для приоритета позиции. "
                     "Подготовлен `resume-priority.swift`. Запуск ожидает проверки исходника. "
                     "Ожидания зафиксированы заранее — плеер 0 мс, API 42 000 мс.")
        lines.extend(["", "SHA-256 исходника для сверки при проверке", "", f"`{detail['priority_example']['sha256']}`"])
    elif status == "observed":
        first = detail["targeted"]["frames"][0]
        media = "запрошенного видео" if first["same_media"] else "другого видео"
        lines.append(f"Добавлено одно отдельное наблюдение Swift. Приоритет плеера даёт цель 0 мс, "
                     f"приоритет API — 42 000 мс. Первый кадр {media} — "
                     f"{first['ms']} мс. Попытки исходной записи сохранены.")
    else:
        lines.append("В сохранённых наблюдениях уже есть различие при смене приоритета позиции.")
    lines.extend(["", "Поиск ограничен доступными попытками. Когда нет различий, вопрос эквивалентности остаётся открытым. "
                  "Колонки показывают возможную трактовку одного события. Для сравнения сборок действует outcome-diff.",
                  "", "**Решение владельца.** Сохранить обязательный первый кадр, границы ±500 мс и приоритет "
                  "известной позиции или изменить одно из этих условий?", ""])
    return "\n".join(lines)
