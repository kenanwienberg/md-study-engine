"""Ende-zu-Ende-Tests der FastAPI-Webanwendung (AK-20 bis AK-23, AK-30, AK-33, AK-36)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from lernapp.formate.sitzung import parse_sitzung
from lernapp.web.app import create_app

BEISPIELE = Path(__file__).parent / "beispiele"

MEHRFACH_QUIZ = """---
lernapp: quiz
format: 1
quiz_id: multi-test
titel: Mehrfachauswahl & Karteikarte
tags: [it-recht, dsgvo]
zeit_min: 10
---

## multi-test-001 – Zwei Richtige
- typ: mc
- tags: art6

### Frage
Welche beiden Aussagen stimmen?

### Optionen
- [x] Erste richtige Aussage
- [ ] Falsche Aussage
- [x] Zweite richtige Aussage

### Erklärung
A und C sind korrekt.

## multi-test-002 – Karte in eigenen Worten
- typ: karte
- tags: art9

### Frage
Erläutere Art. 9 DSGVO in eigenen Worten.

### Lösung
Grundsätzliches Verbot besonderer Kategorien personenbezogener Daten mit Ausnahmen in Abs. 2.
"""


def _erzeuge_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    cfg_pfad = tmp_path / "config.toml"
    cache_pfad = tmp_path / "cache"
    daten_pfad = tmp_path / "01 - Studium" / "Lern-App"
    app = create_app(config_pfad=cfg_pfad, cache_ordner=cache_pfad)
    client = TestClient(app)

    # Erster Aufruf leitet zu /setup weiter
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"

    # Setup durchfuehren
    resp_setup = client.post(
        "/setup",
        data={"datenordner": str(daten_pfad), "port": "8765", "zeitzone": "Europe/Berlin"},
        follow_redirects=False,
    )
    assert resp_setup.status_code == 303
    return client, daten_pfad, cache_pfad


def test_e2e_klausur_abgabe_mc_mehrfach_und_read_only(tmp_path: Path) -> None:
    client, daten, _ = _erzeuge_client(tmp_path)
    (daten / "quizze" / "multi-test.md").write_text(MEHRFACH_QUIZ, encoding="utf-8")
    (daten / "quizze" / "dsgvo-erlaubnis-01.md").write_text(
        (BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )

    # Startseite zeigt beide Quizze
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "Mehrfachauswahl &amp; Karteikarte" in r_home.text
    assert "DSGVO – Erlaubnisgrundlagen" in r_home.text

    # Klausur starten
    r_start = client.post("/quiz/multi-test/starten", follow_redirects=False)
    assert r_start.status_code == 303
    sitzung_url = r_start.headers["location"]
    sitzung_id = sitzung_url.rsplit("/", 1)[-1]

    # AK-20: Alle Fragen auf einer Seite, Countdown sichtbar, KEINE Musterloesung vor Abgabe
    r_klausur = client.get(sitzung_url)
    assert r_klausur.status_code == 200
    assert "Mehrere Antworten richtig" in r_klausur.text
    assert "Zeitlimit: 10 min" in r_klausur.text
    assert "Grundsätzliches Verbot besonderer Kategorien" not in r_klausur.text
    assert "A und C sind korrekt." not in r_klausur.text

    # AK-21: Speichern in Drive + Neustart -> Antwort bleibt erhalten
    payload = {
        "antworten": [
            {
                "antwort_id": f"{sitzung_id}#001",
                "gewaehlt": ["C", "A"],  # bewusst unsortiert -> App normalisiert auf A, C
                "geraten": False,
            },
            {
                "antwort_id": f"{sitzung_id}#002",
                "antwort_text": "Art. 9 verbietet sensible Daten grds., Ausnahmen stehen in Abs. 2.",
                "gemeldet_grund": "unklar",
                "gemeldet_kommentar": "Beispiele erwuenscht",
            },
        ],
        "dauer_s": 125,
        "zeit_ueberschritten_s": 0,
    }
    r_save = client.post(f"/api/sitzung/{sitzung_id}/speichern", json=payload)
    assert r_save.status_code == 200
    assert r_save.json()["ok"] is True

    # Datei im Drive-Ordner pruefen (AK-22: Originalreihenfolge A, C)
    sitzung_pfad = daten / "sitzungen" / f"{sitzung_id}.md"
    assert sitzung_pfad.is_file()
    gelesen = parse_sitzung(sitzung_pfad.read_text(encoding="utf-8"))
    assert gelesen.antworten[0].gewaehlt == ["A", "C"]
    assert gelesen.antworten[1].antwort_text == "Art. 9 verbietet sensible Daten grds., Ausnahmen stehen in Abs. 2."
    assert len(gelesen.gemeldet) == 1

    # Abgeben -> AK-22 exakte Mehrfachauswahl = richtig
    r_submit = client.post(f"/api/sitzung/{sitzung_id}/abgeben", json=payload)
    assert r_submit.status_code == 200
    assert r_submit.json()["weiterleitung"] == sitzung_url

    # AK-23: Abgegebene Sitzung darf nicht mehr geaendert werden
    assert client.post(f"/api/sitzung/{sitzung_id}/entwurf", json=payload).status_code == 409
    assert client.post(f"/api/sitzung/{sitzung_id}/speichern", json=payload).status_code == 409
    assert client.post(f"/api/sitzung/{sitzung_id}/abgeben", json=payload).status_code == 409

    # Ergebnisseite zeigt MC-Ergebnis, Musterloesung und Claude-Hinweis
    r_erg = client.get(sitzung_url)
    assert r_erg.status_code == 200
    assert "1 / 1 richtig" in r_erg.text
    assert "Grundsätzliches Verbot besonderer Kategorien" in r_erg.text
    assert f"sitzungen/{sitzung_id}.md" in r_erg.text

    # Jetzt Claude-Bewertung mit XSS-Versuch (AK-36) ablegen und neu einlesen (AK-33)
    bewertung_pfad = daten / "bewertungen" / f"{sitzung_id}.md"
    bewertung_pfad.write_text(
        f"""---
lernapp: bewertung
format: 1
sitzung_id: {sitzung_id}
bewertet_von: Claude
datum: 2026-12-16
---

## {sitzung_id}#002
- punkte: 0,5
- fehlertypen: fundstelle-ungenau

### Feedback
Gute Kurzantwort! <script>alert("xss")</script><img src=x onerror="alert(2)">

## Empfehlungen
1. Ausnahmetatbestaende in Art. 9 Abs. 2 lit. a-j wiederholen. `art9`
""",
        encoding="utf-8",
    )

    client.post("/neu-einlesen", follow_redirects=False)
    r_bew = client.get(sitzung_url)
    assert r_bew.status_code == 200
    assert "0.5 / 1 P." in r_bew.text
    assert "fundstelle-ungenau" in r_bew.text
    assert "Gute Kurzantwort!" in r_bew.text
    # AK-36: Kein ausfuehrbares Skript im gerenderten HTML
    assert "<script>" not in r_bew.text
    assert "onerror=" not in r_bew.text

    # AK-33: Claude ueberschreibt Bewertung mit 1 Punkt -> nach Neu einlesen neuer Stand
    bewertung_pfad.write_text(
        bewertung_pfad.read_text(encoding="utf-8").replace("- punkte: 0,5", "- punkte: 1"),
        encoding="utf-8",
    )
    client.post("/neu-einlesen", follow_redirects=False)
    r_bew2 = client.get(sitzung_url)
    assert "1 / 1 P." in r_bew2.text
    assert "0.5 / 1 P." not in r_bew2.text

    # Auswertungsseite erreichbar & auswertung.md erzeugt
    r_ausw = client.get("/auswertung")
    assert r_ausw.status_code == 200
    assert "fundstelle-ungenau" in r_ausw.text
    assert (daten / "auswertung.md").is_file()


def test_eigene_klausur_fragenset_generator(tmp_path: Path) -> None:
    client, daten, _ = _erzeuge_client(tmp_path)
    (daten / "quizze" / "dsgvo-erlaubnis-01.md").write_text(
        (BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (daten / "quizze" / "multi-test.md").write_text(MEHRFACH_QUIZ, encoding="utf-8")

    # Nur Karteikarten mit Tag art9 aus dem gesamten Pool waehlen
    resp = client.post(
        "/auswahl/starten",
        data={
            "typen": ["karte"],
            "tags": ["art9"],
            "anzahl": "5",
            "zeit_min": "12",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    url = resp.headers["location"]
    assert "_auswahl" in url

    r_klausur = client.get(url)
    assert r_klausur.status_code == 200
    assert "Zeitlimit: 12 min" in r_klausur.text
    assert "Frage 1" in r_klausur.text
    assert "Frage 2" in r_klausur.text
    assert "Frage 3" not in r_klausur.text  # Nur 2 Karteikarten haben Tag art9


def test_fach_unterordner_filter(tmp_path: Path) -> None:
    client, daten, _ = _erzeuge_client(tmp_path)
    (daten / "quizze" / "3-semester" / "it-recht").mkdir(parents=True)
    (daten / "quizze" / "3-semester" / "it-sicherheit").mkdir(parents=True)

    (daten / "quizze" / "3-semester" / "it-recht" / "dsgvo.md").write_text(
        (BEISPIELE / "quiz_gueltig.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (daten / "quizze" / "3-semester" / "it-sicherheit" / "multi.md").write_text(
        MEHRFACH_QUIZ, encoding="utf-8"
    )

    r_all = client.get("/")
    assert "3-semester/it-recht" in r_all.text
    assert "3-semester/it-sicherheit" in r_all.text

    r_filtered = client.get("/?ordner=3-semester/it-sicherheit")
    assert "Mehrfachauswahl &amp; Karteikarte" in r_filtered.text
    assert "DSGVO – Erlaubnisgrundlagen" not in r_filtered.text
