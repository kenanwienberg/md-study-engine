"""Tests for the error-type catalog and CLI validator 'mock-exam check'."""

from __future__ import annotations

from pathlib import Path

import pytest

from mock_exam_server.__main__ import check_paths, main
from mock_exam_server.formats.common import FormatException
from mock_exam_server.formats.error_types import (
    STARTER_CATALOG_MD,
    parse_error_types,
    write_starter_catalog,
)

EXAMPLES = Path(__file__).parent / "examples"


def test_error_types_example_and_starter_catalog(tmp_path: Path) -> None:
    catalog = parse_error_types((EXAMPLES / "error_types_valid.md").read_text(encoding="utf-8"))
    assert len(catalog) == 11
    assert "missing-reference" in catalog
    assert catalog.get("missing-reference").category == "References & Citations"  # type: ignore[union-attr]
    assert catalog.get("incomplete-answer").category == "Completeness"  # type: ignore[union-attr]

    # Starter catalog itself must parse cleanly
    starter = parse_error_types(STARTER_CATALOG_MD)
    assert len(starter) == 14
    assert "missing-justification" in starter
    assert "calculation-error" in starter
    assert starter.format_version == 1

    # write_starter_catalog never overwrites existing files
    target = tmp_path / "error-types.md"
    assert write_starter_catalog(target) is True
    target.write_text("custom content", encoding="utf-8")
    assert write_starter_catalog(target) is False
    assert target.read_text(encoding="utf-8") == "custom content"


def test_error_types_duplicate_slug_error() -> None:
    broken = """---
exam: error_types
---

## A
- duplicate-slug: First

## B
- duplicate-slug: Second
"""
    with pytest.raises(FormatException) as exc_info:
        parse_error_types(broken)
    assert any("Duplicate" in e.message for e in exc_info.value.errors)


def test_cli_check_valid_examples() -> None:
    assert main(["check", str(EXAMPLES / "quiz_valid.md")]) == 0
    assert main(["check", str(EXAMPLES / "session_valid.md")]) == 0
    assert main(["check", str(EXAMPLES / "review_valid.md")]) == 0
    assert main(["check", str(EXAMPLES / "error_types_valid.md")]) == 0


def test_cli_check_invalid_and_directory_cross_checks(tmp_path: Path) -> None:
    # Broken quiz (### Soluton)
    assert main(["check", str(EXAMPLES / "quiz_broken_solution.md")]) != 0

    # Non-existent path
    assert main(["check", str(tmp_path / "does-not-exist.md")]) != 0

    # Explicit file without exam frontmatter
    no_fm = tmp_path / "note.md"
    no_fm.write_text("# Just a note\n", encoding="utf-8")
    assert main(["check", str(no_fm)]) != 0

    # Full valid data folder (including cross-check review <-> session <-> catalog)
    data = tmp_path / "MockExams"
    (data / "quizzes").mkdir(parents=True)
    (data / "sessions").mkdir()
    (data / "reviews").mkdir()

    (data / "quizzes" / "web-sec-01.md").write_text(
        (EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data / "sessions" / "2026-12-16_1803_web-sec-01.md").write_text(
        (EXAMPLES / "session_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data / "reviews" / "2026-12-16_1803_web-sec-01.md").write_text(
        (EXAMPLES / "review_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data / "error-types.md").write_text(
        (EXAMPLES / "error_types_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    # Unrelated Markdown file in folder is ignored
    (data / "README.md").write_text("# Notes\n", encoding="utf-8")

    code, ok_lines, error_lines = check_paths([data])
    assert code == 0
    assert error_lines == []
    assert len(ok_lines) == 4

    # Add second quiz with duplicate question ID -> exit code != 0
    (data / "quizzes" / "copy.md").write_text(
        (EXAMPLES / "quiz_valid.md")
        .read_text(encoding="utf-8")
        .replace("quiz_id: web-sec-01", "quiz_id: web-sec-copy-02"),
        encoding="utf-8",
    )
    code_dup, _, error_dup = check_paths([data])
    assert code_dup != 0
    assert any("Duplicate question ID" in line for line in error_dup)
