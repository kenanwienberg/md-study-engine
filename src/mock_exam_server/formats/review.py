"""Fault-tolerant parser and validator for LLM review Markdown files."""

from __future__ import annotations

import re
from pathlib import Path

from mock_exam_server.formats.common import (
    FormatError,
    FormatException,
    check_format_version,
    parse_frontmatter,
    parse_points_value,
    parse_property,
    parse_tags_list,
    split_sections,
    strip_inline_decoration,
    value_as_iso_string,
)
from mock_exam_server.formats.models import (
    ErrorTypeCatalog,
    NewErrorTypeSuggestion,
    Notice,
    QuestionCorrection,
    Recommendation,
    Review,
    ReviewEntry,
    Session,
)

RECOMMENDATION_PATTERN = re.compile(r"^(?:\d+[.)]|-|\*)\s+(.*)$")
TRAILING_BACKTICK_TAGS_PATTERN = re.compile(r"(?:\s+`([^`]+)`)+$")
SINGLE_BACKTICK_PATTERN = re.compile(r"`([^`]+)`")
LIST_COLON_PATTERN = re.compile(r"^- ([^:]+?):\s*(.*)$")


def _extract_recommendation(line: str) -> Recommendation | None:
    match = RECOMMENDATION_PATTERN.match(line.strip())
    if not match:
        return None
    raw_text = match.group(1).strip()
    if not raw_text:
        return None

    tags: list[str] = []
    tag_block = TRAILING_BACKTICK_TAGS_PATTERN.search(raw_text)
    if tag_block:
        tags = [t.strip() for t in SINGLE_BACKTICK_PATTERN.findall(tag_block.group(0)) if t.strip()]
        text = raw_text[: tag_block.start()].strip()
    else:
        text = raw_text
    return Recommendation(text=text, tags=tags)


def parse_review(
    text: str,
    path: Path | None = None,
    session: Session | None = None,
    catalog: ErrorTypeCatalog | None = None,
) -> Review:
    """Parse a review Markdown file with fault tolerance for individual entries.

    Structural frontmatter errors raise FormatException; invalid per-answer entries
    are skipped and recorded as Notices.
    """
    fm, body = parse_frontmatter(text, path=path)
    errors: list[FormatError] = []

    doc_type = fm.get("exam") if "exam" in fm else fm.get("lernapp")
    if doc_type not in ("review", "bewertung"):
        errors.append(
            FormatError(
                f"Frontmatter must contain 'exam: review' (found: {doc_type!r}).",
                path,
                2,
            )
        )

    fmt_version, fmt_errors = check_format_version(fm, path=path)
    errors.extend(fmt_errors)

    session_id_raw = fm.get("session_id") if "session_id" in fm else fm.get("sitzung_id")
    session_id = str(session_id_raw).strip() if session_id_raw is not None else ""
    if not session_id:
        errors.append(FormatError("Required frontmatter field 'session_id' is missing.", path, 2))

    date_raw = fm.get("date") if "date" in fm else fm.get("datum")
    date = value_as_iso_string(date_raw) if date_raw is not None else ""
    if not date:
        errors.append(FormatError("Required frontmatter field 'date' is missing.", path, 2))

    if errors:
        raise FormatException(errors)

    rev_raw = fm.get("reviewed_by") if "reviewed_by" in fm else fm.get("bewertet_von")
    reviewed_by = str(rev_raw).strip() or None if rev_raw is not None else None

    _, sections = split_sections(body)

    overall_md: str | None = None
    overall_points_text: str | None = None
    entries: dict[str, ReviewEntry] = {}
    recommendations: list[Recommendation] = []
    question_corrections: list[QuestionCorrection] = []
    new_error_types: list[NewErrorTypeSuggestion] = []
    notices: list[Notice] = []

    for section in sections:
        heading_clean = strip_inline_decoration(section.heading.strip())
        key_lower = heading_clean.lower()

        if key_lower in ("overall", "gesamt"):
            prose: list[str] = []
            for _, line in section.header_lines:
                prop = parse_property(line, tolerant=True)
                if prop and prop[0] in ("points", "punkte"):
                    overall_points_text = prop[1]
                else:
                    prose.append(line)
            while prose and prose[0].strip() == "":
                prose.pop(0)
            while prose and prose[-1].strip() == "":
                prose.pop()
            overall_md = "\n".join(prose) if prose else None
            continue

        if key_lower in ("recommendations", "empfehlungen"):
            for _, line in section.header_lines:
                if line.strip() == "":
                    continue
                rec = _extract_recommendation(line)
                if rec is not None:
                    recommendations.append(rec)
            continue

        if key_lower in ("question corrections", "fragenkorrekturen"):
            for _, line in section.header_lines:
                match = LIST_COLON_PATTERN.match(line.strip())
                if match:
                    qid = strip_inline_decoration(match.group(1))
                    note = match.group(2).strip()
                    if qid and note:
                        question_corrections.append(QuestionCorrection(question_id=qid, note=note))
            continue

        if key_lower in ("suggested error types", "new error types", "neue fehlertypen"):
            for _, line in section.header_lines:
                match = LIST_COLON_PATTERN.match(line.strip())
                if match:
                    slug = strip_inline_decoration(match.group(1))
                    desc = match.group(2).strip()
                    if slug and desc:
                        new_error_types.append(
                            NewErrorTypeSuggestion(slug=slug, description=desc)
                        )
            continue

        answer_id = heading_clean
        points: float | None = None
        points_invalid = False
        error_types: list[str] = []

        for line_no, line in section.header_lines:
            if line.strip() == "":
                continue
            prop = parse_property(line, tolerant=True)
            if prop is None:
                continue
            key, val = prop
            if key in ("points", "punkte"):
                parsed_p = parse_points_value(val)
                if parsed_p is None or parsed_p < 0:
                    points_invalid = True
                    notices.append(
                        Notice(
                            kind="invalid_points",
                            message=f"Invalid points value '{val}' – entry skipped.",
                            line=line_no,
                            answer_id=answer_id,
                            path=path,
                        )
                    )
                else:
                    points = parsed_p
            elif key in ("error_types", "fehlertypen"):
                error_types = parse_tags_list(val)

        if points_invalid:
            continue

        feedback_md = ""
        for sub in section.subsections:
            if strip_inline_decoration(sub.heading).lower() == "feedback":
                feedback_md = sub.content()
                break

        entries[answer_id] = ReviewEntry(
            answer_id=answer_id,
            points=points,
            error_types=error_types,
            feedback_md=feedback_md,
            line=section.line,
        )

    review = Review(
        session_id=session_id,
        date=date,
        reviewed_by=reviewed_by,
        format_version=fmt_version,
        overall_md=overall_md,
        overall_points_text=overall_points_text,
        entries=entries,
        recommendations=recommendations,
        question_corrections=question_corrections,
        new_error_types=new_error_types,
        notices=notices,
        path=path,
    )

    if session is not None or catalog is not None:
        return validate_review(review, session=session, catalog=catalog)
    return review


def validate_review(
    review: Review,
    session: Session | None = None,
    catalog: ErrorTypeCatalog | None = None,
) -> Review:
    """Validate a parsed review against its session and error-type catalog.

    Invalid entries (unknown answer ID, missing points on free-text, points > max_points)
    are skipped with a Notice. Unknown error types are kept but flagged.
    """
    new_notices = list(review.notices)
    valid_entries: dict[str, ReviewEntry] = {}

    answers_map = (
        {a.answer_id: a for a in session.answers} if session is not None else None
    )

    if session is not None and review.session_id != session.session_id:
        new_notices.append(
            Notice(
                kind="session_id_mismatch",
                message=(
                    f"session_id '{review.session_id}' does not match session "
                    f"'{session.session_id}'."
                ),
                line=2,
                path=review.path,
            )
        )

    for answer_id, entry in review.entries.items():
        points = entry.points

        if answers_map is not None:
            if answer_id not in answers_map:
                new_notices.append(
                    Notice(
                        kind="unknown_answer_id",
                        message=f"Unknown answer ID '{answer_id}' – entry skipped.",
                        line=entry.line,
                        answer_id=answer_id,
                        path=review.path,
                    )
                )
                continue

            answer = answers_map[answer_id]
            if answer.type == "mc":
                # MC scores are determined deterministically by the app; LLM value ignored.
                points = None
            else:
                if points is None:
                    new_notices.append(
                        Notice(
                            kind="missing_points",
                            message=(
                                f"Missing points for answer '{answer_id}' "
                                f"(type: {answer.type}) – entry skipped."
                            ),
                            line=entry.line,
                            answer_id=answer_id,
                            path=review.path,
                        )
                    )
                    continue
                if points < 0 or points > answer.max_points:
                    new_notices.append(
                        Notice(
                            kind="invalid_points",
                            message=(
                                f"Invalid points {points:g} (allowed: 0 to "
                                f"{answer.max_points:g}) – entry skipped."
                            ),
                            line=entry.line,
                            answer_id=answer_id,
                            path=review.path,
                        )
                    )
                    continue

        unknown_et: list[str] = []
        if catalog is not None:
            for et in entry.error_types:
                if et not in catalog:
                    unknown_et.append(et)
                    new_notices.append(
                        Notice(
                            kind="unknown_error_type",
                            message=f"Error type '{et}' is not in catalog.",
                            line=entry.line,
                            answer_id=answer_id,
                            path=review.path,
                        )
                    )

        valid_entries[answer_id] = ReviewEntry(
            answer_id=answer_id,
            points=points,
            error_types=list(entry.error_types),
            unknown_error_types=unknown_et,
            feedback_md=entry.feedback_md,
            line=entry.line,
        )

    return Review(
        session_id=review.session_id,
        date=review.date,
        reviewed_by=review.reviewed_by,
        format_version=review.format_version,
        overall_md=review.overall_md,
        overall_points_text=review.overall_points_text,
        entries=valid_entries,
        recommendations=list(review.recommendations),
        question_corrections=list(review.question_corrections),
        new_error_types=list(review.new_error_types),
        notices=new_notices,
        path=review.path,
    )
