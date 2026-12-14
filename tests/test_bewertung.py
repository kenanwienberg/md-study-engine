"""Tests fuer den fehlertoleranten Bewertungs-Parser (AK-30, AK-31, AK-32)."""

from __future__ import annotations

from pathlib import Path

from lernapp.formate.bewertung import parse_bewertung
from lernapp.formate.fehlertypen import parse_fehlertypen
from lernapp.formate.modelle import Antwort, Sitzung
from lernapp.formate.sitzung import parse_sitzung

BEISPIELE = Path(__file__).parent / "beispiele"


def test_ak30_beispiel_bewertung_gegen_sitzung_und_katalog() -> None:
    sitzung = parse_sitzung((BEISPIELE / "sitzung_gueltig.md").read_text(encoding="utf-8"))
    katalog = parse_fehlertypen((BEISPIELE / "fehlertypen_gueltig.md").read_text(encoding="utf-8"))
    bewertung = parse_bewertung(
        (BEISPIELE / "bewertung_gueltig.md").read_text(encoding="utf-8"),
        pfad=BEISPIELE / "bewertung_gueltig.md",
        sitzung=sitzung,
        katalog=katalog,
    )

    assert bewertung.sitzung_id == "2026-12-16_1803_dsgvo-erlaubnis-01"
    assert bewertung.bewertet_von == "Claude"
    assert bewertung.datum == "2026-12-16"
    assert bewertung.gesamt_punkte_text == "2 / 5"
    assert bewertung.gesamt_md is not None and "Prüfungsschritte bekannt" in bewertung.gesamt_md
    assert bewertung.meldungen == []

    # MC-Eintrag ohne punkte ist gueltig (punkte = None)
    e1 = bewertung.eintraege["2026-12-16_1803_dsgvo-erlaubnis-01#001"]
    assert e1.punkte is None
    assert e1.fehlertypen == ["falsche-norm"]
    assert "Einwilligung scheitert" in e1.feedback_md

    # Freitext-Eintrag
    e2 = bewertung.eintraege["2026-12-16_1803_dsgvo-erlaubnis-01#002"]
    assert e2.punkte == 2.0
    assert e2.fehlertypen == ["fundstelle-fehlt", "abwaegung-oberflaechlich"]
    assert e2.unbekannte_fehlertypen == []
    assert "**Fundstelle fehlt.**" in e2.feedback_md

    # Empfehlungen + Tags
    assert len(bewertung.empfehlungen) == 3
    assert bewertung.empfehlungen[0].tags == ["lit-f", "pruefschema"]
    assert bewertung.empfehlungen[1].tags == ["art6"]
    assert bewertung.empfehlungen[2].tags == ["lit-f"]
    assert "`lit-f`" not in bewertung.empfehlungen[0].text


def test_ak31_drei_fehlerhafte_eintraege_und_ein_gueltiger() -> None:
    sitzung = Sitzung(
        sitzung_id="2026-12-16_1803_test",
        quiz_id="test",
        quiz_titel="Test",
        modus="klausur",
        status="abgegeben",
        start="2026-12-16T18:03:00+01:00",
        antworten=[
            Antwort(
                antwort_id="2026-12-16_1803_test#001",
                frage_id="test-001",
                typ="frei",
                max_punkte=4,
                frage_kopie_md="Frage 1",
                antwort_text="Antwort 1",
            ),
            Antwort(
                antwort_id="2026-12-16_1803_test#002",
                frage_id="test-002",
                typ="frei",
                max_punkte=4,
                frage_kopie_md="Frage 2",
                antwort_text="Antwort 2",
            ),
            Antwort(
                antwort_id="2026-12-16_1803_test#003",
                frage_id="test-003",
                typ="frei",
                max_punkte=4,
                frage_kopie_md="Frage 3",
                antwort_text="Antwort 3",
            ),
        ],
    )

    text = """---
lernapp: bewertung
format: 1
sitzung_id: 2026-12-16_1803_test
datum: 2026-12-16
---

## 2026-12-16_1803_test#999
- punkte: 2

### Feedback
Unbekannte Antwort-ID.

## 2026-12-16_1803_test#001
- punkte: 5

### Feedback
Zu viele Punkte.

## 2026-12-16_1803_test#002
- fehlertypen: fundstelle-fehlt

### Feedback
Punkte vergessen.

## 2026-12-16_1803_test#003
- punkte: 3
- fehlertypen: fundstelle-fehlt

### Feedback
Gueltiger Eintrag.
"""
    bewertung = parse_bewertung(text, sitzung=sitzung)

    arten = {m.art for m in bewertung.meldungen}
    assert arten == {"unbekannte_antwort_id", "punkte_ungueltig", "punkte_fehlen"}
    assert len(bewertung.meldungen) == 3

    # Gueltiger Eintrag wurde uebernommen, ungueltige uebersprungen
    assert list(bewertung.eintraege.keys()) == ["2026-12-16_1803_test#003"]
    assert bewertung.eintraege["2026-12-16_1803_test#003"].punkte == 3.0


def test_ak32_fehlertolerante_schreibweisen_und_unbekannter_fehlertyp() -> None:
    sitzung = Sitzung(
        sitzung_id="2026-12-16_1803_test",
        quiz_id="test",
        quiz_titel="Test",
        modus="klausur",
        status="abgegeben",
        start="2026-12-16T18:03:00+01:00",
        antworten=[
            Antwort(
                antwort_id="2026-12-16_1803_test#001",
                frage_id="test-001",
                typ="mc",
                max_punkte=1,
                frage_kopie_md="MC",
                gewaehlt=["A"],
                richtig=["B"],
                ergebnis="falsch",
            ),
            Antwort(
                antwort_id="2026-12-16_1803_test#002",
                frage_id="test-002",
                typ="frei",
                max_punkte=4,
                frage_kopie_md="Frei 1",
                antwort_text="Text",
            ),
            Antwort(
                antwort_id="2026-12-16_1803_test#003",
                frage_id="test-003",
                typ="karte",
                max_punkte=1,
                frage_kopie_md="Karte",
                antwort_text="Eigene Worte",
            ),
        ],
    )
    katalog = parse_fehlertypen((BEISPIELE / "fehlertypen_gueltig.md").read_text(encoding="utf-8"))

    text = """---
lernapp: bewertung
sitzung_id: 2026-12-16_1803_test
datum: 2026-12-16
---

## `2026-12-16_1803_test#001`
- **punkte**: 99
- **fehlertypen**: `falsche-norm`

### Feedback
MC-Punkte von Claude werden ignoriert.

## **2026-12-16_1803_test#002**
- **punkte**: 2,5
- `fehlertypen`: fundstelle-fehlt, erfundener-typ

### Feedback
Komma-Zahl und unbekannter Fehlertyp.

## 2026-12-16_1803_test#003
- punkte: 1/1

### Feedback
Karteikarte in eigenen Worten korrekt erklaert.

## Fragenkorrekturen
- `test-001`: Option B sollte klarer formuliert sein.

## Neue Fehlertypen
- erfundener-typ: Beispielvorschlag fuer Katalog
"""
    bewertung = parse_bewertung(text, sitzung=sitzung, katalog=katalog)

    # MC: Claudes Punkte (99) ignoriert -> None, kein Fehler
    e1 = bewertung.eintraege["2026-12-16_1803_test#001"]
    assert e1.punkte is None
    assert e1.fehlertypen == ["falsche-norm"]

    # Frei: 2,5 gelesen; unbekannter Fehlertyp uebernommen aber markiert
    e2 = bewertung.eintraege["2026-12-16_1803_test#002"]
    assert e2.punkte == 2.5
    assert e2.fehlertypen == ["fundstelle-fehlt", "erfundener-typ"]
    assert e2.unbekannte_fehlertypen == ["erfundener-typ"]
    assert any(
        m.art == "unbekannter_fehlertyp" and "nicht im Katalog" in m.nachricht
        for m in bewertung.meldungen
    )

    # Karte mit 1/1
    e3 = bewertung.eintraege["2026-12-16_1803_test#003"]
    assert e3.punkte == 1.0

    # Fragenkorrekturen & Neue Fehlertypen
    assert len(bewertung.fragenkorrekturen) == 1
    assert bewertung.fragenkorrekturen[0].frage_id == "test-001"
    assert len(bewertung.neue_fehlertypen) == 1
    assert bewertung.neue_fehlertypen[0].kuerzel == "erfundener-typ"
