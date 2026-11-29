# Testing and release report

This page follows the test plan (SRS section 13): how each test case is automated, and the results for
release 1.0.0 (Sprint 6, 30 Nov 2026).

## Traceability: test cases to tests

| TC | Requirement | Automated in |
|---|---|---|
| TC-01 | FR-01 sign-in | `auth.feature`, `tests/ui/test_sign_in_ui.py` |
| TC-02 | FR-02 role access matrix | `tests/unit/test_access.py`, `test_sign_in_ui.py` (every role × every screen and API) |
| TC-03 | FR-03 idle lock, lockout | `auth.feature`, `tests/unit/test_session_policy.py`, `test_sign_in_ui.py` |
| TC-04 | FR-04 pseudonymous identifier | `case.feature`, `patient_code.feature`, `tests/unit/test_validators.py` |
| TC-05 | FR-05 file types and size | `upload.feature`, `tests/unit/test_images.py` |
| TC-06 | FR-06 quality check | `upload.feature`, `tests/unit/test_images.py`, `tests/ui/test_intake_ui.py` |
| TC-07 | FR-07 status transitions and retry | `analysis.feature`, `tests/ui/test_analysis_ui.py` |
| TC-08 | FR-08 canvas and mask equal the notebook | `tests/golden/test_parity.py` (with the bundle) |
| TC-09 | FR-09, NFR-09 golden parity within 1e-4, checksums | `tests/golden/test_parity.py`, `build` job |
| TC-10 | FR-10 tier boundaries, case tier | `triage.feature`, `tests/property/test_triage_properties.py`, `tests/unit/test_triage.py` |
| TC-11 | FR-11 heat-map stored and aligned | `analysis.feature`, `tests/inference/test_heatmap_geometry.py` |
| TC-12 | FR-12 worklist order | `worklist.feature`, `triage.feature`, `tests/unit/test_worklist_rules.py` |
| TC-13 | FR-13 filters | `worklist.feature`, `tests/ui/test_reading_ui.py` |
| TC-14 | FR-14 notification within 10 s | `worklist.feature`, `test_reading_ui.py` |
| TC-15 | FR-15 viewer controls | `tests/ui/test_reading_ui.py`, `tests/e2e/test_journey.py` |
| TC-16 | FR-16 fields match the stored result | `result.feature` |
| TC-17 | FR-17 override validation | `review.feature`, `tests/unit/test_review_rules.py`, `tests/e2e/test_keyboard.py` |
| TC-18 | FR-18 PDF content and time | `reports.feature`, `tests/e2e/test_journey.py` |
| TC-19 | FR-19 search on 10,000 cases ≤ 2 s | `reports.feature` |
| TC-20 | FR-20 audit completeness, append-only | `audit.feature`, `tests/integration/test_migrations.py` |
| TC-21 | FR-21 de-identified export | `reports.feature`, `tests/integration/test_exports_thresholds.py`, `test_journey.py` |
| TC-22 | FR-22 user management | `admin.feature`, `tests/ui/test_sprint5_ui.py` |
| TC-23 | FR-23 four-eyes threshold approval | `admin.feature`, `tests/unit/test_threshold_rules.py` |
| TC-24 | FR-24 bundle validation and rollback | `analysis.feature`, `tests/ui/test_analysis_ui.py` |
| TC-25 | FR-25, NFR-12 model card | `reports.feature`, `tests/ui/test_sprint5_ui.py` |
| TC-26 | NFR-01 metrics reproduced from the bundle | research code package (notebook 26); not in this repository |
| TC-27 | NFR-02 latency and load | `tests/load/locustfile.py`, `tests/ui/test_worklist_performance.py` |
| TC-28 | NFR-05 axe, keyboard-only, contrast, screen sizes | `tests/e2e/test_journey.py`, `tests/e2e/test_keyboard.py`, `tests/e2e/test_responsive.py`, `tests/unit/test_style_tokens.py` |
| TC-29 | NFR-03 static analysis, dependencies, ASVS L1 | `security` job, `tests/integration/test_inference_api_schema.py`, `test_security_ui.py`, [Security](security.md) |
| TC-30 | NFR-08 restore drill, retry, alert | `tests/integration/test_restore_check.py`, `analysis.feature`, `health.yml` |
| TC-31 | NFR-07 decision-support statement | `tests/ui/test_decision_support_ui.py`, `reports.feature` |
| TC-32 | NFR-11 budget alerts, monthly cost | operations checklist ([Administrator guide](admin-guide.md)) |

## Results for 1.0.0

| Suite | Result |
|---|---|
| Unit, property, feature, integration and UI (SQLite and PostgreSQL 16) | 420 passed, 17 skipped |
| End-to-end in Chromium (SQLite, and PostgreSQL with the worker) | 7 passed on each |
| axe scans (WCAG 2.1 A and AA), 15 screens and dialogs | 0 findings of any impact |
| Keyboard-only journeys (technologist, radiologist) | passed |
| Coverage, lines and branches (web and inference code excluded; covered by UI and e2e tests) | 95.1% overall, 100% `mii.domain` |
| ruff, mypy strict, `alembic check` | clean |
| bandit (medium and above), pip-audit | no findings |
| Schemathesis, inference API (25 generated requests per endpoint) | no server errors; every answer documented |

Of the 17 skipped tests:

- 15 are golden-parity tests that need the model bundle. They run in the inference Docker image with the
  release bundle (`MII_BUNDLE_DIR=/bundle pytest tests/golden`). That run passed 18/18 for `mii-cbis-3.0` on
  linux/amd64.
- 1 is the heat-map geometry test, which needs OpenCV from the inference extra.
- 1 is a TRUNCATE check that exists only on PostgreSQL. It runs in the PostgreSQL pass.

### NFR-02 measurements (TC-27)

| Measure | Target | Result |
|---|---|---|
| Worklist service query, 500 open cases | ≤ 2 s | about 0.05 s |
| Worklist page, 500 open cases, 1 user | ≤ 2 s | about 0.04–0.09 s |
| 20 users, 500 open cases: worklist / history / model card p95 | ≤ 2 s | 0.6–1.4 s / 0.5–1.1 s / 0.3–1.4 s |
| Inference p95 per breast, warm, 2 vCPU, release bundle | ≤ 30 s | to be measured on the Docker image (about 8.6 s on Paperspace) |
| Inference cold start, Azure scale-to-zero | ≤ 120 s | to be measured after the first deployment |

The web figures come from two 90-second Locust runs with 20 users against one web process. Locust ran on
the same 2-vCPU machine, so the numbers are pessimistic.

## Defects found in Sprint 6

Every fix came with a regression test.

| Severity | Defect | Fix |
|---|---|---|
| High | Worklist p95 was 13 s with 500 cases and 20 users. Every row was drawn, the rows were read as ORM objects, and the header badge rebuilt the whole list on every page. | Pages of 50 rows; a single column query; a `COUNT` for the badge; each row drawn as one element. p95 is now under 1.5 s. |
| High | Accessibility: no page language, upload buttons nested in another control and all named "Pick files", unnamed opacity slider, report impression without a label, history links at 3.7:1 contrast, notifications below 4.5:1, unnamed loading bar. | All fixed; 0 axe findings. |
| High | Session ID not rotated at sign-in (ASVS 3.2.1, a known gap from Sprint 1). | One-time ticket and a new ID at sign-in and sign-out. |
| Medium | The worklist read every reviewed case ever, on every visit. | Reviewed cases are read only when the status filter asks for them. |
| Medium | `/v1/predict-url` could fetch any URL (server-side request forgery). The app never used it. | Off unless `MII_IMAGE_URL_HOSTS` allows the host; HTTPS only, no redirects. |
| Medium | `MII_SENTRY_DSN` existed but Sentry was never started, so no errors were reported. | Started in both services, with personal data removed before sending. |
| Low | The font came from Google Fonts, a third-party request from a clinical app. | Font served by MII; CSP allows this origin only. |
| Low | The inference API answered unreadable images with 422, the same code as malformed requests. Its 401, 413 and 503 answers were undocumented. | 415 for unreadable images; every error documented. |

Open defects at release: none critical, none high.

## Exit criteria (SRS 13.6)

| Criterion | Status |
|---|---|
| All FR scenarios pass | met |
| No open critical or high defects | met |
| Coverage ≥ 85% overall, ≥ 95% domain | met (95.1%, 100%) |
| Golden parity passes for the release bundle | met (18/18 in Docker) |
| NFR-02 latency targets met | web met; inference to confirm with the release bundle |
| Zero serious axe violations | met (zero of any impact) |
| Security scans clean | met |
| Smoke tests pass in production | checked by `deploy.yml` on the v1.0.0 tag |

The heuristic review (SRS 13.8) is done by the developer and the adviser on the deployed release. Findings
rated 3 or 4 are logged as high-severity issues.
