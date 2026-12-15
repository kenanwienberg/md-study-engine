# Obsidian Plugin — Ideas & Requirements (`obsidian-md-study-engine`)

> **Status:** Concept & Requirements Draft (for future implementation after `md-study-engine` v0.1)
> **Related docs:** [`FORMAT.md`](FORMAT.md) · [`AGENTS.md`](AGENTS.md) · [`ROADMAP.md`](ROADMAP.md)

---

## 1. Core Thesis: Agent-First, Minimalist Design

The Python server (`md-study-engine`) proved the Markdown-as-single-source-of-truth loop, but installing Python and starting a local server creates unnecessary friction for regular university students.

Because **Obsidian itself runs on Chromium (Electron)**, the entire exam UI can live natively inside Obsidian as a lightweight TypeScript plugin — **zero Python, zero terminal, zero local server**.

### Strict Division of Labor (Agent-First)
Instead of building another bloated all-in-one LMS/Anki clone, the plugin focuses **only** on what raw Obsidian and LLMs cannot do on their own:

| Responsibility | Owner | Why |
|---|---|---|
| Generating quizzes/flashcards from lecture slides, PDFs & notes | **User's AI Agent** (Claude Code, Cowork, Antigravity, Codex, Cursor, …) | Agents already read the student's module folders and adapt to course specifics |
| Rendering Markdown quizzes as a distraction-free mock exam (hiding solutions, shuffling MC, running timer, saving answers) | **Obsidian Plugin** | Raw Obsidian exposes answer keys/solutions and lacks interactive exam state & timing |
| Generating a structured, lossless session report (`sessions/<id>.md`) with auto-graded MC | **Obsidian Plugin** | Guarantees clean IDs, blockquote-escaped answers, and exact multi-select scoring |
| Grading free-text & own-words flashcard responses (`reviews/<id>.md`) | **User's AI Agent** | Open-ended & legal/scenario questions have multiple valid answers requiring frontier-model judgment |
| Analyzing weaknesses across sessions & generating targeted follow-up exams | **User's AI Agent** | Agents excel at holistic synthesis without hard-coded analytics engines |

### Avoiding Duplicate Maintenance
- **Separate GitHub repository** (e.g. `obsidian-md-study-engine`) — required by Obsidian's Community Plugin Store and BRAT (`manifest.json` must sit at repo root, releases attach `main.js`, `manifest.json`, `styles.css`).
- **No parallel feature development:** Keep `md-study-engine` (Python) as a frozen, stable v0.1 reference & CLI validator (`md-study-engine check`), and make the Obsidian plugin the primary user-facing product.
- **Shared format contract:** Both projects implement the exact same [`FORMAT.md`](FORMAT.md) specification and share the same fixture files from `tests/examples/` (verified via `vitest` in TypeScript).

---

## 2. V1 Core Requirements (Minimum Lovable Plugin)

### R1 — One-Click Launch from Any Quiz Note
- Any Markdown file in the vault with frontmatter `exam: quiz` (optionally also legacy `lernapp: quiz`) is recognized as a quiz.
- **Entry points:**
  - Subtle top action bar / callout button when viewing a quiz note: **"Start Mock Exam"** (shows question count & time limit).
  - Command Palette command: `MD Study Engine: Start Mock Exam from current note`.
  - Ribbon icon / modal picker listing all `exam: quiz` notes in the vault (grouped by folder).

### R2 — Distraction-Free Exam View (`ItemView`)
- Opens in a dedicated Obsidian tab (`ExamView`) using native Obsidian CSS variables (automatic Dark/Light & community theme compatibility).
- **Strict spoiler protection:** `### Solution`, `### Rubric`, `### Explanation`, and MC correct markers (`[x]`) are **never** rendered while `status: in_progress`.
- **Question rendering via Obsidian's built-in `MarkdownRenderer.render()`:**
  - Automatically supports **LaTeX math, Mermaid diagrams, tables, code blocks, callouts, and clickable `[[Wikilinks]]`** out of the box.
- **Question types:**
  - `mc`: single-select (radio) or multi-select (checkbox + *"Multiple answers correct"* badge); deterministic per-session option shuffling (unless `shuffle: no`); optional *"Guessed / unsure"* toggle; canonical original option letters (`A..I`) saved to the session file.
  - `free`: multi-line textarea with point value displayed.
  - `card`: short-answer textarea for answering **in your own words** (back/solution hidden until submit).
- **Exam controls:**
  - Countdown timer if `time_min` is set (tracks `duration_s` and `overtime_s` after expiry; submitting remains allowed).
  - Compact question navigator showing answered / unanswered / flagged questions (responsive on narrow panes — no sticky overlap!).
  - Optional per-question *"Report question"* flag (reason + short note).
  - Keyboard shortcuts (`Cmd/Ctrl+S` save, `1–9` for MC options).

### R3 — Vault-Native Autosave & Session Report Generation
- **Autosave:** Debounced writes directly through `app.vault.modify()` (no local server, no temp-file races, works seamlessly with Obsidian Sync / iCloud / Google Drive).
- **Submit Exam button:**
  - Confirmation prompt showing unanswered question count.
  - Auto-grades all `mc` questions (exact match for multi-select).
  - Writes final `status: submitted` session report to `<sessions_folder>/<YYYY-MM-DD_HHMM>_<quiz_id>.md` using lossless Markdown blockquote encoding for free-text/card answers (round-trip identical).
  - Switches view to **Read-Only Post-Exam Summary**:
    - MC score + visual diff of chosen vs. correct options
    - Reference solutions, rubrics, and explanations revealed
    - Prominent **"Copy Agent Grading Prompt"** button (copies a ready-to-paste prompt pointing the user's agent to `sessions/<id>.md`, `error-types.md`, and `FORMAT.md`) + button to open the generated session `.md` note directly in Obsidian.

### R4 — One-Click Agent Onboarding inside the Vault
- Plugin setting / command: **"Initialize Agent Files (`FORMAT.md` & `AGENTS.md`)"** — drops the compact format guide and agent instructions directly into the user's chosen study folder (never overwriting existing files), so any student can point Claude Code / Cowork / Antigravity / Cursor at their vault and immediately generate valid quizzes and reviews.

### R5 — Strict Validation with Clear Error Feedback
- Uses the same strict parser rules as `md-study-engine` (fenced code block protection so `##`/`###` inside code blocks are ignored, unknown headings like `### Soluton` flagged with exact line number and `question_id`, duplicate ID checks).
- If an LLM-generated quiz has a syntax error, display a crisp error notice with exact line + error message (plus a **"Copy Fix Prompt for Agent"** button!).

---

## 3. Non-Goals for V1 (Keep It Lean!)

To keep V1 fast to build, easy to review for the Obsidian Community Store, and genuinely **agent-first**, V1 intentionally excludes:
- No SQLite / custom database — vault `.md` files remain the sole source of truth.
- No mandatory LLM API key or built-in billing — respects that most students use consumer AI subscriptions / agent harnesses and want frontier-model judgment on open-ended answers.
- No built-in FSRS spaced-repetition scheduler or complex chart dashboards in V1 (can be added later or handled by the agent).
- No in-plugin flashcard/quiz editor — quizzes are edited as normal Markdown notes in Obsidian or by the user's agent.

---

## 4. Future Iterations (V1.1 / V2 Ideas)

1. **Custom Exam Mixer Modal (V1.1):** Select folders, topic tags, question types (`mc`/`free`/`card`), question count, and optional time limit to draw a randomized mock exam across multiple quiz notes in the vault.
2. **Lightweight Review View (V1.1):** When a matching `reviews/<session_id>.md` exists (detected automatically via `app.vault.on("create" | "modify")`), render Claude's points, color-coded error-type badges, feedback, and recommendations right next to the student's answers — while keeping the raw review file 100% readable as a regular Obsidian note.
3. **Practice Mode (V2):** Question-by-question mode with instant MC reveal and card flip + self-rating (`1–4`).
4. **Optional 1-Click Agent Hook (V2):** Strictly opt-in *Grade now* button invoking either a local agent CLI (e.g. `claude -p ...`, desktop-only, no separate API billing) or BYOK API, outputting the exact same `reviews/<id>.md` format.
5. **Mobile Support Verification (V2):** Ensure responsive layout and touch interactions work cleanly on Obsidian iOS / iPadOS / Android (possible because the plugin uses pure TypeScript + `app.vault`, zero Node-only dependencies!).

---

## 5. Proposed Technical Architecture & Release Plan

### Minimal Repository Layout (`obsidian-md-study-engine`)
Bootstrapped from `obsidianmd/obsidian-sample-plugin` (TypeScript + `esbuild` + `vitest`):

```text
obsidian-md-study-engine/
├── manifest.json             # Required at repo root for Obsidian Store & BRAT
├── package.json              # TypeScript, esbuild, vitest, obsidian types
├── styles.css                # Uses Obsidian CSS vars (--background-primary, etc.)
├── src/
│   ├── main.ts               # Plugin lifecycle, commands, quiz-note banner, settings
│   ├── formats/
│   │   ├── common.ts         # Frontmatter, fenced-code-safe section parser, helpers
│   │   ├── quiz.ts           # Strict quiz parser + validation errors
│   │   └── session.ts        # Deterministic session writer + round-trip parser
│   └── views/
│       ├── ExamView.ts       # Interactive exam + post-submit summary ItemView
│       └── QuizPickerModal.ts# Fuzzy picker for all quiz notes in the vault
└── tests/
    ├── examples/             # Copied 1:1 from md-study-engine/tests/examples/
    └── formats.test.ts       # Round-trip & validation parity tests (vitest)
```

### Rollout Path
1. **Local Vault Dogfooding:** Build `main.js` directly into `<vault>/.obsidian/plugins/md-study-engine/` and test on real university subjects.
2. **BRAT Beta:** Publish initial GitHub Release (`0.1.0` with `main.js`, `manifest.json`, `styles.css`) so classmates/testers can install in 2 clicks via the Obsidian BRAT plugin.
3. **Obsidian Community Plugin Store:** Submit PR to `obsidianmd/obsidian-releases` (ensure strict adherence to Obsidian plugin guidelines: no external telemetry, no `innerHTML` XSS, clean mobile support or explicit `isDesktopOnly` flag).

---

## 6. Open Questions to Decide Before Building V1

1. **Folder discovery:** Should quizzes be discovered anywhere in the vault (by `exam: quiz` frontmatter) with a single configurable `sessions/` output folder, or scoped inside a configured study root folder (e.g. `md-study-engine/`)?
2. **V1 scope boundary:** Launch ultra-minimal (single-quiz Exam View + Session Report + Copy Prompt) or include **Custom Exam Mixer** and **Review View** directly in V1?
3. **Plugin name & ID:** `md-study-engine` (consistent with this repo) vs. a shorter store-facing display name (e.g. *MD Study Engine – Agent-First Mock Exams*).
