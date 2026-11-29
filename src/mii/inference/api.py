"""Inference service (Azure Container Apps): `uvicorn mii.inference.api:app --port 8001`.

Endpoints
  GET  /v1/health           liveness + loaded model version ("warming" while the bundle loads)
  GET  /v1/model            model card of the active bundle (FR-25)
  POST /v1/predict          multipart upload of one mammogram (field `file`), plus optionally the other view of
                            the same breast (field `file2`, v4 bundles) -> probability, tier, contributions, heat-maps
  POST /v1/predict-url      JSON {case_id, image_url, image_url2?}: same, for short-lived signed Blob URLs
  POST /v1/validate         FR-24: re-score the bundle's golden set through this service and compare (minutes)
POST endpoints require the X-MII-Secret header (shared with the web app).
/v1/predict-url only fetches https URLs on the hosts listed in MII_IMAGE_URL_HOSTS (comma-separated, e.g. the
Blob storage account); it is off when that is empty, so the service can't be used to reach other addresses.
"""

from __future__ import annotations

import os
import secrets
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, HttpUrl

from mii.inference.model import BundleModel, resolve_bundle_dir
from mii.observability import init_sentry
from mii.settings import Settings

_state: dict[str, Any] = {"model": None, "error": None}
MAX_BYTES = 50 * 1024 * 1024


def _load() -> None:
    try:
        model = BundleModel(resolve_bundle_dir())
        if os.environ.get("MII_WARMUP", "1") == "1":
            model.warm_up()
        _state["model"] = model
    except Exception as exc:  # reported by /v1/health; the service stays up so it can say why
        _state["error"] = f"{type(exc).__name__}: {exc}"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_sentry(Settings(), "inference")
    # Load in the background so the container answers health checks during a cold start.
    if os.environ.get("MII_LOAD_SYNC") == "1":
        _load()
    else:
        threading.Thread(target=_load, daemon=True).start()
    yield


app = FastAPI(title="MII inference", version="1.0", lifespan=lifespan)


class Problem(BaseModel):
    """Every error answer: {"detail": "what went wrong, in words"}."""

    detail: str


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI documentation of the error answers an endpoint can give (checked by Schemathesis, TC-29)."""
    text = {
        400: "Too many images for this model",
        401: "Missing or wrong X-MII-Secret",
        403: "Image URL not allowed",
        413: "Empty file, or larger than 50 MB",
        415: "Not a readable mammogram image",
        502: "The image URL could not be downloaded",
        503: "The model is still loading, or failed to load",
    }
    return {c: {"model": Problem, "description": text[c]} for c in codes}


def require_secret(x_mii_secret: str = Header(default="")) -> None:
    expected = os.environ.get("MII_INFERENCE_SECRET", "")
    if not expected or not secrets.compare_digest(x_mii_secret, expected):
        raise HTTPException(status_code=401, detail="missing or wrong service secret")


def _model() -> BundleModel:
    if _state["model"] is None:
        detail = _state["error"] or "model is warming up"
        raise HTTPException(status_code=503, detail=detail)
    return _state["model"]


@app.get("/v1/health")
def health() -> dict[str, Any]:
    m = _state["model"]
    if m is not None:
        return {"status": "ok", "model_version": m.version}
    return {"status": "error" if _state["error"] else "warming", "detail": _state["error"]}


@app.get("/v1/model", responses=_errors(503))
def model_card() -> dict[str, Any]:
    m = _model()
    return {
        "model_version": m.version,
        "format": m.meta.get("format", m.meta.get("framework")),
        "bundle_sha256": m.bundle_sha256,
        "thresholds": m.meta["thresholds"],
        "calibration": m.meta.get("calibration"),
        "model_contributions": m.meta.get("block_importance"),
        "model_card": m.model_card,
    }


@app.post("/v1/validate", dependencies=[Depends(require_secret)], responses=_errors(401, 503))
def validate() -> dict[str, Any]:
    return _model().validate()


@app.post("/v1/predict", dependencies=[Depends(require_secret)], responses=_errors(400, 401, 413, 415, 503))
async def predict(
    file: UploadFile = File(...),  # noqa: B008
    file2: UploadFile | None = File(None),  # noqa: B008
    heatmap: bool = True,
) -> dict[str, Any]:
    uploads = []
    for f in [file] + ([file2] if file2 is not None else []):
        data = await f.read()
        if not data or len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="Upload failed: file is empty or larger than 50 MB.")
        uploads.append((data, f.filename or "upload.png"))
    model = _model()
    if len(uploads) > model.max_views:
        raise HTTPException(status_code=400, detail="This model scores one image at a time.")
    try:
        return model.predict_files(uploads, with_heatmap=heatmap)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=415, detail=f"Could not read this image: {type(exc).__name__}") from exc


class UrlRequest(BaseModel):
    case_id: str
    image_url: HttpUrl
    image_url2: HttpUrl | None = None
    heatmap: bool = True


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in os.environ.get("MII_IMAGE_URL_HOSTS", "").split(",") if h.strip()}


def check_image_url(url: HttpUrl) -> None:
    """Server-side request forgery guard (ASVS 12.6.1)."""
    hosts = allowed_hosts()
    if not hosts:
        raise HTTPException(status_code=403, detail="Fetching images by URL is turned off on this service.")
    if url.scheme != "https" or (url.host or "").lower() not in hosts:
        raise HTTPException(status_code=403, detail="This image URL is not on an allowed storage host.")


@app.post(
    "/v1/predict-url", dependencies=[Depends(require_secret)], responses=_errors(400, 401, 403, 413, 415, 502, 503)
)
def predict_url(req: UrlRequest) -> dict[str, Any]:
    uploads = []
    for url in [req.image_url] + ([req.image_url2] if req.image_url2 else []):
        check_image_url(url)
        r = httpx.get(str(url), timeout=60, follow_redirects=False)
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail=f"image download failed ({r.status_code})")
        if len(r.content) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="Upload failed: file is larger than 50 MB.")
        uploads.append((r.content, str(url).split("?")[0].rsplit("/", 1)[-1]))
    model = _model()
    if len(uploads) > model.max_views:
        raise HTTPException(status_code=400, detail="This model scores one image at a time.")
    try:
        return {"case_id": req.case_id, **model.predict_files(uploads, with_heatmap=req.heatmap)}
    except Exception as exc:
        raise HTTPException(status_code=415, detail=f"Could not read this image: {type(exc).__name__}") from exc
