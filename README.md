# MII — Mammographic Implicit Insight (says “M2”)

Starter repository for the MII risk-triage CDSS (IS295a, E. V. Pulvera). Everything is Python.

| Part | Where it runs | Entry point |
|---|---|---|
| Web app (NiceGUI + FastAPI + Procrastinate worker) | Heroku Basic dyno + Heroku Postgres | `python -m mii.web` |
| Inference service (FastAPI + PyTorch CPU) | Azure Container Apps, scale to zero | `uvicorn mii.inference.api:app` |
| Research notebooks | Paperspace Gradient | `research/` (copy of the baseline code package) |

## Run the tests (works as delivered)

```bash
pip install -e ".[dev]"      # or: uv pip install -e ".[dev]"
pytest --cov=mii             # unit, property (Hypothesis) and feature (pytest-bdd) tests
```

Feature files are in `tests/features/`; their steps are in `tests/step_defs/`.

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

## Develop in Codespaces

Open the repository in a codespace (`.devcontainer/` installs Python 3.12, uv, Playwright and starts PostgreSQL + Azurite).
Copy `.env.example` to `.env`, then `python -m mii.web` and open port 8080.

## Deploy (GitHub Student Developer Pack, $0)

1. **Heroku** (Student offer: $13/month credit for 24 months): create the app, add `heroku-postgresql:essential-0`, set config vars from `.env.example`, connect the custom domain and enable Automated Certificate Management.
2. **Azure for Students** ($100 credit): create a resource group, a storage account with private `images` and `models` containers, and a Container App `mii-inference` (2 vCPU, 4 GiB, min replicas 0). Set a $5 budget alert.
3. **Sentry** (education plan): create two projects, copy the DSNs to config vars, create a cron monitor for `health.yml`.
4. **GitHub**: add secrets `HEROKU_API_KEY`, `AZURE_CREDENTIALS` and variables `HEROKU_APP`, `AZURE_RG`, `MII_DOMAIN`, `MII_INFERENCE_URL`; protect `main` so `ci` must pass.
5. Tag a release: `git tag v0.1.0 && git push --tags` runs `deploy.yml`.

Never commit datasets, weights, bundles, `.env` or patient data.
