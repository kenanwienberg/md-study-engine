"""Tests fuer den Quiz-Parser (AK-03, AK-10, AK-11, AK-12, Code-Bloecke)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lernapp.formate.gemeinsam import FormatException
from lernapp.formate.quiz import parse_quiz, pruefe_quizze_eindeutigkeit

BEISPIELE = Path(__file__).parent / "beispiele"


def test_ak10_beispiel_quiz_einlesen() -> None:
    pfad = BEISPIELE / "quiz_gueltig.md"
    quiz = parse_quiz(pfad.read_text(encoding="utf-8"), pfad=pfad)

    assert quiz.quiz_id == "dsgvo-erlaubnis-01"
    assert quiz.titel == "DSGVO – Erlaubnisgrundlagen (Übung 1)"
    assert quiz.tags == ["it-recht", "dsgvo"]
    assert quiz.zeit_min == 20
    assert quiz.quelle == "[[IT-Recht Klausur - Masterdoc]]"
    assert len(quiz.fragen) == 3

    f1, f2, f3 = quiz.fragen

    assert f1.frage_id == "dsgvo-erlaubnis-01-001"
    assert f1.typ == "mc"
    assert f1.titel == "Videoüberwachung Ladengeschäft"
    assert f1.tags == ["it-recht", "dsgvo", "art6", "lit-f"]
    assert f1.fundstelle == "Art. 6 Abs. 1 S. 1 lit. f DSGVO"
    assert f1.punkte == 1.0
    assert f1.mischen is True
    assert len(f1.optionen) == 4
    assert [o.richtig for o in f1.optionen] == [False, False, False, True]
    assert f1.erklaerung_md is not None

    assert f2.frage_id == "dsgvo-erlaubnis-01-002"
    assert f2.typ == "frei"
    assert f2.punkte == 4.0
    assert f2.tags == ["it-recht", "dsgvo", "art6", "lit-f", "pruefschema"]
    assert f2.loesung_md is not None
    assert f2.bewertung_md is not None

    assert f3.frage_id == "dsgvo-erlaubnis-01-003"
    assert f3.typ == "karte"
    assert f3.titel is None
    assert f3.tags == ["it-recht", "dsgvo", "art9"]
    assert f3.punkte == 1.0
    assert f3.loesung_md is not None


def test_ak03_windows_crlf_und_bom() -> None:
    lf_text = (BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8")
    crlf_bom_text = "\ufeff" + lf_text.replace("\n", "\r\n")

    q_lf = parse_quiz(lf_text)
    q_win = parse_quiz(crlf_bom_text)

    assert q_win.quiz_id == q_lf.quiz_id
    assert len(q_win.fragen) == len(q_lf.fragen)
    for f_win, f_lf in zip(q_win.fragen, q_lf.fragen, strict=True):
        assert f_win.frage_id == f_lf.frage_id
        assert f_win.frage_md == f_lf.frage_md
        assert f_win.optionen == f_lf.optionen
        assert f_win.loesung_md == f_lf.loesung_md


def test_ak11_tippfehler_loesung_meldet_datei_zeile_und_frage_id() -> None:
    pfad = BEISPIELE / "quiz_kaputt_loesung.md"
    with pytest.raises(FormatException) as exc_info:
        parse_quiz(pfad.read_text(encoding="utf-8"), pfad=pfad)

    fehler = exc_info.value.fehler
    loesung_fehler = [f for f in fehler if "Loesung" in f.nachricht]
    assert len(loesung_fehler) == 1
    f = loesung_fehler[0]
    assert f.pfad == pfad
    assert f.zeile == 14
    assert f.frage_id == "kaputt-01-001"
    assert str(pfad) in str(f)
    assert ":14" in str(f)
    assert "kaputt-01-001" in str(f)


def test_ak12_doppelte_frage_id_und_quiz_id_ueber_zwei_dateien() -> None:
    q1_text = """---
lernapp: quiz
quiz_id: quiz-a
titel: Quiz A
---

## gemeinsame-frage-001
- typ: karte

### Frage
Frage A

### Lösung
Loesung A
"""
    q2_text = """---
lernapp: quiz
quiz_id: quiz-b
titel: Quiz B
---

## gemeinsame-frage-001
- typ: karte

### Frage
Frage B

### Lösung
Loesung B
"""
    p1 = Path("quizze/a.md")
    p2 = Path("quizze/b.md")
    q1 = parse_quiz(q1_text, pfad=p1)
    q2 = parse_quiz(q2_text, pfad=p2)

    duplikate = pruefe_quizze_eindeutigkeit([q1, q2])
    assert p1 in duplikate
    assert p2 in duplikate
    assert any(f.frage_id == "gemeinsame-frage-001" for f in duplikate[p1])
    assert any(f.frage_id == "gemeinsame-frage-001" for f in duplikate[p2])

    # Auch doppelte quiz_id pruefen
    q3_text = q2_text.replace("quiz-b", "quiz-a").replace("gemeinsame-frage-001", "andere-001")
    p3 = Path("quizze/c.md")
    q3 = parse_quiz(q3_text, pfad=p3)
    duplikate_qid = pruefe_quizze_eindeutigkeit([q1, q3])
    assert p1 in duplikate_qid
    assert p3 in duplikate_qid


def test_fenced_code_blocks_schuetzen_ueberschriften() -> None:
    text = """---
lernapp: quiz
format: 1
quiz_id: code-test-01
titel: Markdown & Python Code-Bloecke
---

## code-test-01-001
- typ: frei
- punkte: 2

### Frage
Erklaere folgenden Markdown- und Python-Code:

```markdown
## Keine neue Frage
### Keine Unterueberschrift
```

~~~python
## Kommentar mit zwei Rauten
### Kommentar mit drei Rauten
def foo():
    return 42
~~~

### Lösung
Code-Bloecke werden nicht als Quiz-Abschnitte interpretiert.
"""
    quiz = parse_quiz(text)
    assert len(quiz.fragen) == 1
    assert "## Keine neue Frage" in quiz.fragen[0].frage_md
    assert "### Kommentar mit drei Rauten" in quiz.fragen[0].frage_md
    assert quiz.fragen[0].loesung_md == "Code-Bloecke werden nicht als Quiz-Abschnitte interpretiert."


def test_strenge_validierungsregeln() -> None:
    # frei ohne punkte
    ohne_punkte = """---
lernapp: quiz
quiz_id: test-1
titel: Test
---

## test-1-001
- typ: frei

### Frage
Hallo?

### Lösung
Welt.
"""
    with pytest.raises(FormatException) as exc1:
        parse_quiz(ohne_punkte)
    assert any("punkte" in f.nachricht for f in exc1.value.fehler)

    # mischen bei nicht-mc
    mischen_frei = """---
lernapp: quiz
quiz_id: test-2
titel: Test
---

## test-2-001
- typ: frei
- punkte: 1
- mischen: nein

### Frage
Hallo?

### Lösung
Welt.
"""
    with pytest.raises(FormatException) as exc2:
        parse_quiz(mischen_frei)
    assert any("mischen" in f.nachricht for f in exc2.value.fehler)

    # MC ohne richtige Option
    mc_ohne_richtig = """---
lernapp: quiz
quiz_id: test-3
titel: Test
---

## test-3-001
- typ: mc

### Frage
Waehle:

### Optionen
- [ ] A
- [ ] B
"""
    with pytest.raises(FormatException) as exc3:
        parse_quiz(mc_ohne_richtig)
    assert any("mindestens eine richtige Option" in f.nachricht for f in exc3.value.fehler)

    # Nicht unterstuetzte format-Version
    falsches_format = """---
lernapp: quiz
format: 2
quiz_id: test-4
titel: Test
---

## test-4-001
- typ: karte

### Frage
A

### Lösung
B
"""
    with pytest.raises(FormatException) as exc4:
        parse_quiz(falsches_format)
    assert any("Formatversion" in f.nachricht for f in exc4.value.fehler)
