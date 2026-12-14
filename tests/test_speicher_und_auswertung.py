"""Tests fuer Config, Speicher, Konfliktpruefung und Auswertung (AK-04, AK-25, AK-34, AK-35)."""

from __future__ import annotations

import datetime as dt
import os
import time
from pathlib import Path

from lernapp.auswertung import berechne_auswertung, schreibe_auswertung_md
from lernapp.config import Config, initialisiere_datenordner, lade_config, speichere_config
from lernapp.formate.quiz import parse_quiz
from lernapp.formate.sitzung import erstelle_sitzung_aus_quiz, parse_sitzung
from lernapp.speicher import Speicher

BEISPIELE = Path(__file__).parent / "beispiele"


def test_ak04_pfad_mit_leerzeichen_und_umlauten(tmp_path: Path) -> None:
    datenordner = tmp_path / "01 - Studium (DHBW)" / "3. Semester Übung" / "Lern-App"
    cfg_pfad = tmp_path / "konfig" / "config.toml"

    speichere_config(Config(datenordner=datenordner, port=8766, zeitzone="Europe/Berlin"), cfg_pfad)
    geladen = lade_config(cfg_pfad)
    assert geladen.datenordner == datenordner
    assert geladen.port == 8766

    initialisiere_datenordner(datenordner)
    assert (datenordner / "quizze").is_dir()
    assert (datenordner / "sitzungen").is_dir()
    assert (datenordner / "bewertungen").is_dir()
    assert (datenordner / "fehlertypen.md").is_file()
    assert (datenordner / "FORMAT.md").is_file()


def test_ak25_externe_aenderung_erkannt_und_nicht_ueberschrieben(tmp_path: Path) -> None:
    daten = tmp_path / "daten"
    cache = tmp_path / "cache"
    speicher = Speicher(daten, cache_ordner=cache)
    speicher.initialisiere()

    quiz = parse_quiz((BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"))
    sitzung = erstelle_sitzung_aus_quiz(
        quiz,
        sitzung_id="2026-12-16_1803_dsgvo-erlaubnis-01",
        start="2026-12-16T18:03:00+01:00",
    )
    erg1 = speicher.speichere_sitzung_drive(sitzung, neu=True)
    assert erg1.konflikt is False
    original_pfad = erg1.pfad

    # Externe Aenderung simulieren (z. B. in Obsidian)
    externer_inhalt = original_pfad.read_text(encoding="utf-8") + "\n<!-- extern editiert -->\n"
    original_pfad.write_text(externer_inhalt, encoding="utf-8")

    # Jetzt speichert die App erneut -> darf Original NICHT ueberschreiben!
    sitzung.antworten[1].antwort_text = "Neue Antwort aus dem Browser"
    erg2 = speicher.speichere_sitzung_drive(sitzung, neu=False)

    assert erg2.konflikt is True
    assert erg2.warnung is not None
    assert erg2.pfad != original_pfad
    assert erg2.pfad.is_file()
    assert "-konflikt-1" in erg2.pfad.name
    # Originaldatei blieb 100 % unberuehrt
    assert original_pfad.read_text(encoding="utf-8") == externer_inhalt
    # Neue Datei enthaelt die Browser-Antwort
    neu_gelesen = parse_sitzung(erg2.pfad.read_text(encoding="utf-8"))
    assert neu_gelesen.antworten[1].antwort_text == "Neue Antwort aus dem Browser"


def test_lokaler_entwurf_wird_nach_neustart_wiederhergestellt(tmp_path: Path) -> None:
    daten = tmp_path / "daten"
    cache = tmp_path / "cache"
    speicher = Speicher(daten, cache_ordner=cache)
    speicher.initialisiere()

    quiz = parse_quiz((BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"))
    sitzung = erstelle_sitzung_aus_quiz(
        quiz,
        sitzung_id="2026-12-16_1810_dsgvo-erlaubnis-01",
        start="2026-12-16T18:10:00+01:00",
    )
    speicher.speichere_sitzung_drive(sitzung, neu=True)

    # Zeitstempel minimal sicherstellen, dass lokaler Entwurf neuer ist
    time.sleep(0.02)
    sitzung.antworten[1].antwort_text = "Nur lokal zwischengespeichert"
    speicher.speichere_entwurf_lokal(sitzung)

    # Neustart der App simulieren (neuer Speicher)
    speicher2 = Speicher(daten, cache_ordner=cache)
    bestand = speicher2.lade_alles()
    assert "2026-12-16_1810_dsgvo-erlaubnis-01" in bestand.entwurf_wiederhergestellt
    assert (
        bestand.sitzungen["2026-12-16_1810_dsgvo-erlaubnis-01"].antworten[1].antwort_text
        == "Nur lokal zwischengespeichert"
    )


def test_ak34_und_ak35_auswertung_nach_zwei_sitzungen_und_unveraenderte_mtime(tmp_path: Path) -> None:
    daten = tmp_path / "daten"
    cache = tmp_path / "cache"
    speicher = Speicher(daten, cache_ordner=cache)
    speicher.initialisiere()

    # Zwei abgegebene Sitzungen + zwei Bewertungen
    s1_text = (BEISPIELE / "sitzung_gueltig.md").read_text(encoding="utf-8")
    b1_text = (BEISPIELE / "bewertung_gueltig.md").read_text(encoding="utf-8")

    s2_text = (
        s1_text.replace("2026-12-16_1803_dsgvo-erlaubnis-01", "2026-12-17_1000_dsgvo-erlaubnis-01")
        .replace("2026-12-16T18:03:12+01:00", "2026-12-17T10:00:00+01:00")
        .replace("2026-12-16T18:21:40+01:00", "2026-12-17T10:15:00+01:00")
    )
    b2_text = (
        b1_text.replace("2026-12-16_1803_dsgvo-erlaubnis-01", "2026-12-17_1000_dsgvo-erlaubnis-01")
        .replace("datum: 2026-12-16", "datum: 2026-12-17")
    )

    (daten / "sitzungen" / "2026-12-16_1803_dsgvo-erlaubnis-01.md").write_text(s1_text, encoding="utf-8")
    (daten / "sitzungen" / "2026-12-17_1000_dsgvo-erlaubnis-01.md").write_text(s2_text, encoding="utf-8")
    (daten / "bewertungen" / "2026-12-16_1803_dsgvo-erlaubnis-01.md").write_text(b1_text, encoding="utf-8")
    (daten / "bewertungen" / "2026-12-17_1000_dsgvo-erlaubnis-01.md").write_text(b2_text, encoding="utf-8")

    bestand = speicher.lade_alles()
    ausw = berechne_auswertung(bestand, heute=dt.date(2026, 12, 18))

    assert ausw.anzahl_sitzungen == 2
    assert ausw.anzahl_bewertet == 2
    assert ausw.anzahl_unbewertet == 0

    ft_map = {ft.kuerzel: ft for ft in ausw.fehlertypen}
    assert ft_map["fundstelle-fehlt"].anzahl_gesamt == 2
    assert ft_map["falsche-norm"].anzahl_gesamt == 2
    assert ft_map["abwaegung-oberflaechlich"].anzahl_gesamt == 2

    # Tags mit >= 3 Antworten: it-recht, dsgvo, art6, lit-f haben je 4 Antworten;
    # pruefschema hat nur 2 Antworten -> darf NICHT erscheinen (AK-34)!
    tag_namen = {t.tag for t in ausw.themen}
    assert {"it-recht", "dsgvo", "art6", "lit-f"}.issubset(tag_namen)
    assert "pruefschema" not in tag_namen

    # Offene Empfehlungen aus beiden Bewertungen (6 Stueck)
    assert len(ausw.offene_empfehlungen) == 6
    # Mehrfach falsche Fragen: #001 MC war 2x falsch
    assert any(f.frage_id == "dsgvo-erlaubnis-01-001" and f.anzahl_falsch == 2 for f in ausw.mehrfach_falsche_fragen)

    md1 = schreibe_auswertung_md(ausw)
    assert "## 2. Fehlertypen" in md1
    assert "`fundstelle-fehlt`" in md1
    assert "`lit-f`" in md1
    assert "`pruefschema`" not in md1.split("## 3. Schwächste Themen")[1].split("## 4.")[0]

    # AK-35: Erstes Schreiben schreibt Datei; zweites identisches Schreiben aendert weder Bytes noch mtime
    assert speicher.schreibe_auswertung_wenn_geaendert(md1) is True
    ausw_pfad = daten / "auswertung.md"
    alt_mtime = ausw_pfad.stat().st_mtime_ns
    alt_bytes = ausw_pfad.read_bytes()

    time.sleep(0.02)
    ausw2 = berechne_auswertung(speicher.lade_alles(), heute=dt.date(2026, 12, 18))
    md2 = schreibe_auswertung_md(ausw2)
    assert speicher.schreibe_auswertung_wenn_geaendert(md2) is False
    assert ausw_pfad.stat().st_mtime_ns == alt_mtime
    assert ausw_pfad.read_bytes() == alt_bytes
