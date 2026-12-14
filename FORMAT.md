# Markdown Mock Exam Server – File Format Specification

This document is the authoritative reference for **authors (Obsidian)**, **LLMs**, and the **web server**.
All files use UTF-8 encoding with `\n` (LF) line endings.

**Write ownership:** You / your LLM write into `quizzes/` and `reviews/` (plus optional edits to `error-types.md`). The server only writes into `sessions/` and `analytics.md`.

---

## 1. Question Types & Rendering Rules

| Type | Best For | Exam Mode Rendering | After Submission |
|---|---|---|---|
| `mc` | Facts, comparisons, single or multiple choice | Options shuffled per session (unless `shuffle: no`); multi-select displays "Multiple answers correct"; optional "Guessed / unsure" checkbox | Auto-graded (exact combination required), reveals correct options + `### Explanation` |
| `free` | Case analysis, derivations, structured explanations | Free-text box (`points` required), solution hidden | Your answer + `### Reference Solution` + `### Grading Rubric` -> LLM grades |
| `card` | Flashcard prompts ("Define …", "Explain …") | Short-answer box **in your own words** (default `1 pt`), back stays hidden | Your wording + `### Reference Solution` -> LLM can grade directly |

**Server rendering guarantees:**
- **Strict exam protection:** `### Solution`, `### Rubric`, `### Explanation`, and MC answer keys are **never** sent to the browser while `status: in_progress`.
- **Markdown support:** Bold, italics, lists, blockquotes, tables, and fenced code blocks (```` ``` ```` / `~~~`) are rendered safely; raw HTML/scripts are sanitized.
- **Obsidian wikilinks:** `[[Target|Display]]` and `[[Target]]` render cleanly as display text.
- **Time limits:** `time_min` in frontmatter enables a visible countdown; submitting remains possible after expiration (`overtime_s` is recorded).
- **Custom exam builder:** Quiz-level and question-level `tags` are merged so you can mix custom mock exams across folders, topics, and question types.

---

## 2. Quiz Format (`quizzes/<quiz_id>.md`)

### Rules
- **Frontmatter (required):** `exam: quiz`, `format: 1`, `quiz_id` (`a-z0-9-`, globally unique), `title`. Optional: `tags: [...]`, `time_min: <int>`, `source`. Unknown frontmatter keys are rejected.
- **Questions:** `## <question_id>` (optional ` – Short Title`). `question_id` (`a-z0-9-`) must be **unique across all quiz files** (recommended: `<quiz_id>-001`).
- **Properties directly under `##` (`- key: value`):**
  - `type`: `mc` | `free` | `card` (**required**)
  - `points`: positive number (**required for `free`**, default `1`)
  - `tags`: comma-separated (optional, merged with quiz-level tags)
  - `reference`: e.g. `RFC 9110 §9.3` or `Lecture 4, Slide 12` (optional)
  - `shuffle`: `no` (optional, only valid for `mc`)
- **Allowed `###` subsections** (unknown names such as `### Soluton` raise a validation error):
  - `mc`: `### Question` (required), `### Options` (required), `### Explanation` (optional)
  - `free`: `### Question` (required), `### Solution` (required), `### Rubric` (recommended), `### Explanation` (optional)
  - `card`: `### Question` (required), `### Solution` (required), `### Explanation` (optional)
- **`### Options`:** 2–9 lines `- [ ] ...` / `- [x] ...`, at least one correct (`>1` = multi-select).
- **No `##`/`###` headings** inside question or solution prose outside fenced code blocks (```` ``` ```` / `~~~`).

### Minimal Example
```markdown
---
exam: quiz
format: 1
quiz_id: web-sec-01
title: Web Security Basics
tags: [security, http]
time_min: 15
---

## web-sec-01-001 – Cookie Flags
- type: mc
- tags: cookies, xss
- reference: OWASP Session Management

### Question
Which `Set-Cookie` attribute prevents JavaScript (`document.cookie`) from reading the cookie?

### Options
- [ ] Secure
- [x] HttpOnly
- [ ] SameSite=Strict

### Explanation
`HttpOnly` blocks client-side script access to the cookie.

## web-sec-01-002 – CSRF Defense
- type: free
- points: 3
- tags: csrf, auth
- reference: OWASP CSRF Cheat Sheet

### Question
Name two effective server-side defenses against Cross-Site Request Forgery (CSRF) and explain why each works.

### Solution
1. Synchronizer anti-CSRF tokens validated per session/request.
2. `SameSite=Lax` or `Strict` cookies combined with `Origin`/`Referer` header checks.

### Rubric
- 1 pt per defense accurately named (max 2 pts)
- 1 pt for explaining why a cross-site attacker cannot bypass them

## web-sec-01-003
- type: card
- tags: tls

### Question
Explain in your own words what Perfect Forward Secrecy (PFS) guarantees.

### Solution
Compromising the server's long-term private key does not allow an attacker to decrypt past recorded TLS sessions, because each session uses ephemeral key exchange (ECDHE).
```

---

## 3. Review Format (`reviews/<session_id>.md`)

### Rules
- **Filename:** identical to the session file in `sessions/`.
- **Frontmatter (required):** `exam: review`, `format: 1`, `session_id`, `date` (`YYYY-MM-DD`). Optional: `reviewed_by: Claude`.
- **Sections:**
  - `## Overall` (optional): optional `- points: x / y` + brief overall assessment.
  - `## <answer_id>` (exact ID from the session file, e.g. `2026-12-16_1803_web-sec-01#002`):
    - `- points: <number>` (**required** for `free` and answered `card`, between `0` and `max_points`; optional and ignored for `mc`).
    - `- error_types: slug-a, slug-b` (optional; **only** slugs from `error-types.md`).
    - `### Feedback`: concise, actionable feedback in Markdown.
  - `## Recommendations` (recommended when errors occur): numbered list of concrete next study steps; optional trailing tags in backticks (`` `csrf` `auth` ``).
  - `## Question Corrections` (optional): `- <question_id>: <note>`.
  - `## Suggested Error Types` (optional): `- <slug>: <description>` (suggestions only; do not modify `error-types.md` without asking).

### Minimal Example
```markdown
---
exam: review
format: 1
session_id: 2026-12-16_1803_web-sec-01
reviewed_by: Claude
date: 2026-12-16
---

## Overall
- points: 3 / 5
Core concepts are clear, but justifications lack mechanism details.

## 2026-12-16_1803_web-sec-01#001
- error_types: wrong-reference

### Feedback
`Secure` only enforces HTTPS transport; `HttpOnly` blocks `document.cookie` access.

## 2026-12-16_1803_web-sec-01#002
- points: 2
- error_types: missing-justification

### Feedback
Both defenses named correctly, but missing explanation of why cross-origin attackers cannot read the token (-1 pt).

## 2026-12-16_1803_web-sec-01#003
- points: 1

### Feedback
Clear explanation of ephemeral ECDHE keys protecting past traffic.

## Recommendations
1. Practice explaining *why* each CSRF defense blocks cross-origin requests. `csrf` `auth`
```

---

## 4. Backward Compatibility

For existing vaults created with earlier versions, the server also transparently reads legacy German frontmatter keys (`lernapp: quiz|sitzung|bewertung|fehlertypen`), section names (`### Frage`, `### Lösung`, `### Bewertung`, `### Erklärung`), and folder layouts (`quizze/`, `sitzungen/`, `bewertungen/`, `fehlertypen.md`).
