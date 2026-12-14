"""End-to-end tests for the FastAPI web application."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mock_exam_server.formats.session import parse_session
from mock_exam_server.web.app import create_app

EXAMPLES = Path(__file__).parent / "examples"

MULTI_QUIZ = """---
exam: quiz
format: 1
quiz_id: multi-test
title: Multi-Select & Flashcards
tags: [security, http]
time_min: 10
---

## multi-test-001 – Two Correct Options
- type: mc
- tags: cookies

### Question
Which two statements are true?

### Options
- [x] First true statement
- [ ] False statement
- [x] Second true statement

### Explanation
A and C are correct.

## multi-test-002 – Flashcard in Own Words
- type: card
- tags: tls

### Question
Explain Perfect Forward Secrecy (PFS) in your own words.

### Solution
Compromising the long-term private key does not reveal past TLS traffic because ephemeral keys (ECDHE) are used.
"""


def _create_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    cfg_path = tmp_path / "config.toml"
    cache_path = tmp_path / "cache"
    data_path = tmp_path / "01 - Study" / "MockExams"
    app = create_app(config_path=cfg_path, cache_dir=cache_path)
    client = TestClient(app)

    # First request redirects to /setup
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"

    # Complete setup
    resp_setup = client.post(
        "/setup",
        data={"data_dir": str(data_path), "port": "8765", "timezone": "local"},
        follow_redirects=False,
    )
    assert resp_setup.status_code == 303
    return client, data_path, cache_path


def test_e2e_exam_submit_multi_select_review_and_read_only(tmp_path: Path) -> None:
    client, data, _ = _create_client(tmp_path)
    (data / "quizzes" / "multi-test.md").write_text(MULTI_QUIZ, encoding="utf-8")
    (data / "quizzes" / "web-sec-01.md").write_text(
        (EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )

    # Home page lists both quizzes
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "Multi-Select &amp; Flashcards" in r_home.text
    assert "Web Security Basics" in r_home.text

    # Start exam
    r_start = client.post("/quiz/multi-test/start", follow_redirects=False)
    assert r_start.status_code == 303
    session_url = r_start.headers["location"]
    session_id = session_url.rsplit("/", 1)[-1]

    # Exam page renders all questions, timer, and NEVER leaks solution before submit
    r_exam = client.get(session_url)
    assert r_exam.status_code == 200
    assert "Multiple answers correct" in r_exam.text
    assert "Time limit: 10 min" in r_exam.text
    assert "Compromising the long-term private key" not in r_exam.text
    assert "A and C are correct." not in r_exam.text

    # Save to folder and verify normalized MC order (A, C)
    payload = {
        "answers": [
            {
                "answer_id": f"{session_id}#001",
                "selected": ["C", "A"],  # intentionally unsorted -> server sorts to A, C
                "guessed": False,
            },
            {
                "answer_id": f"{session_id}#002",
                "answer_text": "PFS uses ephemeral ECDHE keys so past sessions remain secret.",
                "reported_reason": "unclear",
                "reported_comment": "Could include an example",
            },
        ],
        "duration_s": 125,
        "overtime_s": 0,
    }
    r_save = client.post(f"/api/session/{session_id}/save", json=payload)
    assert r_save.status_code == 200
    assert r_save.json()["ok"] is True

    session_path = data / "sessions" / f"{session_id}.md"
    assert session_path.is_file()
    parsed = parse_session(session_path.read_text(encoding="utf-8"))
    assert parsed.answers[0].selected == ["A", "C"]
    assert parsed.answers[1].answer_text == "PFS uses ephemeral ECDHE keys so past sessions remain secret."
    assert len(parsed.reported) == 1

    # Submit -> exact multi-select match = correct
    r_submit = client.post(f"/api/session/{session_id}/submit", json=payload)
    assert r_submit.status_code == 200
    assert r_submit.json()["redirect"] == session_url

    # Submitted session is read-only
    assert client.post(f"/api/session/{session_id}/draft", json=payload).status_code == 409
    assert client.post(f"/api/session/{session_id}/save", json=payload).status_code == 409
    assert client.post(f"/api/session/{session_id}/submit", json=payload).status_code == 409

    # Result page displays MC score, reference solution, and LLM review prompt
    r_res = client.get(session_url)
    assert r_res.status_code == 200
    assert "1 / 1 correct" in r_res.text
    assert "Compromising the long-term private key" in r_res.text
    assert f"sessions/{session_id}.md" in r_res.text

    # Write LLM review with XSS payload -> reload -> verify sanitization & reload
    review_path = data / "reviews" / f"{session_id}.md"
    review_path.write_text(
        f"""---
exam: review
format: 1
session_id: {session_id}
reviewed_by: Claude
date: 2026-12-16
---

## {session_id}#002
- points: 0,5
- error_types: imprecise-reference

### Feedback
Good concise summary! <script>alert("xss")</script><img src=x onerror="alert(2)">

## Recommendations
1. Mention Diffie-Hellman key agreement explicitly. `tls`
""",
        encoding="utf-8",
    )

    client.post("/reload", follow_redirects=False)
    r_rev = client.get(session_url)
    assert r_rev.status_code == 200
    assert "0.5 / 1 pts" in r_rev.text
    assert "imprecise-reference" in r_rev.text
    assert "Good concise summary!" in r_rev.text
    assert "<script>" not in r_rev.text
    assert "onerror=" not in r_rev.text

    # Update review to 1 point -> reload reflects updated score
    review_path.write_text(
        review_path.read_text(encoding="utf-8").replace("- points: 0,5", "- points: 1"),
        encoding="utf-8",
    )
    client.post("/reload", follow_redirects=False)
    r_rev2 = client.get(session_url)
    assert "1 / 1 pts" in r_rev2.text
    assert "0.5 / 1 pts" not in r_rev2.text

    # Analytics page works & analytics.md generated
    r_analytics = client.get("/analytics")
    assert r_analytics.status_code == 200
    assert "imprecise-reference" in r_analytics.text
    assert (data / "analytics.md").is_file()


def test_custom_exam_builder(tmp_path: Path) -> None:
    client, data, _ = _create_client(tmp_path)
    (data / "quizzes" / "web-sec-01.md").write_text(
        (EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data / "quizzes" / "multi-test.md").write_text(MULTI_QUIZ, encoding="utf-8")

    # Select only flashcards with tag 'tls' from across the pool
    resp = client.post(
        "/custom/start",
        data={
            "types": ["card"],
            "tags": ["tls"],
            "count": "5",
            "time_min": "12",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    url = resp.headers["location"]
    assert "_custom" in url

    r_exam = client.get(url)
    assert r_exam.status_code == 200
    assert "Time limit: 12 min" in r_exam.text
    assert "Question 1" in r_exam.text
    assert "Question 2" in r_exam.text
    assert "Question 3" not in r_exam.text


def test_subject_subfolder_filter(tmp_path: Path) -> None:
    client, data, _ = _create_client(tmp_path)
    (data / "quizzes" / "term-3" / "networking").mkdir(parents=True)
    (data / "quizzes" / "term-3" / "security").mkdir(parents=True)

    (data / "quizzes" / "term-3" / "networking" / "web.md").write_text(
        (EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (data / "quizzes" / "term-3" / "security" / "multi.md").write_text(
        MULTI_QUIZ, encoding="utf-8"
    )

    r_all = client.get("/")
    assert "term-3/networking" in r_all.text
    assert "term-3/security" in r_all.text

    r_filtered = client.get("/?folder=term-3/security")
    assert "Multi-Select &amp; Flashcards" in r_filtered.text
    assert "Web Security Basics" not in r_filtered.text
