# Lern-App – Dateiformate (Kurzreferenz für Claude)

Dateien sind UTF-8 (Zeilenende `\n`). **Schreibregeln:** Claude schreibt nur in `quizze/` und `bewertungen/`. Die App schreibt nur in `sitzungen/` und `auswertung.md`.

---

## 1. Quiz (`quizze/<quiz_id>.md`)

### Harte Regeln
- **Frontmatter (Pflicht):** `lernapp: quiz`, `format: 1`, `quiz_id` (`a-z0-9-`, global eindeutig), `titel`. Optional: `tags: [...]`, `zeit_min: <Zahl>`, `quelle`. Keine unbekannten Felder.
- **Fragen:** `## <frage_id>` (optional ` – Kurztitel`). `frage_id` (`a-z0-9-`) muss **über alle Quizze eindeutig** sein (Empfehlung: `<quiz_id>-001`).
- **Eigenschaften direkt unter `##` (`- schluessel: wert`):**
  - `typ`: `mc` | `frei` | `karte` (**Pflicht**)
  - `punkte`: positive Zahl (**Pflicht bei `frei`**, Standard `1`)
  - `tags`: kommagetrennt (optional, wird mit Quiz-Tags zusammengeführt)
  - `fundstelle`: z. B. `Art. 6 Abs. 1 S. 1 lit. f DSGVO` (optional, empfohlen bei Recht)
  - `mischen`: `nein` (optional, nur bei `mc`)
- **Erlaubte `###`-Abschnitte** (unbekannte/falsch geschriebene Namen wie `### Loesung` sind ein Fehler!):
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
Was gilt bei Gesundheitsdaten zusätzlich zu Art. 6 DSGVO?

### Lösung
Art. 9 DSGVO: grundsätzliches Verbot (Abs. 1) mit Ausnahmen (Abs. 2).
```

---

## 2. Bewertung (`bewertungen/<sitzung_id>.md`)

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
- punkte: 2 / 4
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

## Empfehlungen
1. Prüfschema lit. f an drei Fällen mit Fundstelle üben. `lit-f` `pruefschema`
```
