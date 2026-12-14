"""Parser and lossless round-trip writer for session Markdown files."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from mock_exam_server import __version__
from mock_exam_server.formats.common import (
    FormatError,
    FormatException,
    check_format_version,
    format_number,
    format_yaml_value,
    parse_frontmatter,
    parse_number,
    parse_property,
    parse_tags_list,
    split_sections,
    value_as_iso_string,
)
from mock_exam_server.formats.models import (
    Answer,
    McResult,
    Question,
    Quiz,
    ReportedQuestion,
    Session,
    SessionMode,
    SessionStatus,
)

NO_ANSWER_MARKER = "_(no answer)_"
LEGACY_NO_ANSWER_MARKER = "_(keine Antwort)_"
REPORTED_WITH_REASON_PATTERN = re.compile(r"^- ([a-z0-9-]+)\s+\(([^)]+)\):\s*(.*)$")
REPORTED_NO_REASON_PATTERN = re.compile(r"^- ([a-z0-9-]+):\s*(.*)$")

MC_LETTERS = "ABCDEFGHI"

MODE_ALIAS_MAP: dict[str, SessionMode] = {
    "exam": "exam",
    "klausur": "exam",
    "practice": "practice",
    "uebung": "practice",
}

STATUS_ALIAS_MAP: dict[str, SessionStatus] = {
    "in_progress": "in_progress",
    "in_bearbeitung": "in_progress",
    "submitted": "submitted",
    "abgegeben": "submitted",
}

TYPE_ALIAS_MAP = {
    "mc": "mc",
    "free": "free",
    "frei": "free",
    "card": "card",
    "karte": "card",
}

RESULT_ALIAS_MAP: dict[str, McResult] = {
    "correct": "correct",
    "richtig": "correct",
    "incorrect": "incorrect",
    "falsch": "incorrect",
}


def encode_answer_quote(text: str | None) -> str:
    """Encode a free-text answer losslessly as a Markdown blockquote."""
    if text is None or text == "":
        return f"> {NO_ANSWER_MARKER}"
    lines: list[str] = []
    for line in text.split("\n"):
        if line == "":
            lines.append(">")
        else:
            lines.append(f"> {line}")
    return "\n".join(lines)


def decode_answer_quote(lines: list[tuple[int, str]]) -> str | None:
    """Decode a Markdown blockquote back into the original text."""
    raw = [text for _, text in lines]
    while raw and raw[0].strip() == "":
        raw.pop(0)
    while raw and raw[-1].strip() == "":
        raw.pop()
    if not raw:
        return None
    if len(raw) == 1 and raw[0].strip() in (f"> {NO_ANSWER_MARKER}", f"> {LEGACY_NO_ANSWER_MARKER}"):
        return None

    result: list[str] = []
    for line in raw:
        if line == ">":
            result.append("")
        elif line.startswith("> "):
            result.append(line[2:])
        elif line.startswith(">"):
            result.append(line[1:])
        else:
            result.append(line)
    return "\n".join(result)


def _format_started_heading(started_iso: str) -> str:
    """Format an ISO timestamp as 'YYYY-MM-DD HH:MM' for the H1 heading."""
    try:
        timestamp = dt.datetime.fromisoformat(started_iso)
    except ValueError:
        return started_iso
    return timestamp.strftime("%Y-%m-%d %H:%M")


def format_mc_question_copy(question: Question) -> str:
    """Build the ### Question body for an MC question in original option order."""
    opt_lines = [
        f"{MC_LETTERS[idx]}. {opt.text}" for idx, opt in enumerate(question.options)
    ]
    if not opt_lines:
        return question.question_md
    return f"{question.question_md}\n\n" + "\n".join(opt_lines)


def create_session_from_quiz(
    quiz: Quiz,
    session_id: str,
    started_at: str,
    mode: SessionMode = "exam",
    app_version: str = __version__,
) -> Session:
    """Create a new 'in_progress' session from a parsed quiz."""
    answers: list[Answer] = []
    for idx, question in enumerate(quiz.questions, start=1):
        answer_id = f"{session_id}#{idx:03d}"
        if question.type == "mc":
            question_copy = format_mc_question_copy(question)
            correct = [
                MC_LETTERS[opt_idx]
                for opt_idx, opt in enumerate(question.options)
                if opt.correct
            ]
            answers.append(
                Answer(
                    answer_id=answer_id,
                    question_id=question.question_id,
                    type="mc",
                    question_copy_md=question_copy,
                    tags=list(question.tags),
                    max_points=question.points,
                    reference=question.reference,
                    correct=correct,
                )
            )
        else:
            answers.append(
                Answer(
                    answer_id=answer_id,
                    question_id=question.question_id,
                    type=question.type,
                    question_copy_md=question.question_md,
                    tags=list(question.tags),
                    max_points=question.points,
                    reference=question.reference,
                    solution_md=question.solution_md,
                    rubric_md=question.rubric_md,
                )
            )

    return Session(
        session_id=session_id,
        quiz_id=quiz.quiz_id,
        quiz_title=quiz.title,
        mode=mode,
        status="in_progress",
        started_at=started_at,
        time_min=quiz.time_min,
        app_version=app_version,
        format_version=1,
        answers=answers,
    )


def _parse_letters_list(value: str) -> list[str]:
    return [part.strip().upper() for part in value.split(",") if part.strip()]


def parse_session(text: str, path: Path | None = None) -> Session:
    """Parse a session Markdown file (supports canonical English and legacy German keys)."""
    fm, body = parse_frontmatter(text, path=path)
    errors: list[FormatError] = []

    doc_type = fm.get("exam") if "exam" in fm else fm.get("lernapp")
    if doc_type not in ("session", "sitzung"):
        errors.append(
            FormatError(
                f"Frontmatter must contain 'exam: session' (found: {doc_type!r}).",
                path,
                2,
            )
        )

    fmt_version, fmt_errors = check_format_version(fm, path=path)
    errors.extend(fmt_errors)

    def _req_str(primary: str, legacy: str, is_iso: bool = False) -> str:
        val = fm.get(primary) if primary in fm else fm.get(legacy)
        if val is None or str(val).strip() == "":
            errors.append(
                FormatError(f"Required frontmatter field '{primary}' is missing.", path, 2)
            )
            return ""
        return value_as_iso_string(val) if is_iso else str(val).strip()

    session_id = _req_str("session_id", "sitzung_id")
    quiz_id = _req_str("quiz_id", "quiz_id")
    quiz_title = _req_str("quiz_title", "quiz_titel")
    started_at = _req_str("started_at", "start", is_iso=True)

    mode_raw = str(fm.get("mode") if "mode" in fm else fm.get("modus", "")).strip()
    mode: SessionMode = "exam"
    if mode_raw not in MODE_ALIAS_MAP:
        errors.append(
            FormatError(
                f"Invalid mode '{mode_raw}' (allowed: exam, practice).",
                path,
                2,
            )
        )
    else:
        mode = MODE_ALIAS_MAP[mode_raw]

    status_raw = str(fm.get("status", "")).strip()
    status: SessionStatus = "in_progress"
    if status_raw not in STATUS_ALIAS_MAP:
        errors.append(
            FormatError(
                f"Invalid status '{status_raw}' (allowed: in_progress, submitted).",
                path,
                2,
            )
        )
    else:
        status = STATUS_ALIAS_MAP[status_raw]

    sub_raw = fm.get("submitted_at") if "submitted_at" in fm else fm.get("abgabe")
    submitted_at = value_as_iso_string(sub_raw) if sub_raw is not None else None

    def _opt_int(primary: str, legacy: str) -> int | None:
        key = primary if primary in fm else (legacy if legacy in fm else None)
        if key is None or fm[key] is None:
            return None
        val = fm[key]
        if isinstance(val, bool) or not isinstance(val, int):
            errors.append(
                FormatError(
                    f"Frontmatter field '{key}' must be an integer (found: {val!r}).",
                    path,
                    2,
                )
            )
            return None
        return val

    time_min = _opt_int("time_min", "zeit_min")
    overtime_s = _opt_int("overtime_s", "zeit_ueberschritten_s")
    duration_s = _opt_int("duration_s", "dauer_s")
    app_version = str(fm.get("app_version", __version__)).strip()

    _, sections = split_sections(body)
    answers: list[Answer] = []
    reported: list[ReportedQuestion] = []

    for section in sections:
        heading_norm = section.heading.strip()
        if heading_norm in ("Summary", "Statistik"):
            continue
        if heading_norm in ("Reported Questions", "Gemeldete Fragen"):
            for line_no, line in section.header_lines:
                if line.strip() == "":
                    continue
                m_reason = REPORTED_WITH_REASON_PATTERN.match(line)
                if m_reason:
                    reported.append(
                        ReportedQuestion(
                            question_id=m_reason.group(1).strip(),
                            reason=m_reason.group(2).strip(),
                            comment=m_reason.group(3).strip(),
                        )
                    )
                    continue
                m_plain = REPORTED_NO_REASON_PATTERN.match(line)
                if m_plain:
                    reported.append(
                        ReportedQuestion(
                            question_id=m_plain.group(1).strip(),
                            comment=m_plain.group(2).strip(),
                        )
                    )
                    continue
                errors.append(
                    FormatError(
                        f"Invalid entry in '## {heading_norm}': '{line.strip()}'.",
                        path,
                        line_no,
                    )
                )
            continue

        answer_id = heading_norm
        props: dict[str, tuple[int, str]] = {}
        for line_no, line in section.header_lines:
            if line.strip() == "":
                continue
            parsed = parse_property(line, tolerant=False)
            if parsed is None:
                errors.append(
                    FormatError(
                        f"Invalid property line '{line.strip()}'.",
                        path,
                        line_no,
                        answer_id,
                    )
                )
                continue
            props[parsed[0]] = (line_no, parsed[1])

        def _get_prop(primary: str, legacy: str) -> tuple[int, str] | None:
            if primary in props:
                return props[primary]
            return props.get(legacy)

        q_id_entry = _get_prop("question_id", "frage_id")
        question_id = q_id_entry[1] if q_id_entry else ""
        if not question_id:
            errors.append(
                FormatError("Property 'question_id' is missing.", path, section.line, answer_id)
            )

        type_entry = _get_prop("type", "typ")
        type_val = type_entry[1] if type_entry else ""
        q_type = TYPE_ALIAS_MAP.get(type_val)
        if q_type is None:
            errors.append(
                FormatError(
                    f"Invalid question type '{type_val}'.",
                    path,
                    section.line,
                    answer_id,
                )
            )
            q_type_resolved = "free"
        else:
            q_type_resolved = q_type

        tags = parse_tags_list(props["tags"][1]) if "tags" in props else []
        max_points = 1.0
        mp_entry = _get_prop("max_points", "max_punkte")
        if mp_entry is not None:
            p_line, p_text = mp_entry
            p_val = parse_number(p_text)
            if p_val is None or p_val <= 0:
                errors.append(
                    FormatError(
                        f"Invalid value for 'max_points': '{p_text}'.",
                        path,
                        p_line,
                        answer_id,
                    )
                )
            else:
                max_points = p_val

        ref_entry = _get_prop("reference", "fundstelle")
        reference = ref_entry[1].strip() or None if ref_entry else None

        sel_entry = _get_prop("selected", "gewaehlt")
        selected = _parse_letters_list(sel_entry[1]) if sel_entry else []

        cor_entry = _get_prop("correct", "richtig")
        correct = _parse_letters_list(cor_entry[1]) if cor_entry else []

        result: McResult | None = None
        res_entry = _get_prop("result", "ergebnis")
        if res_entry is not None:
            res_line, res_val = res_entry
            mapped_res = RESULT_ALIAS_MAP.get(res_val)
            if mapped_res is None:
                errors.append(
                    FormatError(
                        f"Invalid result '{res_val}' (expected: correct or incorrect).",
                        path,
                        res_line,
                        answer_id,
                    )
                )
            else:
                result = mapped_res

        guessed = False
        g_entry = _get_prop("guessed", "geraten")
        if g_entry is not None:
            guessed = g_entry[1].strip().lower() in ("yes", "ja", "true", "1")

        self_rating: int | None = None
        sr_entry = _get_prop("self_rating", "selbst")
        if sr_entry is not None:
            s_line, s_val = sr_entry
            try:
                sr_int = int(s_val)
                if sr_int not in (1, 2, 3, 4):
                    raise ValueError
                self_rating = sr_int
            except ValueError:
                errors.append(
                    FormatError(
                        f"Invalid self-rating 'self_rating: {s_val}' (expected 1-4).",
                        path,
                        s_line,
                        answer_id,
                    )
                )

        answer_duration_s: int | None = None
        dur_entry = _get_prop("duration_s", "dauer_s")
        if dur_entry is not None:
            d_line, d_val = dur_entry
            try:
                answer_duration_s = int(d_val)
            except ValueError:
                errors.append(
                    FormatError(
                        f"Invalid value for 'duration_s': '{d_val}'.",
                        path,
                        d_line,
                        answer_id,
                    )
                )

        sub_map = {sub.heading: sub for sub in section.subsections}
        q_sub = sub_map.get("Question") or sub_map.get("Frage")
        question_copy_md = q_sub.content() if q_sub is not None else ""

        ans_sub = sub_map.get("Answer") or sub_map.get("Antwort")
        answer_text = decode_answer_quote(ans_sub.lines) if ans_sub is not None else None

        sol_sub = sub_map.get("Reference Solution") or sub_map.get("Musterlösung")
        solution_md = sol_sub.content() if sol_sub is not None else None

        rub_sub = sub_map.get("Grading Rubric") or sub_map.get("Bewertungskriterien")
        rubric_md = rub_sub.content() if rub_sub is not None else None

        answers.append(
            Answer(
                answer_id=answer_id,
                question_id=question_id,
                type=q_type_resolved,  # type: ignore[arg-type]
                question_copy_md=question_copy_md,
                tags=tags,
                max_points=max_points,
                reference=reference,
                duration_s=answer_duration_s,
                answer_text=answer_text,
                selected=selected,
                correct=correct,
                result=result,
                self_rating=self_rating,
                guessed=guessed,
                solution_md=solution_md,
                rubric_md=rubric_md,
            )
        )

    if errors:
        raise FormatException(errors)

    return Session(
        session_id=session_id,
        quiz_id=quiz_id,
        quiz_title=quiz_title,
        mode=mode,
        status=status,
        started_at=started_at,
        submitted_at=submitted_at,
        time_min=time_min,
        overtime_s=overtime_s,
        duration_s=duration_s,
        app_version=app_version,
        format_version=fmt_version,
        answers=answers,
        reported=reported,
        path=path,
    )


def write_session(session: Session) -> str:
    """Serialize a session deterministically as UTF-8/LF canonical English Markdown."""
    lines: list[str] = ["---", "exam: session"]

    if session.format_version is not None:
        lines.append(f"format: {session.format_version}")
    lines.append(f"session_id: {format_yaml_value(session.session_id)}")
    lines.append(f"quiz_id: {format_yaml_value(session.quiz_id)}")
    lines.append(f"quiz_title: {format_yaml_value(session.quiz_title)}")
    lines.append(f"mode: {session.mode}")
    lines.append(f"status: {session.status}")
    lines.append(f"started_at: {session.started_at}")
    if session.submitted_at is not None:
        lines.append(f"submitted_at: {session.submitted_at}")
    if session.time_min is not None:
        lines.append(f"time_min: {session.time_min}")
    if session.overtime_s is not None:
        lines.append(f"overtime_s: {session.overtime_s}")
    if session.duration_s is not None:
        lines.append(f"duration_s: {session.duration_s}")
    lines.append(f"app_version: {format_yaml_value(session.app_version)}")
    lines.append("---")

    started_display = _format_started_heading(session.started_at)
    lines.append("")
    lines.append(f"# Session: {session.quiz_title}, {started_display}")
    has_gradable_cards = any(
        a.type == "card" and (session.mode == "exam" or a.answer_text is not None)
        for a in session.answers
    )
    target_text = (
        "all answers with `type: free` and answered `type: card`"
        if has_gradable_cards
        else "all answers with `type: free`"
    )

    lines.append("")
    lines.append("> [!info] For your LLM")
    lines.append(
        f"> Grade {target_text} (MC is already auto-graded and included for context). "
        f"Write the result in `exam: review` format to `reviews/{session.session_id}.md`. "
        "Use only answer IDs from this session and error types from `error-types.md`."
    )

    for answer in session.answers:
        lines.append("")
        lines.append(f"## {answer.answer_id}")
        lines.append(f"- question_id: {answer.question_id}")
        lines.append(f"- type: {answer.type}")
        if answer.tags:
            lines.append(f"- tags: {', '.join(answer.tags)}")
        lines.append(f"- max_points: {format_number(answer.max_points)}")
        if answer.reference is not None:
            lines.append(f"- reference: {answer.reference}")
        if answer.selected:
            lines.append(f"- selected: {', '.join(answer.selected)}")
        if answer.correct:
            lines.append(f"- correct: {', '.join(answer.correct)}")
        if answer.result is not None:
            lines.append(f"- result: {answer.result}")
        if answer.guessed:
            lines.append("- guessed: yes")
        if answer.self_rating is not None:
            lines.append(f"- self_rating: {answer.self_rating}")
        if answer.duration_s is not None:
            lines.append(f"- duration_s: {answer.duration_s}")

        lines.append("")
        lines.append("### Question")
        lines.append(answer.question_copy_md)

        if answer.type == "free" or (
            answer.type == "card"
            and (session.mode == "exam" or answer.answer_text is not None)
        ):
            lines.append("")
            lines.append("### Answer")
            lines.append(encode_answer_quote(answer.answer_text))

        if answer.solution_md is not None:
            lines.append("")
            lines.append("### Reference Solution")
            lines.append(answer.solution_md)

        if answer.rubric_md is not None:
            lines.append("")
            lines.append("### Grading Rubric")
            lines.append(answer.rubric_md)

    if session.reported:
        lines.append("")
        lines.append("## Reported Questions")
        for report in session.reported:
            if report.reason:
                lines.append(f"- {report.question_id} ({report.reason}): {report.comment}")
            else:
                lines.append(f"- {report.question_id}: {report.comment}")

    if session.answers:
        mc_answers = [a for a in session.answers if a.type == "mc"]
        free_answers = [a for a in session.answers if a.type == "free"]
        card_answers = [a for a in session.answers if a.type == "card"]

        lines.append("")
        lines.append("## Summary")
        if mc_answers:
            mc_correct = sum(1 for a in mc_answers if a.result == "correct")
            lines.append(f"- MC: {mc_correct} / {len(mc_answers)} correct")
        if free_answers:
            unit = "answer" if len(free_answers) == 1 else "answers"
            lines.append(f"- Free-text: {len(free_answers)} {unit}, awaiting review")
        if card_answers:
            lines.append(f"- Flashcards: {len(card_answers)}")

    return "\n".join(lines) + "\n"
