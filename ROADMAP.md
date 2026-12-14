# Roadmap & Project Notes

## Current Status (Phase 0 & 1 – MVP)
- Complete Markdown learning loop: `quizzes/*.md` -> local web server (`127.0.0.1`) -> `sessions/*.md` -> LLM grading `reviews/*.md` -> `analytics.md`.
- Exam mode supporting Multiple Choice (single & multi-select), Free-text, and **Flashcards in your own words**, custom mock exam builder, subject/subfolder filtering, 2-stage autosave with SHA-256 conflict protection, CLI validator `mock-exam check`, and full format spec in [`FORMAT.md`](FORMAT.md).

## Upcoming Milestones (Phase 2 & 3)
- **Practice Mode:** Question-by-question flow with instant MC feedback and flashcard self-rating (`1 = Again` through `4 = Easy`).
- **Spaced Repetition Scheduling (FSRS):** Computed deterministically from session history without any external database.
- **Quality of Life:** File-system watcher (auto-reload on external edits), progress charts, Anki text export, and optional background autostart (`launchd` / Task Scheduler).

## Long-Term Vision: Native Obsidian Plugin
- **Why move beyond a local server long-term:** Installing Python and launching a local server is the main onboarding hurdle for non-technical students.
- **Strategic advantage of our format:** Because plain Markdown files defined in [`FORMAT.md`](FORMAT.md) are the single source of truth (no SQLite or backend lock-in), the entire ecosystem (quizzes, sessions, reviews, error types, and LLM workflows) remains **100% compatible** when paired with or replaced by a native **Obsidian plugin**.
- **Target experience:**
  - Zero Python, zero terminal, zero local server setup — install directly inside Obsidian.
  - Quizzes stay readable and editable as normal notes, with a one-click switch into distraction-free exam mode (with solution spoilers hidden).
  - Publishable as an Obsidian Community Plugin so students and self-learners can adopt the workflow immediately.
