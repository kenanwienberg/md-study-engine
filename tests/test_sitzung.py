"""Tests fuer Sitzungs-Parser und -Writer inkl. Round-Trip (AK-13, NFA-10)."""

from __future__ import annotations

from pathlib import Path

from lernapp.formate.modelle import Antwort, GemeldeteFrage, Sitzung
from lernapp.formate.quiz import parse_quiz
from lernapp.formate.sitzung import (
    erstelle_sitzung_aus_quiz,
    parse_sitzung,
    schreibe_sitzung,
)

BEISPIELE = Path(__file__).parent / "beispiele"


def test_ak13_beispiel_sitzung_roundtrip_identische_bytes() -> None:
    pfad = BEISPIELE / "sitzung_gueltig.md"
    original_bytes = pfad.read_bytes()
    original_text = original_bytes.decode("utf-8")

    sitzung = parse_sitzung(original_text, pfad=pfad)
    assert sitzung.sitzung_id == "2026-12-16_1803_dsgvo-erlaubnis-01"
    assert sitzung.status == "abgegeben"
    assert len(sitzung.antworten) == 2
    assert sitzung.antworten[0].gewaehlt == ["A"]
    assert sitzung.antworten[0].richtig == ["D"]
    assert sitzung.antworten[0].ergebnis == "falsch"
    assert sitzung.antworten[1].antwort_text == (
        "berechtigtes Interesse: Diebstahlschutz\n"
        "erforderlich weil kein milderes mittel\n"
        "\n"
        "abwägung: kunden müssen damit rechnen"
    )

    neu_text = schreibe_sitzung(sitzung)
    assert neu_text.encode("utf-8") == original_bytes


def test_ak13_roundtrip_mit_kritischem_freitext_code_zitaten_und_karteikarte() -> None:
    schwieriger_freitext = (
        "## Ueberschrift im Freitext\n"
        "### Unterueberschrift im Freitext\n"
        "\n"
        "> Ein eigenes Zitat mit > am Anfang\n"
        "> > Verschachteltes Zitat\n"
        "\n"
        "```python\n"
        "## Kommentar\n"
        "def pruefe():\n"
        "    return True\n"
        "```\n"
        "\n"
        "Abschlusszeile mit Umlauten: äöüß."
    )

    sitzung = Sitzung(
        sitzung_id="2026-12-16_1900_dsgvo-erlaubnis-01",
        quiz_id="dsgvo-erlaubnis-01",
        quiz_titel="DSGVO: Sonderzeichen & Test",
        modus="klausur",
        status="abgegeben",
        start="2026-12-16T19:00:00+01:00",
        abgabe="2026-12-16T19:22:30+01:00",
        zeit_min=20,
        zeit_ueberschritten_s=150,
        dauer_s=1350,
        app_version="0.1.0",
        format_version=1,
        antworten=[
            Antwort(
                antwort_id="2026-12-16_1900_dsgvo-erlaubnis-01#001",
                frage_id="q-001",
                typ="mc",
                tags=["it-recht", "dsgvo"],
                max_punkte=1,
                gewaehlt=["A", "C"],
                richtig=["A", "C"],
                ergebnis="richtig",
                geraten=True,
                frage_kopie_md="Waehle alle richtigen Aussagen:\n\nA. Eins\nB. Zwei\nC. Drei",
            ),
            Antwort(
                antwort_id="2026-12-16_1900_dsgvo-erlaubnis-01#002",
                frage_id="q-002",
                typ="frei",
                tags=["dsgvo"],
                max_punkte=4,
                fundstelle="Art. 6 Abs. 1 S. 1 lit. f DSGVO",
                frage_kopie_md="Erlaeutere den Aufbau.",
                antwort_text=schwieriger_freitext,
                musterloesung_md="1. Interesse\n2. Erforderlichkeit\n3. Abwaegung",
                bewertungskriterien_md="- 1 P. pro Schritt",
            ),
            Antwort(
                antwort_id="2026-12-16_1900_dsgvo-erlaubnis-01#003",
                frage_id="q-003",
                typ="frei",
                tags=["dsgvo"],
                max_punkte=2,
                frage_kopie_md="Unbeantwortete Frage?",
                antwort_text=None,
                musterloesung_md="Muster",
            ),
            Antwort(
                antwort_id="2026-12-16_1900_dsgvo-erlaubnis-01#004",
                frage_id="q-004",
                typ="karte",
                tags=["art9"],
                max_punkte=1,
                frage_kopie_md="Was gilt fuer Gesundheitsdaten?",
                antwort_text="Grundsaetzliches Verbot nach Art. 9 Abs. 1 DSGVO mit Ausnahmen in Abs. 2.",
                musterloesung_md="Art. 9 DSGVO: Verbot mit Erlaubnisvorbehalt.",
            ),
        ],
        gemeldet=[
            GemeldeteFrage(
                frage_id="q-002",
                grund="unklar",
                kommentar="Zeitraum im Sachverhalt nicht genannt",
            )
        ],
    )

    erster_output = schreibe_sitzung(sitzung)
    assert "format: 1" in erster_output
    assert "zeit_ueberschritten_s: 150" in erster_output
    assert "dauer_s: 1350" in erster_output
    assert "> _(keine Antwort)_" in erster_output
    assert "beantwortete `typ: karte`" in erster_output

    gelesen = parse_sitzung(erster_output)
    assert gelesen.format_version == 1
    assert gelesen.zeit_ueberschritten_s == 150
    assert gelesen.dauer_s == 1350
    assert gelesen.antworten[0].gewaehlt == ["A", "C"]
    assert gelesen.antworten[0].geraten is True
    assert gelesen.antworten[1].antwort_text == schwieriger_freitext
    assert gelesen.antworten[2].antwort_text is None
    assert gelesen.antworten[3].antwort_text == (
        "Grundsaetzliches Verbot nach Art. 9 Abs. 1 DSGVO mit Ausnahmen in Abs. 2."
    )
    assert gelesen.gemeldet == sitzung.gemeldet

    zweiter_output = schreibe_sitzung(gelesen)
    assert zweiter_output.encode("utf-8") == erster_output.encode("utf-8")


def test_erstelle_sitzung_aus_quiz_und_roundtrip() -> None:
    quiz = parse_quiz((BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"))
    sitzung = erstelle_sitzung_aus_quiz(
        quiz=quiz,
        sitzung_id="2026-12-16_2000_dsgvo-erlaubnis-01",
        start="2026-12-16T20:00:00+01:00",
        modus="klausur",
    )

    assert len(sitzung.antworten) == 3
    assert sitzung.antworten[0].richtig == ["D"]
    assert "A. Art. 6 Abs. 1 S. 1 lit. a DSGVO" in sitzung.antworten[0].frage_kopie_md
    assert "D. Art. 6 Abs. 1 S. 1 lit. f DSGVO" in sitzung.antworten[0].frage_kopie_md

    text1 = schreibe_sitzung(sitzung)
    text2 = schreibe_sitzung(parse_sitzung(text1))
    assert text2.encode("utf-8") == text1.encode("utf-8")
