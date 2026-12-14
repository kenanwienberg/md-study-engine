"""Tests for the quiz Markdown parser and validator."""

from __future__ import annotations

from pathlib import Path

import pytest

from mock_exam_server.formats.common import FormatException
from mock_exam_server.formats.quiz import check_quizzes_uniqueness, parse_quiz

EXAMPLES = Path(__file__).parent / "examples"


def test_parse_valid_example_quiz() -> None:
    path = EXAMPLES / "quiz_valid.md"
    quiz = parse_quiz(path.read_text(encoding="utf-8"), path=path)

    assert quiz.quiz_id == "web-sec-01"
    assert quiz.title == "Web Security Basics (Practice 1)"
    assert quiz.tags == ["security", "http"]
    assert quiz.time_min == 20
    assert quiz.source == "[[Web Security - Master Notes]]"
    assert len(quiz.questions) == 3

    q1, q2, q3 = quiz.questions

    assert q1.question_id == "web-sec-01-001"
    assert q1.type == "mc"
    assert q1.title == "Session Cookie Flags"
    assert q1.tags == ["security", "http", "cookies", "xss"]
    assert q1.reference == "OWASP Session Management"
    assert q1.points == 1.0
    assert q1.shuffle is True
    assert len(q1.options) == 4
    assert [o.correct for o in q1.options] == [False, False, False, True]
    assert q1.explanation_md is not None

    assert q2.question_id == "web-sec-01-002"
    assert q2.type == "free"
    assert q2.points == 4.0
    assert q2.tags == ["security", "http", "csrf", "auth"]
    assert q2.solution_md is not None
    assert q2.rubric_md is not None

    assert q3.question_id == "web-sec-01-003"
    assert q3.type == "card"
    assert q3.title is None
    assert q3.tags == ["security", "http", "tls"]
    assert q3.points == 1.0
    assert q3.solution_md is not None


def test_windows_crlf_and_bom() -> None:
    lf_text = (EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8")
    crlf_bom_text = "\ufeff" + lf_text.replace("\n", "\r\n")

    q_lf = parse_quiz(lf_text)
    q_win = parse_quiz(crlf_bom_text)

    assert q_win.quiz_id == q_lf.quiz_id
    assert len(q_win.questions) == len(q_lf.questions)
    for q_w, q_l in zip(q_win.questions, q_lf.questions, strict=True):
        assert q_w.question_id == q_l.question_id
        assert q_w.question_md == q_l.question_md
        assert q_w.options == q_l.options
        assert q_w.solution_md == q_l.solution_md


def test_broken_subsection_typo_reports_file_line_and_question_id() -> None:
    path = EXAMPLES / "quiz_broken_solution.md"
    with pytest.raises(FormatException) as exc_info:
        parse_quiz(path.read_text(encoding="utf-8"), path=path)

    errors = exc_info.value.errors
    typo_errors = [e for e in errors if "Soluton" in e.message]
    assert len(typo_errors) == 1
    err = typo_errors[0]
    assert err.path == path
    assert err.line == 14
    assert err.question_id == "broken-01-001"
    assert str(path) in str(err)
    assert ":14" in str(err)
    assert "broken-01-001" in str(err)


def test_duplicate_question_id_and_quiz_id_across_files() -> None:
    q1_text = """---
exam: quiz
quiz_id: quiz-a
title: Quiz A
---

## shared-question-001
- type: card

### Question
Question A

### Solution
Solution A
"""
    q2_text = """---
exam: quiz
quiz_id: quiz-b
title: Quiz B
---

## shared-question-001
- type: card

### Question
Question B

### Solution
Solution B
"""
    p1 = Path("quizzes/a.md")
    p2 = Path("quizzes/b.md")
    q1 = parse_quiz(q1_text, path=p1)
    q2 = parse_quiz(q2_text, path=p2)

    dups = check_quizzes_uniqueness([q1, q2])
    assert p1 in dups
    assert p2 in dups
    assert any(e.question_id == "shared-question-001" for e in dups[p1])
    assert any(e.question_id == "shared-question-001" for e in dups[p2])

    q3_text = q2_text.replace("quiz-b", "quiz-a").replace("shared-question-001", "other-001")
    p3 = Path("quizzes/c.md")
    q3 = parse_quiz(q3_text, path=p3)
    dups_qid = check_quizzes_uniqueness([q1, q3])
    assert p1 in dups_qid
    assert p3 in dups_qid


def test_fenced_code_blocks_protect_headings() -> None:
    text = """---
exam: quiz
format: 1
quiz_id: code-test-01
title: Markdown & Python Code Blocks
---

## code-test-01-001
- type: free
- points: 2

### Question
Explain the following Markdown and Python snippets:

```markdown
## Not a new question
### Not a subsection
```

~~~python
## Comment with two hashes
### Comment with three hashes
def foo():
    return 42
~~~

### Solution
Code blocks are not interpreted as quiz sections.
"""
    quiz = parse_quiz(text)
    assert len(quiz.questions) == 1
    assert "## Not a new question" in quiz.questions[0].question_md
    assert "### Comment with three hashes" in quiz.questions[0].question_md
    assert quiz.questions[0].solution_md == "Code blocks are not interpreted as quiz sections."


def test_strict_validation_rules() -> None:
    # free without points
    no_points = """---
exam: quiz
quiz_id: test-1
title: Test
---

## test-1-001
- type: free

### Question
Hello?

### Solution
World.
"""
    with pytest.raises(FormatException) as exc1:
        parse_quiz(no_points)
    assert any("points" in e.message for e in exc1.value.errors)

    # shuffle on non-mc
    shuffle_free = """---
exam: quiz
quiz_id: test-2
title: Test
---

## test-2-001
- type: free
- points: 1
- shuffle: no

### Question
Hello?

### Solution
World.
"""
    with pytest.raises(FormatException) as exc2:
        parse_quiz(shuffle_free)
    assert any("shuffle" in e.message for e in exc2.value.errors)

    # MC without correct option
    mc_no_correct = """---
exam: quiz
quiz_id: test-3
title: Test
---

## test-3-001
- type: mc

### Question
Choose:

### Options
- [ ] A
- [ ] B
"""
    with pytest.raises(FormatException) as exc3:
        parse_quiz(mc_no_correct)
    assert any("at least one correct option" in e.message for e in exc3.value.errors)

    # Unsupported format version
    bad_format = """---
exam: quiz
format: 2
quiz_id: test-4
title: Test
---

## test-4-001
- type: card

### Question
A

### Solution
B
"""
    with pytest.raises(FormatException) as exc4:
        parse_quiz(bad_format)
    assert any("format version" in e.message.lower() for e in exc4.value.errors)
