"""Inference service (Azure Container Apps): `uvicorn mii.inference.api:app --port 8001`.

Endpoints
  GET  /v1/health           liveness + loaded model version ("warming" while the bundle loads)
  GET  /v1/model            model card of the active bundle (FR-25)
  POST /v1/predict          multipart upload of one mammogram (field `file`), plus optionally the other view of
                            the same breast (field `file2`, v4 bundles) -> probability, tier, contributions, heat-maps
  POST /v1/predict-url      JSON {case_id, image_url, image_url2?}: same, for short-lived signed Blob URLs
  POST /v1/validate         FR-24: re-score the bundle's golden set through this service and compare (minutes)
POST endpoints require the X-MII-Secret header (shared with the web app).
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
    # Load in the background so the container answers health checks during a cold start.
    if os.environ.get("MII_LOAD_SYNC") == "1":
        _load()
    else:
        threading.Thread(target=_load, daemon=True).start()
    yield


app = FastAPI(title="MII inference", version="1.0", lifespan=lifespan)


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


@app.get("/v1/model")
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


@app.post("/v1/validate", dependencies=[Depends(require_secret)])
def validate() -> dict[str, Any]:
    return _model().validate()


@app.post("/v1/predict", dependencies=[Depends(require_secret)])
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
        raise HTTPException(status_code=422, detail="This model scores one image at a time.")
    try:
        return model.predict_files(uploads, with_heatmap=heatmap)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not read this image: {type(exc).__name__}") from exc


class UrlRequest(BaseModel):
    case_id: str
    image_url: HttpUrl
    image_url2: HttpUrl | None = None
    heatmap: bool = True


@app.post("/v1/predict-url", dependencies=[Depends(require_secret)])
def predict_url(req: UrlRequest) -> dict[str, Any]:
    uploads = []
    for url in [req.image_url] + ([req.image_url2] if req.image_url2 else []):
        r = httpx.get(str(url), timeout=60)
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail=f"image download failed ({r.status_code})")
        uploads.append((r.content, str(url).split("?")[0].rsplit("/", 1)[-1]))
    model = _model()
    if len(uploads) > model.max_views:
        raise HTTPException(status_code=422, detail="This model scores one image at a time.")
    return {"case_id": req.case_id, **model.predict_files(uploads, with_heatmap=req.heatmap)}
