# Security (NFR-03, TC-29)

MII aims at OWASP ASVS 4.0 level 1. Each automated check runs in CI on every pull request; the manual items
are re-checked before each release.

## Automated

| Check | Tool | Gate |
|---|---|---|
| Static analysis | bandit `-ll`, ruff `S` rules | no medium or high findings |
| Known-vulnerable dependencies | pip-audit, Dependabot | no findings |
| API behaves as documented under generated input | Schemathesis (inference API) | no server errors, every answer documented |
| Session, cookie and header rules | `tests/ui/test_security_ui.py`, `tests/unit/test_security_rules.py` | pass |
| Role access matrix (every role × every screen and API) | `tests/ui/test_sign_in_ui.py` | pass |
| Audit log append-only | `tests/features/audit.feature`, `verify-db` | pass |

## ASVS level 1 checklist

| ASVS | Requirement | How MII meets it |
|---|---|---|
| 2.1.1–2.1.9 | Passwords of 12–128 characters, no composition rules, any characters | `domain/session_policy.py`, `services/passwords.py` |
| 2.2.1 | Brute-force protection | account locks after 5 failures; generic failure message; equal hashing time for unknown e-mails |
| 2.4.1 | Passwords stored with an approved slow hash | Argon2id (argon2-cffi) |
| 2.5.x | No password hints or secret questions; reset by an administrator | temporary password shown once |
| 3.2.1 | New session ID at sign-in | one-time ticket → `/auth/complete` rotates the ID (`web/security.py`) |
| 3.3.1 | Sign-out ends the session | storage cleared and ID rotated at `/logout` |
| 3.3.2 | Idle timeout | 15 minutes (`MII_SESSION_IDLE_MINUTES`) |
| 3.4.1–3.4.3 | Cookie Secure, HttpOnly, SameSite | `mii_session`: Secure in production, HttpOnly, SameSite=Lax, 12 h |
| 4.1.1–4.1.3 | Access control enforced on the server, least privilege | role re-read from the database on every request; decision table in `domain/access.py` |
| 4.2.1 | No direct object reference across roles | images, heat-maps and reports check the role on every request; refusals and report downloads are audited |
| 5.1.x / 5.2.x | Input validation | uploads checked by their bytes (type, size, decodes, pixel size); patient codes by pattern; PhilHealth-like numbers refused |
| 5.3.x | Output encoding | NiceGUI escapes text; the one HTML worklist row escapes codes |
| 7.1.1 | No credentials or patient data in logs | Sentry `before_send` drops request bodies, cookies, headers, query strings, users and local variables |
| 8.3.x | Sensitive data | images, heat-maps and reports encrypted with Fernet; mammograms served `Cache-Control: no-store` |
| 9.1.1 | TLS everywhere | Heroku ACM certificate; HSTS one year in production |
| 12.6.1 | No server-side request forgery | `/v1/predict-url` only fetches HTTPS URLs on `MII_IMAGE_URL_HOSTS`, without redirects |
| 14.4.x | Security headers | CSP (same origin only), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy` |
| 14.2.x | Dependencies pinned and watched | `pyproject.toml`, Dependabot |

## Known limits

- The CSP allows `'unsafe-inline'` and `'unsafe-eval'` for scripts, because NiceGUI compiles Vue templates in
  the browser. Everything is still limited to MII's own origin.
- Sign-in tickets are kept in the web process's memory. That is fine for one dyno; more dynos would need
  sticky sessions or a shared store.
- Changing `MII_FERNET_KEY` needs every stored file re-encrypted, which MII doesn't do automatically
  (see the administrator guide).
