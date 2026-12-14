"""Parser and validator for quiz Markdown files."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from mock_exam_server.formats.common import (
    ID_PATTERN,
    FormatError,
    FormatException,
    check_format_version,
    merge_tags,
    parse_frontmatter,
    parse_number,
    parse_property,
    parse_tags_list,
    split_sections,
)
from mock_exam_server.formats.models import Option, Question, QuestionType, Quiz

ALLOWED_FM_FIELDS = {
    "exam",
    "format",
    "quiz_id",
    "title",
    "tags",
    "time_min",
    "source",
    # Legacy aliases
    "lernapp",
    "titel",
    "zeit_min",
    "quelle",
}

PROPERTY_ALIAS_MAP = {
    "type": "type",
    "typ": "type",
    "points": "points",
    "punkte": "points",
    "tags": "tags",
    "reference": "reference",
    "fundstelle": "reference",
    "shuffle": "shuffle",
    "mischen": "shuffle",
}

TYPE_ALIAS_MAP: dict[str, QuestionType] = {
    "mc": "mc",
    "free": "free",
    "frei": "free",
    "card": "card",
    "karte": "card",
}

SUBSECTION_ALIAS_MAP = {
    "Question": "Question",
    "Options": "Options",
    "Solution": "Solution",
    "Rubric": "Rubric",
    "Explanation": "Explanation",
    # Legacy aliases
    "Frage": "Question",
    "Optionen": "Options",
    "Lösung": "Solution",
    "Bewertung": "Rubric",
    "Erklärung": "Explanation",
}

ALLOWED_SUBSECTIONS_ALL = {"Question", "Options", "Solution", "Rubric", "Explanation"}

REQUIRED_SECTIONS: dict[QuestionType, set[str]] = {
    "mc": {"Question", "Options"},
    "free": {"Question", "Solution"},
    "card": {"Question", "Solution"},
}

ALLOWED_SECTIONS: dict[QuestionType, set[str]] = {
    "mc": {"Question", "Options", "Explanation"},
    "free": {"Question", "Solution", "Rubric", "Explanation"},
    "card": {"Question", "Solution", "Explanation"},
}

QUESTION_HEADING_SEP = re.compile(r"\s+[–—-]\s+")
OPTION_PATTERN = re.compile(r"^- \[([ xX])\] (.*)$")


def parse_quiz(text: str, path: Path | None = None) -> Quiz:
    """Parse and validate a quiz Markdown file strictly."""
    fm, body = parse_frontmatter(text, path=path)
    errors: list[FormatError] = []

    for key in fm:
        if key not in ALLOWED_FM_FIELDS:
            errors.append(FormatError(f"Unknown frontmatter field '{key}'.", path, 2))

    doc_type = fm.get("exam") if "exam" in fm else fm.get("lernapp")
    if doc_type != "quiz":
        errors.append(
            FormatError(
                f"Frontmatter must contain 'exam: quiz' (found: {doc_type!r}).",
                path,
                2,
            )
        )

    fmt_version, fmt_errors = check_format_version(fm, path=path)
    errors.extend(fmt_errors)

    quiz_id_raw = fm.get("quiz_id")
    quiz_id = ""
    if not isinstance(quiz_id_raw, str) or not quiz_id_raw.strip():
        errors.append(FormatError("Required frontmatter field 'quiz_id' is missing.", path, 2))
    else:
        quiz_id = quiz_id_raw.strip()
        if not ID_PATTERN.match(quiz_id):
            errors.append(
                FormatError(
                    f"Invalid quiz_id '{quiz_id}' (allowed: lowercase a-z, digits 0-9, and '-').",
                    path,
                    2,
                )
            )

    title_raw = fm.get("title") if "title" in fm else fm.get("titel")
    title = ""
    if not isinstance(title_raw, str) or not title_raw.strip():
        errors.append(FormatError("Required frontmatter field 'title' is missing.", path, 2))
    else:
        title = title_raw.strip()

    quiz_tags: list[str] = []
    if "tags" in fm and fm["tags"] is not None:
        if not isinstance(fm["tags"], list):
            errors.append(
                FormatError("Frontmatter field 'tags' must be a list (e.g. [a, b]).", path, 2)
            )
        else:
            quiz_tags = parse_tags_list(fm["tags"])

    time_min: int | None = None
    time_key = "time_min" if "time_min" in fm else ("zeit_min" if "zeit_min" in fm else None)
    if time_key is not None and fm[time_key] is not None:
        tm = fm[time_key]
        if isinstance(tm, bool) or not isinstance(tm, int) or tm <= 0:
            errors.append(
                FormatError(
                    f"Frontmatter field '{time_key}' must be a positive integer (found: {tm!r}).",
                    path,
                    2,
                )
            )
        else:
            time_min = tm

    source: str | None = None
    source_raw = fm.get("source") if "source" in fm else fm.get("quelle")
    if source_raw is not None:
        source = str(source_raw).strip() or None

    preamble, sections = split_sections(body)

    for line_no, line in preamble:
        if line.startswith("### ") and not line.startswith("#### "):
            errors.append(
                FormatError(
                    f"Unexpected section '{line.strip()}' before the first question.",
                    path,
                    line_no,
                )
            )

    if not sections:
        errors.append(FormatError("Quiz contains no questions ('## <question_id>').", path, 1))

    questions: list[Question] = []
    seen_question_ids: dict[str, int] = {}

    for section in sections:
        parts = QUESTION_HEADING_SEP.split(section.heading, maxsplit=1)
        question_id = parts[0].strip()
        question_title = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None

        if not ID_PATTERN.match(question_id):
            errors.append(
                FormatError(
                    f"Invalid question ID '{question_id}' (allowed: a-z, 0-9, '-').",
                    path,
                    section.line,
                    question_id,
                )
            )
        elif question_id in seen_question_ids:
            errors.append(
                FormatError(
                    f"Duplicate question ID '{question_id}' (already defined on line {seen_question_ids[question_id]}).",
                    path,
                    section.line,
                    question_id,
                )
            )
        else:
            seen_question_ids[question_id] = section.line

        props: dict[str, tuple[int, str]] = {}
        for line_no, line in section.header_lines:
            if line.strip() == "":
                continue
            parsed = parse_property(line, tolerant=False)
            if parsed is None:
                errors.append(
                    FormatError(
                        f"Invalid property line '{line.strip()}' (expected: '- key: value').",
                        path,
                        line_no,
                        question_id,
                    )
                )
                continue
            raw_key, value = parsed
            canonical_key = PROPERTY_ALIAS_MAP.get(raw_key)
            if canonical_key is None:
                errors.append(
                    FormatError(
                        f"Unknown property '{raw_key}'.",
                        path,
                        line_no,
                        question_id,
                    )
                )
                continue
            if canonical_key in props:
                errors.append(
                    FormatError(
                        f"Duplicate property '{raw_key}'.",
                        path,
                        line_no,
                        question_id,
                    )
                )
                continue
            props[canonical_key] = (line_no, value)

        q_type: QuestionType | None = None
        if "type" not in props:
            errors.append(
                FormatError("Required property 'type' is missing.", path, section.line, question_id)
            )
        else:
            type_line, type_val = props["type"]
            mapped_type = TYPE_ALIAS_MAP.get(type_val)
            if mapped_type is None:
                errors.append(
                    FormatError(
                        f"Invalid question type '{type_val}' (allowed: mc, free, card).",
                        path,
                        type_line,
                        question_id,
                    )
                )
            else:
                q_type = mapped_type

        points = 1.0
        if "points" in props:
            p_line, p_val = props["points"]
            parsed_p = parse_number(p_val)
            if parsed_p is None or parsed_p <= 0:
                errors.append(
                    FormatError(
                        f"Invalid points value '{p_val}' (expected a positive number).",
                        path,
                        p_line,
                        question_id,
                    )
                )
            else:
                points = parsed_p
        elif q_type == "free":
            errors.append(
                FormatError(
                    "Required property 'points' is missing for free-text question (type: free).",
                    path,
                    section.line,
                    question_id,
                )
            )

        shuffle = True
        if "shuffle" in props:
            s_line, s_val = props["shuffle"]
            if q_type is not None and q_type != "mc":
                errors.append(
                    FormatError(
                        "Property 'shuffle' is only allowed for 'type: mc'.",
                        path,
                        s_line,
                        question_id,
                    )
                )
            elif s_val.lower() in ("no", "nein", "false"):
                shuffle = False
            elif s_val.lower() in ("yes", "ja", "true"):
                shuffle = True
            else:
                errors.append(
                    FormatError(
                        f"Invalid value for 'shuffle': '{s_val}' (expected: yes or no).",
                        path,
                        s_line,
                        question_id,
                    )
                )

        own_tags = parse_tags_list(props["tags"][1]) if "tags" in props else []
        merged_tags = merge_tags(quiz_tags, own_tags)
        reference = props["reference"][1].strip() or None if "reference" in props else None

        sub_map: dict[str, tuple[int, str, list[tuple[int, str]]]] = {}
        for sub in section.subsections:
            raw_name = sub.heading
            canonical_name = SUBSECTION_ALIAS_MAP.get(raw_name)
            if canonical_name is None or canonical_name not in ALLOWED_SUBSECTIONS_ALL:
                errors.append(
                    FormatError(
                        f"Unknown section '### {raw_name}'.",
                        path,
                        sub.line,
                        question_id,
                    )
                )
                continue
            if canonical_name in sub_map:
                errors.append(
                    FormatError(
                        f"Duplicate section '### {raw_name}'.",
                        path,
                        sub.line,
                        question_id,
                    )
                )
                continue
            sub_map[canonical_name] = (sub.line, sub.content(), sub.lines)

        if q_type is not None:
            for req in sorted(REQUIRED_SECTIONS[q_type]):
                if req not in sub_map:
                    errors.append(
                        FormatError(
                            f"Required section '### {req}' is missing for type '{q_type}'.",
                            path,
                            section.line,
                            question_id,
                        )
                    )
            for name, (sub_line, _, _) in sub_map.items():
                if name not in ALLOWED_SECTIONS[q_type]:
                    errors.append(
                        FormatError(
                            f"Section '### {name}' is not allowed for type '{q_type}'.",
                            path,
                            sub_line,
                            question_id,
                        )
                    )

        question_md = sub_map["Question"][1] if "Question" in sub_map else ""
        if "Question" in sub_map and not question_md.strip():
            errors.append(
                FormatError(
                    "Section '### Question' cannot be empty.",
                    path,
                    sub_map["Question"][0],
                    question_id,
                )
            )

        solution_md = sub_map["Solution"][1] if "Solution" in sub_map else None
        if solution_md is not None and not solution_md.strip():
            errors.append(
                FormatError(
                    "Section '### Solution' cannot be empty.",
                    path,
                    sub_map["Solution"][0],
                    question_id,
                )
            )

        rubric_md = sub_map["Rubric"][1] if "Rubric" in sub_map else None
        explanation_md = sub_map["Explanation"][1] if "Explanation" in sub_map else None

        options: list[Option] = []
        if q_type == "mc" and "Options" in sub_map:
            opt_line, _, opt_lines = sub_map["Options"]
            for l_no, l_text in opt_lines:
                if l_text.strip() == "":
                    continue
                match = OPTION_PATTERN.match(l_text)
                if not match:
                    errors.append(
                        FormatError(
                            f"Invalid option '{l_text.strip()}' (expected '- [ ] Text' or '- [x] Text').",
                            path,
                            l_no,
                            question_id,
                        )
                    )
                    continue
                opt_text = match.group(2).strip()
                if not opt_text:
                    errors.append(
                        FormatError(
                            "Option text cannot be empty.",
                            path,
                            l_no,
                            question_id,
                        )
                    )
                    continue
                options.append(Option(text=opt_text, correct=match.group(1).lower() == "x"))

            if len(options) < 2 or len(options) > 9:
                errors.append(
                    FormatError(
                        f"MC question requires 2 to 9 options (found: {len(options)}).",
                        path,
                        opt_line,
                        question_id,
                    )
                )
            if not any(opt.correct for opt in options):
                errors.append(
                    FormatError(
                        "MC question must have at least one correct option ('- [x]').",
                        path,
                        opt_line,
                        question_id,
                    )
                )

        if q_type is not None:
            questions.append(
                Question(
                    question_id=question_id,
                    quiz_id=quiz_id,
                    type=q_type,
                    title=question_title,
                    tags=merged_tags,
                    points=points,
                    reference=reference,
                    question_md=question_md,
                    options=options,
                    solution_md=solution_md,
                    rubric_md=rubric_md,
                    explanation_md=explanation_md,
                    shuffle=shuffle,
                    line=section.line,
                )
            )

    if errors:
        raise FormatException(errors)

    return Quiz(
        quiz_id=quiz_id,
        title=title,
        questions=questions,
        tags=quiz_tags,
        time_min=time_min,
        source=source,
        format_version=fmt_version if fmt_version is not None else 1,
        path=path,
    )


def check_quizzes_uniqueness(quizzes: list[Quiz]) -> dict[Path | str, list[FormatError]]:
    """Check for duplicate quiz_id and question_id across multiple quiz files."""
    result: dict[Path | str, list[FormatError]] = defaultdict(list)

    by_quiz_id: dict[str, list[Quiz]] = defaultdict(list)
    by_question_id: dict[str, list[tuple[Quiz, Question]]] = defaultdict(list)

    for quiz in quizzes:
        by_quiz_id[quiz.quiz_id].append(quiz)
        for question in quiz.questions:
            by_question_id[question.question_id].append((quiz, question))

    for qid, group in by_quiz_id.items():
        if len(group) > 1:
            locations = ", ".join(str(q.path or q.quiz_id) for q in group)
            for quiz in group:
                key: Path | str = quiz.path if quiz.path is not None else quiz.quiz_id
                result[key].append(
                    FormatError(
                        f"Duplicate quiz_id '{qid}' across multiple files ({locations}).",
                        path=quiz.path,
                        line=2,
                    )
                )

    for fid, group in by_question_id.items():
        involved_quizzes = {id(q) for q, _ in group}
        if len(involved_quizzes) > 1:
            locations = ", ".join(str(q.path or q.quiz_id) for q, _ in group)
            for quiz, question in group:
                key = quiz.path if quiz.path is not None else quiz.quiz_id
                result[key].append(
                    FormatError(
                        f"Duplicate question ID '{fid}' across multiple files ({locations}).",
                        path=quiz.path,
                        line=question.line,
                        question_id=fid,
                    )
                )

    return dict(result)
