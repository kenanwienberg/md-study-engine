"""Tests for session parser and writer including byte-identical round-trip."""

from __future__ import annotations

from pathlib import Path

from mock_exam_server.formats.models import Answer, ReportedQuestion, Session
from mock_exam_server.formats.quiz import parse_quiz
from mock_exam_server.formats.session import (
    create_session_from_quiz,
    parse_session,
    write_session,
)

EXAMPLES = Path(__file__).parent / "examples"


def test_example_session_roundtrip_identical_bytes() -> None:
    path = EXAMPLES / "session_valid.md"
    original_bytes = path.read_bytes()
    original_text = original_bytes.decode("utf-8")

    session = parse_session(original_text, path=path)
    assert session.session_id == "2026-12-16_1803_web-sec-01"
    assert session.status == "submitted"
    assert len(session.answers) == 2
    assert session.answers[0].selected == ["A"]
    assert session.answers[0].correct == ["D"]
    assert session.answers[0].result == "incorrect"
    assert session.answers[1].answer_text == (
        "unpredictable token per session\n"
        "validated on POST requests\n"
        "\n"
        "attacker cannot read it from another origin"
    )

    rewritten_text = write_session(session)
    assert rewritten_text.encode("utf-8") == original_bytes


def test_roundtrip_with_complex_freetext_code_quotes_and_flashcard() -> None:
    tricky_freetext = (
        "## Heading inside free-text\n"
        "### Subsection inside free-text\n"
        "\n"
        "> A user blockquote starting with >\n"
        "> > Nested blockquote\n"
        "\n"
        "```python\n"
        "## Comment\n"
        "def verify():\n"
        "    return True\n"
        "```\n"
        "\n"
        "Closing line with special characters: äöüß €."
    )

    session = Session(
        session_id="2026-12-16_1900_web-sec-01",
        quiz_id="web-sec-01",
        quiz_title="Web Security: Special Chars & Test",
        mode="exam",
        status="submitted",
        started_at="2026-12-16T19:00:00+01:00",
        submitted_at="2026-12-16T19:22:30+01:00",
        time_min=20,
        overtime_s=150,
        duration_s=1350,
        app_version="0.1.0",
        format_version=1,
        answers=[
            Answer(
                answer_id="2026-12-16_1900_web-sec-01#001",
                question_id="q-001",
                type="mc",
                tags=["security", "http"],
                max_points=1,
                selected=["A", "C"],
                correct=["A", "C"],
                result="correct",
                guessed=True,
                question_copy_md="Select all true statements:\n\nA. One\nB. Two\nC. Three",
            ),
            Answer(
                answer_id="2026-12-16_1900_web-sec-01#002",
                question_id="q-002",
                type="free",
                tags=["csrf"],
                max_points=4,
                reference="OWASP CSRF",
                question_copy_md="Explain the workflow.",
                answer_text=tricky_freetext,
                solution_md="1. Generate\n2. Bind\n3. Validate",
                rubric_md="- 1 pt per step",
            ),
            Answer(
                answer_id="2026-12-16_1900_web-sec-01#003",
                question_id="q-003",
                type="free",
                tags=["csrf"],
                max_points=2,
                question_copy_md="Unanswered question?",
                answer_text=None,
                solution_md="Reference",
            ),
            Answer(
                answer_id="2026-12-16_1900_web-sec-01#004",
                question_id="q-004",
                type="card",
                tags=["tls"],
                max_points=1,
                question_copy_md="What does PFS guarantee?",
                answer_text="Past traffic stays safe if the long-term key leaks because of ECDHE.",
                solution_md="Ephemeral key exchange prevents retrospective decryption.",
            ),
        ],
        reported=[
            ReportedQuestion(
                question_id="q-002",
                reason="unclear",
                comment="Time window not specified in prompt",
            )
        ],
    )

    first_output = write_session(session)
    assert "format: 1" in first_output
    assert "overtime_s: 150" in first_output
    assert "duration_s: 1350" in first_output
    assert "> _(no answer)_" in first_output
    assert "answered `type: card`" in first_output

    parsed = parse_session(first_output)
    assert parsed.format_version == 1
    assert parsed.overtime_s == 150
    assert parsed.duration_s == 1350
    assert parsed.answers[0].selected == ["A", "C"]
    assert parsed.answers[0].guessed is True
    assert parsed.answers[1].answer_text == tricky_freetext
    assert parsed.answers[2].answer_text is None
    assert parsed.answers[3].answer_text == (
        "Past traffic stays safe if the long-term key leaks because of ECDHE."
    )
    assert parsed.reported == session.reported

    second_output = write_session(parsed)
    assert second_output.encode("utf-8") == first_output.encode("utf-8")


def test_create_session_from_quiz_and_roundtrip() -> None:
    quiz = parse_quiz((EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"))
    session = create_session_from_quiz(
        quiz=quiz,
        session_id="2026-12-16_2000_web-sec-01",
        started_at="2026-12-16T20:00:00+01:00",
        mode="exam",
    )

    assert len(session.answers) == 3
    assert session.answers[0].correct == ["D"]
    assert "A. `Secure` (HTTPS transport only)" in session.answers[0].question_copy_md
    assert "D. `HttpOnly` (blocks script access)" in session.answers[0].question_copy_md

    text1 = write_session(session)
    text2 = write_session(parse_session(text1))
    assert text2.encode("utf-8") == text1.encode("utf-8")
