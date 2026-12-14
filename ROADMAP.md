# ExamMD – Roadmap & Projektnotizen

> **Projektname:** *ExamMD – Local-first Markdown Mock Exams & LLM Study Pipeline* (internes Python-Paket & Frontmatter-Schlüssel bleiben kompatibel bei `lernapp`).

## Aktueller Stand (Stufe 0 & 1 – MVP)
- Vollständiger Markdown-Kreislauf: `quizze/*.md` → lokale Web-App (`127.0.0.1`) → `sitzungen/*.md` → LLM-Bewertung `bewertungen/*.md` → `auswertung.md`.
- Klausurmodus mit Multiple Choice (Einzel-/Mehrfachauswahl), Freitext und **Karteikarten in eigenen Worten**, Fragenset-Generator, Fach-/Unterordner-Filter, 2-Stufen-Autosave + SHA-256-Konfliktschutz, CLI-Validator `lernapp pruefen` und Richtlinie [`FORMAT.md`](FORMAT.md).

## Nächste Schritte (Stufe 2 & 3)
- **Übungsmodus:** Frage für Frage mit direkter MC-Auflösung und Karteikarten-Selbsteinschätzung (1 = Nochmal bis 4 = Leicht).
- **Wiederholungsplanung (FSRS):** deterministisch aus den Sitzungsdateien berechnet (`quiz_id: faellig`).
- **Komfort:** Dateiüberwachung (automatisches Neueinlesen), Verlaufsgrafiken, Anki-Text-Export, optional Hintergrund-Autostart (`launchd` / Aufgabenplanung) gegen den manuellen Server-Start.

## Langfristiges Ziel: Natives Obsidian-Plugin
- **Problem der Server-Architektur:** Das Setup bzw. Starten des lokalen Servers ist die größte Hürde im Alltag – insbesondere, wenn man die App an andere Studierende weitergeben möchte.
- **Strategischer Vorteil unseres Formats:** Weil reine Markdown-Dateien nach [`FORMAT.md`](FORMAT.md) die einzige Wahrheit sind (kein SQLite-/Backend-Lock-in), bleibt das gesamte Ökosystem (Quizze, Sitzungen, Bewertungen, Fehlertypen, LLM-Workflow) **100 % unverändert**, wenn die Oberfläche später durch ein **Obsidian-Plugin** ersetzt oder ergänzt wird.
- **Zielbild:**
  - Kein Python, kein Terminal, kein lokaler Server nötig – direkt in Obsidian installieren und loslegen.
  - Quizze bleiben normal in Obsidian les- und editierbar; per Klick wechselt man in die ablenkungsfreie Klausur-/Abfrageansicht (ohne Lösungsspoiler).
  - Perspektivisch veröffentlichbar (z. B. für Kommiliton:innen oder als Obsidian Community Plugin), um weitere Nutzer:innen zu gewinnen.
