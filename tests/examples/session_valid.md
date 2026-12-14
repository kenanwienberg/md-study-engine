---
exam: session
format: 1
session_id: 2026-12-16_1803_web-sec-01
quiz_id: web-sec-01
quiz_title: Web Security Basics (Practice 1)
mode: exam
status: submitted
started_at: 2026-12-16T18:03:12+01:00
submitted_at: 2026-12-16T18:21:40+01:00
time_min: 20
app_version: 0.1.0
---

# Session: Web Security Basics (Practice 1), 2026-12-16 18:03

> [!info] For your LLM
> Grade all answers with `type: free` (MC is already auto-graded and included for context). Write the result in `exam: review` format to `reviews/2026-12-16_1803_web-sec-01.md`. Use only answer IDs from this session and error types from `error-types.md`.

## 2026-12-16_1803_web-sec-01#001
- question_id: web-sec-01-001
- type: mc
- tags: security, http, cookies, xss
- max_points: 1
- reference: OWASP Session Management
- selected: A
- correct: D
- result: incorrect
- duration_s: 21

### Question
A web app issues a session cookie over HTTPS. Which attribute **primarily** prevents client-side JavaScript (`document.cookie`) from reading it?

A. `Secure` (HTTPS transport only)
B. `SameSite=Lax` (cross-site cookie sending)
C. `Path=/` (cookie path scope)
D. `HttpOnly` (blocks script access)

## 2026-12-16_1803_web-sec-01#002
- question_id: web-sec-01-002
- type: free
- tags: security, http, csrf, auth
- max_points: 4
- reference: OWASP CSRF Cheat Sheet
- duration_s: 192

### Question
Name the three core properties of a synchronizer anti-CSRF token and explain how each contributes to protection.

### Answer
> unpredictable token per session
> validated on POST requests
>
> attacker cannot read it from another origin

### Reference Solution
1. **Unpredictable**: high entropy so attackers cannot guess it.
2. **Bound to user session**: prevents an attacker from substituting their own token.
3. **Validated on state-changing requests**: server rejects missing or mismatched tokens.

### Grading Rubric
- 1 pt: unpredictable / high-entropy token
- 1 pt: bound to the user's session

## Summary
- MC: 0 / 1 correct
- Free-text: 1 answer, awaiting review
