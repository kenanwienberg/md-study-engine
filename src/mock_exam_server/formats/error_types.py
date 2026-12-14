"""Parser and starter catalog for error-types.md (and legacy fehlertypen.md)."""

from __future__ import annotations

import re
from pathlib import Path

from mock_exam_server.formats.common import (
    ID_PATTERN,
    FormatError,
    FormatException,
    parse_frontmatter,
    check_format_version,
    split_sections,
)
from mock_exam_server.formats.models import ErrorType, ErrorTypeCatalog

ENTRY_PATTERN = re.compile(r"^- ([a-z0-9-]+):\s*(.+)$")

STARTER_CATALOG_MD = """---
exam: error_types
format: 1
---

# Error Types

## References & Citations
- missing-reference: Required source, standard, or rule omitted
- imprecise-reference: General source named, but specific section or detail is missing or wrong
- wrong-reference: Incorrect rule, concept, or specification cited

## Structure & Logic
- missing-step: A required step in the analysis or workflow is missing
- wrong-order: Steps or arguments presented out of logical sequence
- missing-conclusion: No clear conclusion or final answer stated

## Content & Reasoning
- missing-application: Rule or concept stated, but not applied to the given scenario
- shallow-analysis: Trade-off or evaluation lacks concrete supporting arguments
- missing-justification: Claim made without explanation or "because" reasoning
- wrong-terminology: Technical term misused or confused with another
- missed-fact: Important detail from the prompt ignored

## Math & Method
- wrong-formula: Incorrect formula or method chosen
- calculation-error: Right approach, but arithmetic or unit mistake

## Completeness
- incomplete-answer: Part of the question left unanswered
"""


def parse_error_types(text: str, path: Path | None = None) -> ErrorTypeCatalog:
    """Parse and validate an error-types catalog (error-types.md or legacy fehlertypen.md)."""
    fm, body = parse_frontmatter(text, path=path)
    errors: list[FormatError] = []

    doc_type = fm.get("exam") if "exam" in fm else fm.get("lernapp")
    if doc_type not in ("error_types", "fehlertypen"):
        errors.append(
            FormatError(
                f"Frontmatter must contain 'exam: error_types' (found: {doc_type!r}).",
                path,
                2,
            )
        )

    fmt_version, fmt_errors = check_format_version(fm, path=path)
    errors.extend(fmt_errors)

    _, sections = split_sections(body)
    if not sections:
        errors.append(
            FormatError("Error-type catalog contains no categories ('## <Category>').", path, 1)
        )

    entries: dict[str, ErrorType] = {}

    for section in sections:
        category = section.heading.strip()
        if not category:
            errors.append(FormatError("Empty category heading.", path, section.line))
            continue

        for line_no, line in section.header_lines:
            if line.strip() == "":
                continue
            match = ENTRY_PATTERN.match(line)
            if not match:
                errors.append(
                    FormatError(
                        f"Invalid error-type entry '{line.strip()}' (expected '- slug: description').",
                        path,
                        line_no,
                    )
                )
                continue
            slug = match.group(1).strip()
            description = match.group(2).strip()
            if not ID_PATTERN.match(slug):
                errors.append(
                    FormatError(
                        f"Invalid error-type slug '{slug}' (allowed: a-z, 0-9, '-').",
                        path,
                        line_no,
                    )
                )
                continue
            if not description:
                errors.append(
                    FormatError(
                        f"Description for error type '{slug}' cannot be empty.",
                        path,
                        line_no,
                    )
                )
                continue
            if slug in entries:
                errors.append(
                    FormatError(
                        f"Duplicate error-type slug '{slug}' (already defined on line {entries[slug].line}).",
                        path,
                        line_no,
                    )
                )
                continue
            entries[slug] = ErrorType(
                slug=slug,
                category=category,
                description=description,
                line=line_no,
            )

    if not entries and not errors:
        errors.append(FormatError("Error-type catalog contains no entries.", path, 1))

    if errors:
        raise FormatException(errors)

    return ErrorTypeCatalog(
        entries=entries,
        format_version=fmt_version,
        path=path,
    )


def write_starter_catalog(path: Path) -> bool:
    """Write the starter error-type catalog if the target file does not yet exist."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STARTER_CATALOG_MD, encoding="utf-8", newline="\n")
    return True
