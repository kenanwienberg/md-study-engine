# Lern-App – Richtlinie für Quizze, Karteikarten, Rendering & Bewertungen

Diese Datei ist die verbindliche Kurzreferenz für **Autor:innen (Obsidian)**, **Claude** und die **Web-App**.
Alle Dateien sind UTF-8 (Zeilenende `\n`). **Schreibregeln:** Claude/du schreibst in `quizze/` und `bewertungen/`. Die App schreibt nur in `sitzungen/` und `auswertung.md`.

---

## 1. Wann welcher Fragetyp? (Schreib- & Rendering-Richtlinie)

| Typ | Einsatz | Im Klausurmodus gerendert als | Nach Abgabe |
|---|---|---|---|
| `mc` | Wissen, Abgrenzung, Einzel- oder Mehrfachauswahl | Optionen gemischt (außer `mischen: nein`); bei >1 `- [x]` erscheint Hinweis „Mehrere Antworten richtig“; optional „Geraten“ | Automatisch ausgewertet (exakte Kombination), richtige Lösung + `### Erklärung` |
| `frei` | Fallprüfung, Prüfschema, Begründung, Subsumtion | Freitextfeld (`punkte` Pflicht), keine Lösung sichtbar | Eigene Antwort + `### Lösung` + `### Bewertung` → Claude bewertet |
| `karte` | Karteikarten-Fragen („Nenne …“, „Erläutere …“, Definitionen) | Freitextfeld für Kurzantwort **in eigenen Worten** (Standard `1 P.`), Rückseite bleibt verborgen | Eigene Formulierung + `### Lösung` → Claude kann direkt graden |

**Allgemeine Rendering-Regeln der Web-App:**
- **Strikter Klausurschutz:** `### Lösung`, `### Bewertung`, `### Erklärung` und richtige MC-Haken werden während `status: in_bearbeitung` **nie** angezeigt.
- **Markdown-Unterstützung:** Fett, Kursiv, Listen, Zitate, Tabellen und Fenced Code Blocks (```` ``` ```` / `~~~`) werden gerendert; HTML/Skripte werden bereinigt.
- **Obsidian-Wikilinks:** `[[Ziel|Anzeige]]` bzw. `[[Ziel]]` werden sauber als Text dargestellt.
- **Zeitlimit:** `zeit_min` im Frontmatter aktiviert den sichtbaren Countdown; nach Ablauf bleibt Abgabe möglich (`zeit_ueberschritten_s` wird vermerkt).
- **Fragenset-Generator:** `tags` auf Quiz- und Fragen-Ebene werden zusammengeführt und ermöglichen das freie Mischen eigener Klausuren nach Thema und Fragetyp auf der Startseite.

---

## 2. Quiz-Format (`quizze/<quiz_id>.md`)

### Harte Regeln
- **Frontmatter (Pflicht):** `lernapp: quiz`, `format: 1`, `quiz_id` (`a-z0-9-`, global eindeutig), `titel`. Optional: `tags: [...]`, `zeit_min: <Zahl>`, `quelle`. Keine unbekannten Felder.
- **Fragen:** `## <frage_id>` (optional ` – Kurztitel`). `frage_id` (`a-z0-9-`) muss **über alle Quizze eindeutig** sein (Empfehlung: `<quiz_id>-001`).
- **Eigenschaften direkt unter `##` (`- schluessel: wert`):**
  - `typ`: `mc` | `frei` | `karte` (**Pflicht**)
  - `punkte`: positive Zahl (**Pflicht bei `frei`**, Standard `1`)
  - `tags`: kommagetrennt (optional, wird mit Quiz-Tags zusammengeführt)
  - `fundstelle`: z. B. `Art. 6 Abs. 1 S. 1 lit. f DSGVO` (optional, empfohlen bei Recht)
  - `mischen`: `nein` (optional, nur bei `mc`)
- **Erlaubte `###`-Abschnitte** (unbekannte Namen wie `### Loesung` sind ein Fehler):
  - `mc`: `### Frage` (Pflicht), `### Optionen` (Pflicht), `### Erklärung` (optional)
  - `frei`: `### Frage` (Pflicht), `### Lösung` (Pflicht), `### Bewertung` (empfohlen), `### Erklärung` (optional)
  - `karte`: `### Frage` (Pflicht), `### Lösung` (Pflicht), `### Erklärung` (optional)
- **`### Optionen`:** 2–9 Zeilen `- [ ] ...` / `- [x] ...`, mindestens eine richtig (>1 = Mehrfachauswahl).
- **Keine `##`/`###`-Überschriften** in Inhalten außerhalb von Fenced Code Blocks (```` ``` ````).

### Minimalbeispiel
```markdown
---
lernapp: quiz
format: 1
quiz_id: dsgvo-01
titel: DSGVO Grundlagen
tags: [it-recht, dsgvo]
zeit_min: 15
---

## dsgvo-01-001 – Videoüberwachung
- typ: mc
- tags: art6, lit-f
- fundstelle: Art. 6 Abs. 1 S. 1 lit. f DSGVO

### Frage
Welche Erlaubnisgrundlage greift vorrangig im Ladengeschäft?

### Optionen
- [ ] Art. 6 Abs. 1 S. 1 lit. a DSGVO
- [x] Art. 6 Abs. 1 S. 1 lit. f DSGVO

### Erklärung
Einwilligung aller Kunden ist praktisch nicht einholbar.

## dsgvo-01-002 – Prüfung lit. f
- typ: frei
- punkte: 3
- tags: lit-f, pruefschema
- fundstelle: Art. 6 Abs. 1 S. 1 lit. f DSGVO

### Frage
Nenne die drei Prüfungsschritte des Art. 6 Abs. 1 S. 1 lit. f DSGVO.

### Lösung
1. Berechtigtes Interesse, 2. Erforderlichkeit, 3. Interessenabwägung.

### Bewertung
- Je 1 P. pro Schritt; ohne Fundstelle max. 2 P.

## dsgvo-01-003
- typ: karte
- tags: art9

### Frage
Erläutere in eigenen Worten, was bei Gesundheitsdaten zusätzlich zu Art. 6 DSGVO gilt.

### Lösung
Art. 9 DSGVO: grundsätzliches Verbot (Abs. 1) mit Ausnahmen (Abs. 2).
```

---

## 3. Bewertungs-Format (`bewertungen/<sitzung_id>.md`)

### Harte Regeln
- **Dateiname:** identisch zur Sitzungsdatei in `sitzungen/`.
- **Frontmatter (Pflicht):** `lernapp: bewertung`, `format: 1`, `sitzung_id`, `datum` (`YYYY-MM-DD`). Optional: `bewertet_von: Claude`.
- **Abschnitte:**
  - `## Gesamt` (optional): optional `- punkte: x / y` + kurzes Gesamturteil.
  - `## <Antwort-ID>` (exakte ID aus der Sitzung, z. B. `2026-12-16_1803_dsgvo-01#002`):
    - `- punkte: <Zahl>` (**Pflicht** bei `frei` und beantworteten `karte`, 0 bis `max_punkte`; bei `mc` optional und wird ignoriert).
    - `- fehlertypen: a, b` (optional; **nur** Kürzel aus `fehlertypen.md`).
    - `### Feedback`: kurzes, konkretes Feedback in Markdown.
  - `## Empfehlungen` (Pflicht bei Fehlern): nummerierte Liste konkreter nächster Schritte; optional Tags in Backticks am Zeilenende (`` `lit-f` `art6` ``).
  - `## Fragenkorrekturen` (optional): `- <frage_id>: <Hinweis>`.
  - `## Neue Fehlertypen` (optional): `- <kuerzel>: <Beschreibung>` (Vorschläge; `fehlertypen.md` nicht ungefragt ändern).

### Minimalbeispiel
```markdown
---
lernapp: bewertung
format: 1
sitzung_id: 2026-12-16_1803_dsgvo-01
bewertet_von: Claude
datum: 2026-12-16
---

## Gesamt
- punkte: 3 / 5
Schritte bekannt, aber Fundstelle fehlt.

## 2026-12-16_1803_dsgvo-01#001
- fehlertypen: falsche-norm

### Feedback
Bei Verkaufsräumen zuerst an lit. f denken.

## 2026-12-16_1803_dsgvo-01#002
- punkte: 2
- fehlertypen: fundstelle-fehlt

### Feedback
Alle drei Schritte korrekt, aber Fundstelle fehlt (-1 P.).

## 2026-12-16_1803_dsgvo-01#003
- punkte: 1

### Feedback
Art. 9 DSGVO und das Verbot mit Ausnahmen präzise in eigenen Worten erklärt.

## Empfehlungen
1. Prüfschema lit. f an drei Fällen mit Fundstelle üben. `lit-f` `pruefschema`
```
