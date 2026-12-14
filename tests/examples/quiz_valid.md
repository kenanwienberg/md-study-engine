---
exam: quiz
quiz_id: web-sec-01
title: Web Security Basics (Practice 1)
tags: [security, http]
time_min: 20
source: "[[Web Security - Master Notes]]"
---

# Web Security Basics (Practice 1)

## web-sec-01-001 – Session Cookie Flags
- type: mc
- tags: cookies, xss
- reference: OWASP Session Management

### Question
A web app issues a session cookie over HTTPS. Which attribute **primarily** prevents client-side JavaScript (`document.cookie`) from reading it?

### Options
- [ ] `Secure` (HTTPS transport only)
- [ ] `SameSite=Lax` (cross-site cookie sending)
- [ ] `Path=/` (cookie path scope)
- [x] `HttpOnly` (blocks script access)

### Explanation
`Secure` only restricts transmission to HTTPS and `SameSite` controls cross-site sending. Only `HttpOnly` prevents JavaScript from reading the cookie via `document.cookie`.

## web-sec-01-002 – CSRF Defense
- type: free
- points: 4
- tags: csrf, auth
- reference: OWASP CSRF Cheat Sheet

### Question
Name the three core properties of a synchronizer anti-CSRF token and explain how each contributes to protection.

### Solution
1. **Unpredictable**: high entropy so attackers cannot guess it.
2. **Bound to user session**: prevents an attacker from substituting their own token.
3. **Validated on state-changing requests**: server rejects missing or mismatched tokens.

### Rubric
- 1 pt: unpredictable / high-entropy token
- 1 pt: bound to the user's session
- 1 pt: server-side validation on state-changing requests
- 1 pt: explains why same-origin policy prevents attacker from reading it
- Max 3 pts if reference is omitted

## web-sec-01-003
- type: card
- tags: tls

### Question
What does **Perfect Forward Secrecy (PFS)** guarantee in TLS?

### Solution
Compromising the server's long-term private key does not expose past recorded sessions, because each session derives an ephemeral key via ECDHE.
