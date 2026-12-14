"""Tests for config, storage, conflict protection, analytics, and legacy compatibility."""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

from mock_exam_server.__main__ import check_paths
from mock_exam_server.analytics import compute_analytics, write_analytics_md
from mock_exam_server.config import Config, initialize_data_dir, load_config, save_config
from mock_exam_server.formats.quiz import parse_quiz
from mock_exam_server.formats.session import create_session_from_quiz, parse_session
from mock_exam_server.storage import Storage

EXAMPLES = Path(__file__).parent / "examples"


def test_config_paths_with_spaces_and_unicode(tmp_path: Path) -> None:
    data_dir = tmp_path / "01 - Study (University)" / "Term 3 Practice" / "Mock Exams"
    cfg_path = tmp_path / "config" / "config.toml"

    save_config(Config(data_dir=data_dir, port=8766, timezone="UTC"), cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.data_dir == data_dir
    assert loaded.port == 8766
    assert loaded.timezone == "UTC"

    initialize_data_dir(data_dir)
    assert (data_dir / "quizzes").is_dir()
    assert (data_dir / "sessions").is_dir()
    assert (data_dir / "reviews").is_dir()
    assert (data_dir / "error-types.md").is_file()
    assert (data_dir / "FORMAT.md").is_file()


def test_external_modification_detected_and_never_overwritten(tmp_path: Path) -> None:
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    storage = Storage(data, cache_dir=cache)
    storage.initialize()

    quiz = parse_quiz((EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"))
    session = create_session_from_quiz(
        quiz,
        session_id="2026-12-16_1803_web-sec-01",
        started_at="2026-12-16T18:03:00+01:00",
    )
    res1 = storage.save_session_file(session, is_new=True)
    assert res1.conflict is False
    original_path = res1.path

    # Simulate external edit (e.g. in Obsidian)
    external_content = original_path.read_text(encoding="utf-8") + "\n<!-- externally edited -->\n"
    original_path.write_text(external_content, encoding="utf-8")

    # App saves again -> must NOT overwrite original file
    session.answers[1].answer_text = "New answer from browser"
    res2 = storage.save_session_file(session, is_new=False)

    assert res2.conflict is True
    assert res2.warning is not None
    assert res2.path != original_path
    assert res2.path.is_file()
    assert "-conflict-1" in res2.path.name
    assert original_path.read_text(encoding="utf-8") == external_content

    reloaded = parse_session(res2.path.read_text(encoding="utf-8"))
    assert reloaded.answers[1].answer_text == "New answer from browser"


def test_local_draft_restored_after_restart(tmp_path: Path) -> None:
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    storage = Storage(data, cache_dir=cache)
    storage.initialize()

    quiz = parse_quiz((EXAMPLES / "quiz_valid.md").read_text(encoding="utf-8"))
    session = create_session_from_quiz(
        quiz,
        session_id="2026-12-16_1810_web-sec-01",
        started_at="2026-12-16T18:10:00+01:00",
    )
    storage.save_session_file(session, is_new=True)

    time.sleep(0.02)
    session.answers[1].answer_text = "Cached only in local draft"
    storage.save_draft_local(session)

    # Simulate restart with fresh Storage instance
    storage2 = Storage(data, cache_dir=cache)
    dataset = storage2.load_all()
    assert "2026-12-16_1810_web-sec-01" in dataset.restored_drafts
    assert (
        dataset.sessions["2026-12-16_1810_web-sec-01"].answers[1].answer_text
        == "Cached only in local draft"
    )


def test_analytics_across_two_sessions_and_unchanged_mtime(tmp_path: Path) -> None:
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    storage = Storage(data, cache_dir=cache)
    storage.initialize()

    s1_text = (EXAMPLES / "session_valid.md").read_text(encoding="utf-8")
    r1_text = (EXAMPLES / "review_valid.md").read_text(encoding="utf-8")

    s2_text = (
        s1_text.replace("2026-12-16_1803_web-sec-01", "2026-12-17_1000_web-sec-01")
        .replace("2026-12-16T18:03:12+01:00", "2026-12-17T10:00:00+01:00")
        .replace("2026-12-16T18:21:40+01:00", "2026-12-17T10:15:00+01:00")
    )
    r2_text = (
        r1_text.replace("2026-12-16_1803_web-sec-01", "2026-12-17_1000_web-sec-01")
        .replace("date: 2026-12-16", "date: 2026-12-17")
    )

    (data / "sessions" / "2026-12-16_1803_web-sec-01.md").write_text(s1_text, encoding="utf-8")
    (data / "sessions" / "2026-12-17_1000_web-sec-01.md").write_text(s2_text, encoding="utf-8")
    (data / "reviews" / "2026-12-16_1803_web-sec-01.md").write_text(r1_text, encoding="utf-8")
    (data / "reviews" / "2026-12-17_1000_web-sec-01.md").write_text(r2_text, encoding="utf-8")

    dataset = storage.load_all()
    analytics = compute_analytics(dataset, today=dt.date(2026, 12, 18))

    assert analytics.total_sessions == 2
    assert analytics.reviewed_count == 2
    assert analytics.unreviewed_count == 0

    et_map = {et.slug: et for et in analytics.error_types}
    assert et_map["missing-reference"].total_count == 2
    assert et_map["wrong-reference"].total_count == 2
    assert et_map["shallow-analysis"].total_count == 2

    # Tags with >= 3 answers: security, http, cookies, xss have 2 or 4?
    # session_valid has #001 (security, http, cookies, xss) and #002 (security, http, csrf, auth)
    # Across 2 sessions: security=4, http=4; cookies/xss/csrf/auth each have 2 -> only security & http qualify!
    topic_names = {t.tag for t in analytics.topics}
    assert {"security", "http"}.issubset(topic_names)
    assert "csrf" not in topic_names

    assert len(analytics.open_recommendations) == 6
    assert any(
        q.question_id == "web-sec-01-001" and q.miss_count == 2
        for q in analytics.repeated_missed_questions
    )

    md1 = write_analytics_md(analytics)
    assert "## 2. Error Types" in md1
    assert "`missing-reference`" in md1
    assert "`security`" in md1
    assert "`csrf`" not in md1.split("## 3. Weakest Topics")[1].split("## 4.")[0]

    assert storage.write_analytics_if_changed(md1) is True
    analytics_path = data / "analytics.md"
    old_mtime = analytics_path.stat().st_mtime_ns
    old_bytes = analytics_path.read_bytes()

    time.sleep(0.02)
    analytics2 = compute_analytics(storage.load_all(), today=dt.date(2026, 12, 18))
    md2 = write_analytics_md(analytics2)
    assert storage.write_analytics_if_changed(md2) is False
    assert analytics_path.stat().st_mtime_ns == old_mtime
    assert analytics_path.read_bytes() == old_bytes


def test_legacy_german_vault_backward_compatibility(tmp_path: Path) -> None:
    """Verify legacy German folders/frontmatter/sections still load and validate cleanly."""
    data = tmp_path / "legacy-vault"
    (data / "quizze").mkdir(parents=True)
    (data / "sitzungen").mkdir()
    (data / "bewertungen").mkdir()

    (data / "fehlertypen.md").write_text(
        """---
lernapp: fehlertypen
format: 1
---

# Fehlertypen

## Inhalt
- begruendung-fehlt: Behauptung ohne Begründung
""",
        encoding="utf-8",
    )

    (data / "quizze" / "dsgvo-01.md").write_text(
        """---
lernapp: quiz
format: 1
quiz_id: dsgvo-01
titel: DSGVO Grundlagen
tags: [it-recht]
zeit_min: 10
---

## dsgvo-01-001
- typ: mc
- tags: art6

### Frage
Welche Norm passt?

### Optionen
- [ ] Art. 5
- [x] Art. 6

### Erklärung
Art. 6 regelt die Rechtmäßigkeit.

## dsgvo-01-002
- typ: frei
- punkte: 2

### Frage
Erläutere Art. 6 Abs. 1 lit. f.

### Lösung
Berechtigtes Interesse.

### Bewertung
- 2 P. gesamt
""",
        encoding="utf-8",
    )

    (data / "sitzungen" / "2026-12-16_1800_dsgvo-01.md").write_text(
        """---
lernapp: sitzung
format: 1
sitzung_id: 2026-12-16_1800_dsgvo-01
quiz_id: dsgvo-01
quiz_titel: DSGVO Grundlagen
modus: klausur
status: abgegeben
start: 2026-12-16T18:00:00+01:00
abgabe: 2026-12-16T18:05:00+01:00
---

## 2026-12-16_1800_dsgvo-01#001
- frage_id: dsgvo-01-001
- typ: mc
- max_punkte: 1
- gewaehlt: B
- richtig: B
- ergebnis: richtig

### Frage
Welche Norm passt?

A. Art. 5
B. Art. 6

## 2026-12-16_1800_dsgvo-01#002
- frage_id: dsgvo-01-002
- typ: frei
- max_punkte: 2

### Frage
Erläutere Art. 6 Abs. 1 lit. f.

### Antwort
> Berechtigtes Interesse

### Musterlösung
Berechtigtes Interesse.
""",
        encoding="utf-8",
    )

    (data / "bewertungen" / "2026-12-16_1800_dsgvo-01.md").write_text(
        """---
lernapp: bewertung
format: 1
sitzung_id: 2026-12-16_1800_dsgvo-01
datum: 2026-12-16
---

## 2026-12-16_1800_dsgvo-01#002
- punkte: 1
- fehlertypen: begruendung-fehlt

### Feedback
Zu knapp.
""",
        encoding="utf-8",
    )

    code, ok_lines, error_lines = check_paths([data])
    assert code == 0
    assert error_lines == []
    assert len(ok_lines) == 4

    storage = Storage(data, cache_dir=tmp_path / "cache")
    dataset = storage.load_all()
    assert "dsgvo-01" in dataset.quizzes
    assert dataset.quizzes["dsgvo-01"].title == "DSGVO Grundlagen"
    assert "2026-12-16_1800_dsgvo-01" in dataset.sessions
    assert "2026-12-16_1800_dsgvo-01" in dataset.reviews
    assert "begruendung-fehlt" in dataset.catalog
    # Legacy layout does not create duplicate English directories
    assert not (data / "quizzes").exists()
