# AGENTS.md — Setup & Operating Guide for AI Coding Agents

This file is written for AI agents (Claude Code, Antigravity, Cowork, Codex, Cursor, etc.) setting up or operating **md-study-engine** on behalf of a student.

**What this app does:** A local-first companion server for **Obsidian + LLM workflows**. It turns plain Markdown quiz/exam files into a distraction-free browser exam (`127.0.0.1:8765`), writes the student's answers back as Markdown (`sessions/*.md`), reads back LLM grading (`reviews/*.md`), and computes weakness analytics (`analytics.md`).

---

## 1. Automated First-Time Setup Playbook

When a user asks you to install or set up `md-study-engine`, follow these steps in order:

### Step 1: Confirm the student's study data folder
If the user has not already given you a path, ask **one** short question:
1. Where should the study data folder live? (Recommend a dedicated folder inside their Obsidian vault or cloud-synced study directory, e.g. `<ObsidianVault>/md-study-engine/` or `<StudyFolder>/md-study-engine/`.)
2. *(Optional)* Which course/module notes should be used to generate a first sample mock exam right away?

> **Important separation rule:** Keep the **source code** (`.git/`, `.venv/`) in a local, non-cloud-synced folder (e.g. `~/Developer/md-study-engine` or `~/md-study-engine`). Keep the **Markdown data folder** (`quizzes/`, `sessions/`, `reviews/`) in the student's Obsidian vault or cloud-synced study folder.

### Step 2: Check prerequisites (`git` and `uv`)
Check whether `git` and `uv` are installed:
- macOS: `brew install uv` (or `curl -LsSf https://astral.sh/uv/install.sh | sh`)
- Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

`uv` manages Python `>= 3.12` automatically (the repo pins `3.13` in `.python-version`).

### Step 3: Clone and install dependencies
Clone into a local code directory (do not overwrite an existing checkout):

```bash
git clone https://github.com/kenanwienberg/md-study-engine.git ~/Developer/md-study-engine
cd ~/Developer/md-study-engine
uv sync
uv run pytest -q
```

Verify all tests pass before continuing.

### Step 4: Initialize the study data folder and `config.toml`
Run the built-in initializer (never overwrites existing files) and persist `config.toml` to the platform-appropriate config location (`platformdirs`):

```bash
uv run python -c '
from pathlib import Path
from mock_exam_server.config import Config, initialize_data_dir, save_config

data_dir = Path("/ABS/PATH/TO/STUDENT/md-study-engine").expanduser()
initialize_data_dir(data_dir)
cfg_path = save_config(Config(data_dir=data_dir, port=8765, timezone="local"))
print("Initialized data_dir:", data_dir)
print("Saved config:", cfg_path)
'
```

This creates (without overwriting existing files):
- `quizzes/` — where you (the LLM) and the user put mock exam / quiz `.md` files (subfolders like `quizzes/term-3/security/` are scanned recursively and automatically appear as subject filters in the UI)
- `sessions/` — written **only** by the server
- `reviews/` — where you (the LLM) write grading `.md` files
- `error-types.md` — reusable error-type taxonomy
- `FORMAT.md` — compact format contract for creating quizzes and grading sessions

### Step 5: Optional — generate a first mock exam from the student's notes
If the user pointed you to course notes or PDFs:
1. Read `<data_dir>/FORMAT.md` carefully.
2. Create a balanced mock exam (mix of `mc`, `free`, and `card` questions) under `<data_dir>/quizzes/<subject>/<quiz_id>.md`.
3. Validate it with the CLI validator (must exit `0`!):
   ```bash
   uv run md-study-engine check "<data_dir>"
   ```
   Fix any reported format errors until exit code is `0`.

### Step 6: Start the server and hand off to the user
Start the local server (binds strictly to `127.0.0.1:8765`):

```bash
uv run md-study-engine
```

*(Pass `--no-browser` if starting as a background daemon inside an agent IDE, then tell the user to open `http://127.0.0.1:8765`.)*

Tell the user:
- How to start it next time: double-click `start.command` (macOS), `start.bat` (Windows), `start.sh` (Linux), or run `uv run md-study-engine`.
- Where their Markdown data folder is located so they can open it directly in Obsidian.

---

## 2. Daily Study Loop Rules (for Agents Using an Existing Setup)

### Ownership boundaries (prevent sync conflicts!)
- **Agent writes ONLY:** `quizzes/**/*.md` and `reviews/<session_id>.md` (and `error-types.md` only when explicitly asked).
- **App writes ONLY:** `sessions/<session_id>.md` and `analytics.md`.
- Never edit an existing file in `sessions/`.

### Creating a new quiz / mock exam
1. Always read `<data_dir>/FORMAT.md` first.
2. Use globally unique `quiz_id` and `question_id` (`a-z0-9-`), e.g. `security-01-001`.
3. Place quizzes in subject subfolders such as `quizzes/<term>/<subject>/<quiz_id>.md`.
4. Always validate before finishing:
   ```bash
   uv run md-study-engine check "<data_dir>/quizzes"
   ```

### Grading a submitted session
1. Read `<data_dir>/sessions/<session_id>.md`, `<data_dir>/error-types.md`, and `<data_dir>/FORMAT.md`.
2. Grade every `free` response and every answered `card` response strictly against its `### Solution` and `### Rubric` (`mc` answers are already auto-graded by the app; you may still attach error types and feedback to wrong `mc` answers).
3. Use **only** error-type slugs from `error-types.md`. Propose any new ones under `## New Error Types`.
4. Include 2–5 concrete next steps under `## Recommendations` with trailing backtick tags (e.g. `` `tls` `pki` ``).
5. Write to `<data_dir>/reviews/<session_id>.md` (same filename as the session) and validate:
   ```bash
   uv run md-study-engine check "<data_dir>"
   ```
6. Remind the user to click **Reload folder** in the web UI.

### Generating a targeted follow-up exam from weaknesses
1. Read `<data_dir>/analytics.md` and `<data_dir>/FORMAT.md`.
2. Target the top error types, weakest tags, frequently missed questions, and open recommendations.
3. Save to `<data_dir>/quizzes/<subject>/targeted-<date>.md` and validate with `uv run md-study-engine check`.
