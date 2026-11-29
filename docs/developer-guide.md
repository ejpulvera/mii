# Developer guide

## Architecture

| Part | Code | Runs on |
|---|---|---|
| Web app: NiceGUI pages, FastAPI routes, Procrastinate worker | `src/mii/web`, `src/mii/jobs` | Heroku Basic dyno |
| Domain rules, kept free of I/O | `src/mii/domain` | — |
| Services: database, storage, inference client, reports, exports | `src/mii/services` | — |
| Database: SQLModel tables, Alembic migrations, append-only audit triggers | `src/mii/db` | Heroku Postgres |
| Inference service: FastAPI wrapping the research `CDSSPredictor` | `src/mii/inference`, `research/` | Azure Container Apps |

The web app never sees model weights. It sends each breast's CC and MLO views to `POST /v1/predict`. It
stores the calibrated probability, the tier and the heat-maps, encrypted, and the case takes the higher of
its two breasts' tiers.

## Local set-up

```
git clone https://github.com/ejpulvera/mii.git
cd mii
uv venv
source .venv/bin/activate
uv pip install -e ".[web,inference,dev]"
cp .env.example .env
docker compose up -d db azurite
alembic upgrade head
python -m mii.cli create-user --email a@clinic.example --name "A. Lim" --role administrator
python -m mii.web
```

Run the inference service from its Docker image. That image is the parity reference; Apple-silicon resize
differs by about 0.0007:

```
docker build -f docker/inference.Dockerfile -t mii-inference:local .
docker run --rm --platform linux/amd64 -p 8001:8001 -v "$HOME/mii-bundles/mii-cbis-3.0:/bundle:ro" -e MII_BUNDLE_DIR=/bundle -e MII_INFERENCE_SECRET=dev mii-inference:local
```

## Tests

| Kind | Where | Run |
|---|---|---|
| Unit, property (Hypothesis) | `tests/unit`, `tests/property` | `pytest` |
| Feature (Gherkin, pytest-bdd) | `tests/features`, `tests/step_defs` | `pytest` |
| Integration (SQLite and PostgreSQL) | `tests/integration` | `MII_TEST_POSTGRES_URL=postgresql://... pytest` |
| UI (NiceGUI simulated browser) | `tests/ui` | `pytest` |
| API fuzzing (Schemathesis) | `tests/integration/test_inference_api_schema.py` | `pytest` |
| End-to-end, axe accessibility, keyboard-only | `tests/e2e` | `MII_E2E=1 pytest tests/e2e` |
| Golden parity (needs a bundle) | `tests/golden` | `MII_BUNDLE_DIR=... pytest tests/golden` |
| Load (Locust) | `tests/load/locustfile.py` | see below |

The end-to-end tests start the real web app and a stand-in inference service as separate processes. They
drive Chromium through four journeys: model developer, technologist, radiologist and administrator. They
also run an axe scan of every screen and two keyboard-only journeys. Install the browser once with
`playwright install chromium`. On failure, a screenshot and a Playwright trace go to `reports/playwright/`;
open the trace with `playwright show-trace`. All axe findings go to `reports/a11y.json`.

### Load tests (TC-27)

**Inference**, warm. The target is p95 ≤ 30 s per breast on 2 vCPU:

```
MII_BUNDLE_DIR=$HOME/mii-bundles/mii-cbis-3.0 MII_INFERENCE_SECRET=dev locust -f tests/load/locustfile.py InferenceUser --host http://localhost:8001 --headless -u 2 -r 1 -t 5m --csv reports/load-inference
```

**Web**, with 500 open cases and 20 users. The target is p95 ≤ 2 s. Use a scratch database, never
production:

```
python -m mii.cli seed-demo --cases 500 --by t@clinic.example
python tests/load/session_cookie.py http://localhost:8080 r@clinic.example
MII_LOAD_COOKIE='mii_session=...' locust -f tests/load/locustfile.py WebUser --host http://localhost:8080 --headless -u 20 -r 5 -t 3m --csv reports/load-web
```

The second command prints the session cookie to put in `MII_LOAD_COOKIE`. Locust exits with code 1 when a
target is missed.

## Continuous integration

`ci.yml` runs on every pull request. Branch protection requires all five jobs:

1. **quality**: ruff (lint and format) and mypy (strict on `mii.domain` and `mii.services`).
2. **tests**: the whole suite on SQLite and PostgreSQL 16 with Azurite. Coverage must be ≥ 85% overall and
   ≥ 95% for `mii.domain`. JUnit and coverage reports are uploaded.
3. **e2e**: Playwright and axe on PostgreSQL. The reports are uploaded.
4. **security**: bandit (medium and above) and pip-audit.
5. **build**: both Docker images.

Tags `v*.*.*` start `release.yml` (GitHub Release) and `deploy.yml` (Heroku, Azure and smoke tests).
`docs.yml` publishes this site to GitHub Pages.

## Conventions

- Business rules go in `mii.domain` as plain functions with unit tests. Pages call services; services call
  the domain.
- Every schema change is an Alembic migration (`alembic revision -m "..."`), and `alembic check` must be
  clean.
- Every audited action uses `services.audit.record`. The audit table can't be updated or deleted.
- No patient names, ID numbers or dates of birth anywhere: not in code, test data, logs or Sentry.
- UI text follows the style guide. Tiers use a word, a shape and a colour, and the heat-map is described as
  "regions that most influenced the score".
- Each sprint is merged as one pull request from its own branch.
