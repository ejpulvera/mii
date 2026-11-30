# Changelog

All notable changes to MII. Versions follow [Semantic Versioning](https://semver.org); a tag `vX.Y.Z`
publishes the matching section below as the GitHub Release.

## [Unreleased]

## [1.0.1] - 2026-11-30

### Fixed
- In production, plain `http://` requests are redirected to `https://` (308), keeping the path and query.
- The web app always runs as one worker. Heroku's Python buildpack sets `WEB_CONCURRENCY=2`, which NiceGUI
  refuses, so the first production start crashed.
- The deploy smoke test now waits while the model service is still warming up after a cold start, instead of
  failing on its first `{"status":"warming"}` reply. It also prints what each check received.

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
- A **Keyboard shortcuts** dialog (press ?) on the worklist and the case result.
- Tests: accept without a BI-RADS category is refused; the stat numbers follow the filters; the shortcuts work
  after a filter is used (e2e, with an axe scan of the shortcuts dialog).
- `tests/e2e/test_responsive.py`: at six screen sizes, every screen must load without scrolling sideways, and
  the sidebar must be shown or behind the menu button as expected.

### Changed
- The worklist reads plain columns in one query and counts unread High cases with a single `COUNT`.
  With 500 open cases and 20 users, p95 went from 13 s to under 1.5 s.
- The inference API answers unreadable images with 415 instead of 422, and too many images with 400. All
  error answers are documented in its OpenAPI.
- The Atkinson Hyperlegible font is served by MII instead of Google Fonts.
- Every screen now follows the SRS wireframes (W1–W10), with the same colours, fonts and cards:
  - A floating sidebar replaces the top bar. It has the M2 logo, the role's screens, the unread-High count,
    the decision-support note and the signed-in user.
  - Each screen has a title and subtitle at the top, with its main action on the right.
  - W1 sign-in: a hero panel and a sign-in card.
  - W2 worklist: clickable stat cards, tier chips and pill filters, and aligned table columns. The probability
    bar is filled in the tier's colour. Keyboard hints sit at the bottom, and the list shows 25 rows per page.
  - W3 register: case details and mammograms side by side, with drop tiles that preview each uploaded view.
  - W4 analysis: a progress screen with a step list and the case summary.
  - W5/W5b/W6 case result: the viewer fits the window. Heat-map, opacity and zoom change instantly without
    redrawing. The result panel and the override dialog follow the wireframes, including tier pills with
    shapes.
  - W7 history: a table, the 30-day figures and the case's audit trail as a timeline.
  - W8 model card: four cards, including the performance table and a tier-coloured threshold bar.
  - W9 administration: a users table with avatars and status pills, service health with status marks, and
    audit and results exports.
  - W10 report: an A4 paper preview with the switches beside it.
- Responsive layout. Content is centred and capped in width on large screens. Below 1280 px the side panels
  stack. Below 1024 px the sidebar becomes a drawer opened from a top bar. Below 640 px the viewer's
  thumbnails move to a row.
- Technologists can see the images they uploaded (not heat-maps or results).

- Accepting a tier now needs the radiologist's own BI-RADS category, as an override already did, so every
  reviewed case records it. History shows it under the reader's tier ("BI-RADS not recorded" for reviews
  saved before this change). The override dialog starts with the category already chosen.

### Fixed
- Accessibility:
  - The page language is now set.
  - Each upload slot's button has its own name, with no control nested inside another.
  - The opacity slider, the zoom buttons and the report impression now have labels.
  - Link and notification colours now meet 4.5:1 contrast.
- W2 worklist: the stat cards now count the cases that match the status, date and search filters, and the
  **All N** chip shows the same total. Before, the numbers never changed.
- W2 worklist: J and K move the highlighted row (it stayed on the first row) and scroll it into view, Enter
  opens it, and ? lists the shortcuts.
- Keyboard shortcuts on W2 and W5 kept working only until something was clicked. They now work after a chip,
  a button or a drop-down filter has been used. They still pause while typing or while a dialog or list is open.
- Security job: the sidebar CSS no longer looks like SQL to bandit, and `sentry-sdk` is held below 3 (version 3
  renames the privacy option we set).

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
