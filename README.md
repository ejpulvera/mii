# MII — Mammographic Implicit Insight (says “M2”)

Risk-triage clinical decision support for screening mammography (IS295a capstone, E. V. Pulvera, UP Cebu).
Version 1.0.0 implements every functional requirement of the SRS (FR-01 to FR-25) and meets its release exit
criteria (see the testing report). Everything is Python. It is a research prototype, not a cleared medical
device: decision support only, pseudonymised data only.

**Documentation:** [user guide](docs/user-guide.md) · [administrator guide](docs/admin-guide.md) ·
[developer guide](docs/developer-guide.md) · [security](docs/security.md) ·
[testing and release report](docs/testing.md) · [changelog](CHANGELOG.md)

| Part | Where it runs | Entry point |
|---|---|---|
| Web app (NiceGUI + FastAPI + Procrastinate worker) | Heroku Basic dyno + Heroku Postgres | `python -m mii.web` |
| Inference service (FastAPI + PyTorch CPU) | Azure Container Apps, scale to zero | `uvicorn mii.inference.api:app` |
| Research notebooks | Paperspace Gradient | `research/` (copy of the baseline code package) |

## Run the tests

```bash
uv pip install -e ".[web,dev]"
pytest --cov=mii
MII_E2E=1 pytest tests/e2e
```

The first `pytest` runs the unit, property, feature, integration and UI tests. The second runs the
end-to-end tests in Chromium with axe accessibility scans; install the browser once with
`playwright install chromium`. Feature files are in `tests/features/`; their steps are in
`tests/step_defs/`. Load tests: see the developer guide.

## The model bundle

The inference service loads a model bundle made by the research notebooks (`releases/<version>.zip`).
Current format: **v4** (notebooks 20-26, `bundle.json` `"format": "mii-bundle-3"`): three fine-tuned CNNs
(EfficientNet-B3, DenseNet121, ResNet-50), BWM-MCDM-selected features, the ICIIBMS classifier head, a
calibrated probability per **breast**, and heat-maps restricted to the breast, scored by `research/mii_v4.py`
on CPU. `POST /v1/predict` takes `file` (one view) and optionally `file2` (the other view of the same breast);
about 5 s for two views on 2 vCPU including heat-maps, peak RAM about 1.7 GB. v3 (`mii_fm.py`) and v2 Keras
bundles still load (v2 needs the optional `inference-v2` extra).

- **Build the app now, before the real model exists:** in the research code package run `bash scripts/smoke_test_v4.sh` (3-4 min, no data, no downloads). It writes `/tmp/mii-smoke-v4/releases/mii-dev-synthetic-v4.zip`, a stand-in bundle with the same format as the real one. Never use it on real cases.
- **Run the service locally:** unzip a bundle, then
  `MII_BUNDLE_DIR=/path/to/bundle MII_INFERENCE_SECRET=dev uvicorn mii.inference.api:app --port 8001`
  The service scores one golden image at start-up (`MII_WARMUP=1`) so the first real request is not slow; `/v1/health` says `warming` until then.
- **Parity test (TC-08/09):** `MII_BUNDLE_DIR=/path/to/bundle pytest tests/golden` must pass for every new bundle.
- **Production:** upload `<version>.zip` to the private `models` container and set `MII_MODEL_VERSION=<version>` on the Container App; it downloads, checks SHA-256 and loads the bundle at start-up. 2 vCPU / 4 GiB is enough for v4 (about 1.7 GB peak, 8.6 s per two-view breast).
- PyTorch is pinned (`torch==2.15.0`, CPU build in the Dockerfile). Keep it on the version in the bundle's `bundle.json` `library_versions`; change it only together with a new bundle and a passing parity test.
- `research/` holds copies of `mii_core.py`, `mii_fm.py` and `mii_v4.py` from the research code (and `cdss_utils.py` for v2 bundles). Copy them again whenever the research code changes.

## Run the web app locally (Sprint 1: sign-in, roles, idle lock, audit log)

```bash
docker compose up -d db
alembic upgrade head
python -m mii.cli create-user --email you@clinic.example --name "Your Name" --role administrator
python -m mii.web
```

Open http://localhost:8080 and sign in. Roles: `technologist`, `radiologist`, `administrator`, `model_developer`.
After 5 wrong passwords an account locks; unlock it with `python -m mii.cli unlock-user --email ...`.
The audit log is append-only: the database itself rejects UPDATE, DELETE and TRUNCATE on `audit_log`.

## Sprint 2: case registration and upload

Technologists open **New case**, register a pseudonymised case (code `PT-YYYY-NNNN`, birth year, exam date,
clinic, optional density) and upload the CC and MLO view of each breast. Each file is checked by its bytes
(DICOM, PNG or JPEG, up to 50 MB), opened fully, and must be at least 896 px on the short side. DICOM files are
stored without patient identifiers or private tags. Every file is encrypted with `MII_FERNET_KEY` before it is
stored. A case becomes **Ready for analysis** once every uploaded image passes.

Images go to Azurite locally, so start it with the database: `docker compose up -d db azurite`.
Without Docker, set `MII_STORAGE_CONNECTION=file:///absolute/path/outside/the/repo` in `.env`.
Without `MII_FERNET_KEY`, a local key is created once in `~/.config/mii/dev-fernet.key`. Production must set it.

## Sprint 3: analysis and model versions

**Run analysis** (technologist) queues the case; the worker inside the web process (Procrastinate, a job
table in PostgreSQL) sends each breast's views to the inference service together, stores the calibrated and
uncalibrated probability, tier, CNN contributions and the heat-maps mapped back onto the original images
(encrypted), and gives the case the higher of its breasts' tiers. A failure is retried up to 3 times, then
the case shows "Analysis failed" with the reason and a **Try again** button.

Only a validated model version scores patients (FR-24). A model developer opens **Model versions** and clicks
**Validate and activate this bundle**: the inference service re-scores its golden set and every probability
must match the notebook within 0.0001. Rollback = point the service at the previous version, then
**Activate (rollback)** it here.

Locally, run both services:

```bash
docker compose up -d db azurite
alembic upgrade head
MII_BUNDLE_DIR=$HOME/mii-bundles/mii-cbis-3.0 MII_INFERENCE_SECRET=dev uvicorn mii.inference.api:app --port 8001
MII_INFERENCE_SECRET=dev python -m mii.web
```

(each `uvicorn` / `python -m mii.web` in its own Terminal tab; `.env` can hold `MII_INFERENCE_SECRET=dev`).

## Sprint 4: worklist, viewer and review

Radiologists land on the **worklist**: High, then Intermediate, then Low, each by probability; Low cases are
never hidden. Filters by tier, status and date, and a search box. A header badge counts unread High cases and
announces new ones within 10 s. **Open** (or Enter) shows the result viewer: the mammogram on a neutral
dark field with the heat-map on the original image (H toggles it; opacity slider; + / − zoom; 1–4 or the
thumbnails switch views), and beside it the calibrated probability against both thresholds, views used, each
CNN's share, feature count and model version. **Accept tier** (A) is one action; **Override** (O) needs a tier,
a BI-RADS category and a reason, and lowering High to Low asks to confirm. **Read-then-reveal** (a personal
setting) hides the result for 10 s or until R. J / K move between cases.

## Sprint 5: reports, history and administration

Radiologists sign a PDF report after a decision. **History** searches finalised cases and shows agreement
with the model. Administrators manage accounts, export de-identified results and the audit log, and change
triage thresholds only with a second administrator's approval. The **Model card** shows the active model's
data, results and limitations.

## Sprint 6: hardening (release 1.0.0)

- End-to-end and keyboard-only journeys, with axe scans of every screen.
- Schemathesis API tests and Locust load tests.
- Session rotation, security headers and self-hosted fonts.
- Sentry with personal data removed, and a restore drill (`python -m mii.cli verify-db`).
- Worklist pages of 50 rows.
- Full documentation.

## Develop in Codespaces

Open the repository in a codespace (`.devcontainer/` installs Python 3.12, uv, Playwright and starts PostgreSQL + Azurite).
Copy `.env.example` to `.env`, then `python -m mii.web` and open port 8080.

## Deploy (GitHub Student Developer Pack, $0)

1. **Heroku** (Student offer: $13/month credit for 24 months): create the app, add `heroku-postgresql:essential-0`, set config vars from `.env.example`, connect the custom domain and enable Automated Certificate Management.
2. **Azure for Students** ($100 credit): create a resource group, a storage account with private `images` and `models` containers, and a Container App `mii-inference` (2 vCPU, 4 GiB, min replicas 0). Set a $5 budget alert.
3. **Sentry** (education plan): create two projects, copy the DSNs to config vars, create a cron monitor for `health.yml`.
4. **GitHub**: add secrets `HEROKU_API_KEY`, `AZURE_CREDENTIALS` and variables `HEROKU_APP`, `AZURE_RG`, `MII_DOMAIN`, `MII_INFERENCE_URL`; protect `main` so `ci` must pass.
5. Set `MII_ENVIRONMENT=production` on both services. This turns on HSTS and the Secure cookie, and makes
   missing secrets an error.
6. Tag a release: `git tag -a v1.0.0 -m "MII 1.0.0"` then `git push origin v1.0.0`. The tag runs
   `release.yml` (GitHub Release) and `deploy.yml` (deploy plus smoke tests). See the administrator guide.

Never commit datasets, weights, bundles, `.env` or patient data.
