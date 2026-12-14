"""Tests fuer Fehlertypen-Katalog und CLI-Validator 'lernapp pruefen' (AK-14)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lernapp.__main__ import main, pruefe_pfade
from lernapp.formate.fehlertypen import (
    STARTKATALOG_MD,
    parse_fehlertypen,
    schreibe_startkatalog,
)
from lernapp.formate.gemeinsam import FormatException

BEISPIELE = Path(__file__).parent / "beispiele"


def test_fehlertypen_beispiel_und_startkatalog(tmp_path: Path) -> None:
    katalog = parse_fehlertypen((BEISPIELE / "fehlertypen_gueltig.md").read_text(encoding="utf-8"))
    assert len(katalog) == 11
    assert "fundstelle-fehlt" in katalog
    assert katalog.get("fundstelle-fehlt").kategorie == "Fundstelle"  # type: ignore[union-attr]
    assert katalog.get("unvollstaendig").kategorie == "Form"  # type: ignore[union-attr]

    # Startkatalog selbst muss gueltig sein
    start_katalog = parse_fehlertypen(STARTKATALOG_MD)
    assert len(start_katalog) == 14
    assert "begruendung-fehlt" in start_katalog
    assert "rechenfehler" in start_katalog
    assert start_katalog.format_version == 1

    # schreibe_startkatalog ueberschreibt nie bestehende Dateien (FA-04)
    ziel = tmp_path / "fehlertypen.md"
    assert schreibe_startkatalog(ziel) is True
    ziel.write_text("eigener inhalt", encoding="utf-8")
    assert schreibe_startkatalog(ziel) is False
    assert ziel.read_text(encoding="utf-8") == "eigener inhalt"


def test_fehlertypen_duplikat_fehler() -> None:
    kaputt = """---
lernapp: fehlertypen
---

## A
- doppelt: Erster

## B
- doppelt: Zweiter
"""
    with pytest.raises(FormatException) as exc_info:
        parse_fehlertypen(kaputt)
    assert any("Doppeltes" in f.nachricht for f in exc_info.value.fehler)


def test_ak14_cli_pruefen_gueltige_beispiele() -> None:
    assert main(["pruefen", str(BEISPIELE / "quiz_gueltig.md")]) == 0
    assert main(["pruefen", str(BEISPIELE / "sitzung_gueltig.md")]) == 0
    assert main(["pruefen", str(BEISPIELE / "bewertung_gueltig.md")]) == 0
    assert main(["pruefen", str(BEISPIELE / "fehlertypen_gueltig.md")]) == 0


def test_ak14_cli_pruefen_fehlerhafte_dateien(tmp_path: Path) -> None:
    # Kaputtes Quiz (### Loesung)
    assert main(["pruefen", str(BEISPIELE / "quiz_kaputt_loesung.md")]) != 0

    # Nicht existierender Pfad
    assert main(["pruefen", str(tmp_path / "gibt-es-nicht.md")]) != 0

    # Explizit angegebene Datei ohne lernapp-Frontmatter
    ohne_fm = tmp_path / "notiz.md"
    ohne_fm.write_text("# Nur eine Notiz\n", encoding="utf-8")
    assert main(["pruefen", str(ohne_fm)]) != 0

    # Ordner mit komplett gueltigem Datenbestand (inkl. Cross-Check Bewertung <-> Sitzung <-> Katalog)
    daten = tmp_path / "Lern-App"
    (daten / "quizze").mkdir(parents=True)
    (daten / "sitzungen").mkdir()
    (daten / "bewertungen").mkdir()

    (daten / "quizze" / "dsgvo-erlaubnis-01.md").write_text(
        (BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (daten / "sitzungen" / "2026-12-16_1803_dsgvo-erlaubnis-01.md").write_text(
        (BEISPIELE / "sitzung_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (daten / "bewertungen" / "2026-12-16_1803_dsgvo-erlaubnis-01.md").write_text(
        (BEISPIELE / "bewertung_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (daten / "fehlertypen.md").write_text(
        (BEISPIELE / "fehlertypen_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    # Zusaetzliche Nicht-Lernapp-Datei im Ordner wird ignoriert
    (daten / "README.md").write_text("# Notizen\n", encoding="utf-8")

    code, ok_zeilen, fehler_zeilen = pruefe_pfade([daten])
    assert code == 0
    assert fehler_zeilen == []
    assert len(ok_zeilen) == 4

    # Jetzt zweites Quiz mit doppelter Frage-ID hinzufuegen -> Exit-Code != 0
    (daten / "quizze" / "kopie.md").write_text(
        (BEISPIELE / "quiz_gueltig.md")
        .read_text(encoding="utf-8")
        .replace("quiz_id: dsgvo-erlaubnis-01", "quiz_id: dsgvo-kopie-02"),
        encoding="utf-8",
    )
    code_dup, _, fehler_dup = pruefe_pfade([daten])
    assert code_dup != 0
    assert any("Doppelte Frage-ID" in z for z in fehler_dup)
