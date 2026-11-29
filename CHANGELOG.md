# Changelog

All notable changes to MII. Versions follow [Semantic Versioning](https://semver.org); a tag `vX.Y.Z`
publishes the matching section below as the GitHub Release.

## [Unreleased]

## [1.0.0] - 2026-11-30

First release: every functional requirement (FR-01 to FR-25) and the release exit criteria of the SRS.

### Added
- Sprint 6 hardening:
  - Playwright end-to-end journeys for every role, with axe accessibility scans of 15 screens.
  - Keyboard-only journeys for the technologist and the radiologist.
  - Schemathesis fuzzing of the inference API.
  - Locust load tests, and `mii.cli seed-demo` for test data.
  - Restore-drill checks (`mii.cli verify-db`).
  - Style-token contrast tests.
  - A test that the decision-support statement is on every screen.
- Security:
  - The session ID is rotated at sign-in and sign-out.
  - The `mii_session` cookie is Secure (production), HttpOnly and SameSite=Lax.
  - CSP and the other security headers are on every response; HSTS in production.
  - `/v1/predict-url` fetches only from allow-listed hosts.
  - Sentry is on, with personal data removed before sending.
- Worklist pages of 50 rows, with **Previous 50** and **Next 50**.
- `/healthz` reports the version. The deploy smoke test checks the version, the headers and the Secure
  cookie.
- `release.yml`: a tag publishes the GitHub Release from this changelog.
- Documentation: user, administrator and developer guides, security (ASVS L1) checklist, testing and
  release report.

### Changed
- The worklist reads plain columns in one query and counts unread High cases with a single `COUNT`.
  With 500 open cases and 20 users, p95 went from 13 s to under 1.5 s.
- The inference API answers unreadable images with 415 instead of 422, and too many images with 400. All
  error answers are documented in its OpenAPI.
- The Atkinson Hyperlegible font is served by MII instead of Google Fonts.

### Fixed
- Accessibility:
  - The page language is now set.
  - Each upload slot's button has its own name, with no control nested inside another.
  - The opacity slider, the zoom buttons and the report impression now have labels.
  - Link and notification colours now meet 4.5:1 contrast.

## [0.5.0] - 2026-11-30

Sprints 1 to 5, merged as pull requests #5 to #10.

### Added
- Sprint 1 (FR-01 to FR-03, FR-20): sign-in, roles, idle lock, lockout, append-only audit log.
- Sprint 2 (FR-04 to FR-06): pseudonymised case registration, upload, quality check, encrypted storage.
- Sprint 3 (FR-07 to FR-11, FR-24): inference service, job queue, per-breast analysis, heat-maps, model
  validation and rollback.
- Sprint 4 (FR-12 to FR-17): worklist, viewer, read-then-reveal, accept and override.
- Sprint 5 (FR-18, FR-19, FR-21 to FR-23, FR-25): PDF reports, history, de-identified exports, user
  administration, two-administrator threshold approval, model card.
