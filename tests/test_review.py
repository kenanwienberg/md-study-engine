"""Tests for the fault-tolerant LLM review parser and validator."""

from __future__ import annotations

from pathlib import Path

from mock_exam_server.formats.error_types import parse_error_types
from mock_exam_server.formats.models import Answer, Session
from mock_exam_server.formats.review import parse_review
from mock_exam_server.formats.session import parse_session

EXAMPLES = Path(__file__).parent / "examples"


def test_example_review_against_session_and_catalog() -> None:
    session = parse_session((EXAMPLES / "session_valid.md").read_text(encoding="utf-8"))
    catalog = parse_error_types((EXAMPLES / "error_types_valid.md").read_text(encoding="utf-8"))
    review = parse_review(
        (EXAMPLES / "review_valid.md").read_text(encoding="utf-8"),
        path=EXAMPLES / "review_valid.md",
        session=session,
        catalog=catalog,
    )

    assert review.session_id == "2026-12-16_1803_web-sec-01"
    assert review.reviewed_by == "Claude"
    assert review.date == "2026-12-16"
    assert review.overall_points_text == "2 / 5"
    assert review.overall_md is not None and "Core security intuition" in review.overall_md
    assert review.notices == []

    # MC entry without points is valid (points = None)
    e1 = review.entries["2026-12-16_1803_web-sec-01#001"]
    assert e1.points is None
    assert e1.error_types == ["wrong-reference"]
    assert "HttpOnly" in e1.feedback_md

    # Free-text entry
    e2 = review.entries["2026-12-16_1803_web-sec-01#002"]
    assert e2.points == 2.0
    assert e2.error_types == ["missing-reference", "shallow-analysis"]
    assert e2.unknown_error_types == []
    assert "**Reference missing.**" in e2.feedback_md

    # Recommendations + trailing tags
    assert len(review.recommendations) == 3
    assert review.recommendations[0].tags == ["csrf", "auth"]
    assert review.recommendations[1].tags == ["cookies"]
    assert review.recommendations[2].tags == ["csrf"]
    assert "`csrf`" not in review.recommendations[0].text


def test_fault_tolerant_skips_invalid_entries_and_keeps_valid() -> None:
    session = Session(
        session_id="2026-12-16_1803_test",
        quiz_id="test",
        quiz_title="Test",
        mode="exam",
        status="submitted",
        started_at="2026-12-16T18:03:00+01:00",
        answers=[
            Answer(
                answer_id="2026-12-16_1803_test#001",
                question_id="test-001",
                type="free",
                max_points=4,
                question_copy_md="Question 1",
                answer_text="Answer 1",
            ),
            Answer(
                answer_id="2026-12-16_1803_test#002",
                question_id="test-002",
                type="free",
                max_points=4,
                question_copy_md="Question 2",
                answer_text="Answer 2",
            ),
            Answer(
                answer_id="2026-12-16_1803_test#003",
                question_id="test-003",
                type="free",
                max_points=4,
                question_copy_md="Question 3",
                answer_text="Answer 3",
            ),
        ],
    )

    text = """---
exam: review
format: 1
session_id: 2026-12-16_1803_test
date: 2026-12-16
---

## 2026-12-16_1803_test#999
- points: 2

### Feedback
Unknown answer ID.

## 2026-12-16_1803_test#001
- points: 5

### Feedback
Too many points.

## 2026-12-16_1803_test#002
- error_types: missing-reference

### Feedback
Forgot points.

## 2026-12-16_1803_test#003
- points: 3
- error_types: missing-reference

### Feedback
Valid entry.
"""
    review = parse_review(text, session=session)

    kinds = {n.kind for n in review.notices}
    assert kinds == {"unknown_answer_id", "invalid_points", "missing_points"}
    assert len(review.notices) == 3

    assert list(review.entries.keys()) == ["2026-12-16_1803_test#003"]
    assert review.entries["2026-12-16_1803_test#003"].points == 3.0


def test_fault_tolerant_formatting_and_unknown_error_type() -> None:
    session = Session(
        session_id="2026-12-16_1803_test",
        quiz_id="test",
        quiz_title="Test",
        mode="exam",
        status="submitted",
        started_at="2026-12-16T18:03:00+01:00",
        answers=[
            Answer(
                answer_id="2026-12-16_1803_test#001",
                question_id="test-001",
                type="mc",
                max_points=1,
                question_copy_md="MC",
                selected=["A"],
                correct=["B"],
                result="incorrect",
            ),
            Answer(
                answer_id="2026-12-16_1803_test#002",
                question_id="test-002",
                type="free",
                max_points=4,
                question_copy_md="Free 1",
                answer_text="Text",
            ),
            Answer(
                answer_id="2026-12-16_1803_test#003",
                question_id="test-003",
                type="card",
                max_points=1,
                question_copy_md="Card",
                answer_text="Own words",
            ),
        ],
    )
    catalog = parse_error_types((EXAMPLES / "error_types_valid.md").read_text(encoding="utf-8"))

    text = """---
exam: review
session_id: 2026-12-16_1803_test
date: 2026-12-16
---

## `2026-12-16_1803_test#001`
- **points**: 99
- **error_types**: `wrong-reference`

### Feedback
LLM points for MC are ignored.

## **2026-12-16_1803_test#002**
- **points**: 2,5
- `error_types`: missing-reference, invented-type

### Feedback
Comma decimal and unknown error type.

## 2026-12-16_1803_test#003
- points: 1/1

### Feedback
Flashcard explained accurately in own words.

## Question Corrections
- `test-001`: Option B wording could be clearer.

## Suggested Error Types
- invented-type: Example suggestion for catalog
"""
    review = parse_review(text, session=session, catalog=catalog)

    e1 = review.entries["2026-12-16_1803_test#001"]
    assert e1.points is None
    assert e1.error_types == ["wrong-reference"]

    e2 = review.entries["2026-12-16_1803_test#002"]
    assert e2.points == 2.5
    assert e2.error_types == ["missing-reference", "invented-type"]
    assert e2.unknown_error_types == ["invented-type"]
    assert any(
        n.kind == "unknown_error_type" and "not in catalog" in n.message
        for n in review.notices
    )

    e3 = review.entries["2026-12-16_1803_test#003"]
    assert e3.points == 1.0

    assert len(review.question_corrections) == 1
    assert review.question_corrections[0].question_id == "test-001"
    assert len(review.new_error_types) == 1
    assert review.new_error_types[0].slug == "invented-type"
