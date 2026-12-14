# ExamMD

**Local-first Markdown Mock Exams & LLM Study Pipeline**

Eine schlanke, lokale Web-App für **Markdown-basierte Quizze, Klausuren und Karteikarten** mit LLM-Bewertungs-Kreislauf (z. B. Claude + Obsidian + Google Drive).

**Architekturprinzip:** Reines Markdown ist die einzige Datenquelle – keine Datenbank, keine Cloud-Abhängigkeit, keine externen CDNs.

```text
LLM schreibt Quiz (quizze/*.md)
  → App: Klausur im Browser (MC, Freitext, Karteikarte in eigenen Worten)
    → App speichert Antworten als Markdown (sitzungen/*.md)
      → LLM bewertet & vergibt Fehlertypen (bewertungen/*.md)
        → App zeigt Feedback & erzeugt auswertung.md für das nächste gezielte Quiz
```

## Features

- **Markdown als einzige Wahrheit:** Alle Dateien sind reguläres Obsidian-Markdown mit YAML-Frontmatter (`format: 1`), deterministischem Writer und verlustfreiem Zitatblock-Round-Trip.
- **Klausurmodus im Browser (`127.0.0.1`):**
  - Multiple Choice (Einzel- und Mehrfachauswahl, gemischt, Originalbuchstaben in der Sitzungsdatei)
  - Freitext & **Karteikarten in eigenen Worten** (Musterlösungen bleiben bis zur Abgabe verborgen)
  - Countdown-Timer (`zeit_min` & `zeit_ueberschritten_s`), Sticky-Navigation, „Frage melden“
  - **2-Stufen-Autosave:** schneller lokaler Entwurfs-Cache (2 s) + atomares Drive-Speichern mit SHA-256-Konfliktschutz (extern geänderte Dateien werden nie überschrieben)
- **Fragenset-Generator & Fach-Filter:** Quizze rekursiv aus Unterordnern (`quizze/<semester>/<fach>/`), eigene Klausuren aus Tags, Fächern, Fragetypen oder früher falschen Fragen zusammenstellen.
- **Bewertung & Auswertung:** Fehlertolerantes Einlesen von LLM-Bewertungen, farbige Fehlertypen-Badges aus `fehlertypen.md`, Empfehlungen, sortierbare Schwachstellen-Tabellen und automatisch aktualisierte `auswertung.md`.
- **CLI-Validator:** `uv run lernapp pruefen <Datei|Ordner>` prüft Quizze, Sitzungen, Bewertungen und `fehlertypen.md`.

## Schnellstart

Voraussetzung: [uv](https://docs.astral.sh/uv/) (Python ≥ 3.12 wird automatisch verwaltet).

```bash
git clone https://github.com/kenanwienberg/lernapp.git
cd lernapp
uv run lernapp
```

Oder per Doppelklick starten:
- **macOS:** `start.command`
- **Windows:** `start.bat`
- **Linux:** `start.sh`

Beim ersten Start fragt die App im Browser nach dem gewünschten Datenordner (z. B. im gespiegelten Google Drive oder Obsidian-Vault) und legt dort automatisch `quizze/`, `sitzungen/`, `bewertungen/`, `fehlertypen.md` und `FORMAT.md` an.

## Dateiformate, Richtlinie & Roadmap

- Schreib- und Rendering-Richtlinie für Quizze, Karteikarten und Bewertungen: [`FORMAT.md`](FORMAT.md)
- Ausbaustufen & langfristige Vision (u. a. natives Obsidian-Plugin): [`ROADMAP.md`](ROADMAP.md)

## Entwicklung & Tests

```bash
uv sync
uv run pytest -v
uv run lernapp pruefen tests/beispiele/quiz_gueltig.md
```
