---
exam: review
session_id: 2026-12-16_1803_web-sec-01
reviewed_by: Claude
date: 2026-12-16
---

# Review: Web Security Basics (Practice 1)

## Overall
- points: 2 / 5
Core security intuition is present, but token binding and explicit references are missing.

## 2026-12-16_1803_web-sec-01#001
- error_types: wrong-reference

### Feedback
`Secure` only enforces HTTPS transport. Think of `HttpOnly` first whenever preventing JavaScript cookie access.

## 2026-12-16_1803_web-sec-01#002
- points: 2
- error_types: missing-reference, shallow-analysis

### Feedback
Unpredictability and validation mentioned (2/2), but session binding omitted and **Reference missing.**

## Recommendations
1. Write out the full 3-step CSRF token checklist three times with exact OWASP references. `csrf` `auth`
2. Review the difference between `Secure`, `HttpOnly`, and `SameSite` cookie attributes. `cookies`
3. Next quiz: 5 free-text questions comparing XSS vs. CSRF mitigations. `csrf`
