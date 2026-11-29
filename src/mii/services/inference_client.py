"""HTTP client for the inference service (Azure Container Apps). Only the web app's worker calls it."""

from __future__ import annotations

from typing import Any

import httpx

from mii.settings import Settings

PREDICT_TIMEOUT = 180.0  # a cold start (image pull + bundle load) can take a couple of minutes (NFR-02)
VALIDATE_TIMEOUT = 900.0  # FR-24: the golden set is scored once per bundle


class InferenceUnavailable(RuntimeError):
    """The service is warming up, unreachable or failed; the job is retried (FR-07)."""


class InferenceClient:
    def __init__(self, base_url: str, secret: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers={"X-MII-Secret": secret}, transport=transport)

    @classmethod
    def from_settings(cls) -> InferenceClient:
        s = Settings()
        return cls(s.inference_url, s.inference_secret)

    def _json(self, r: httpx.Response) -> Any:
        if r.status_code == 503:
            raise InferenceUnavailable(f"inference service not ready: {r.json().get('detail', '')}")
        if r.status_code >= 500:
            raise InferenceUnavailable(f"inference service error {r.status_code}")
        if r.status_code >= 400:
            detail = (
                r.json().get("detail", r.text)
                if r.headers.get("content-type", "").startswith("application/json")
                else r.text
            )
            raise ValueError(f"inference refused the request ({r.status_code}): {detail}")
        return r.json()

    def model(self) -> dict[str, Any]:
        try:
            return dict(self._json(self.http.get("/v1/model", timeout=15)))
        except httpx.HTTPError as exc:
            raise InferenceUnavailable(f"inference service unreachable: {type(exc).__name__}") from exc

    def predict(self, files: list[tuple[str, bytes]]) -> dict[str, Any]:
        """files: (file name with the right extension, bytes) for the views of ONE breast."""
        multipart = {field: (name, data) for field, (name, data) in zip(("file", "file2"), files, strict=False)}
        try:
            return dict(self._json(self.http.post("/v1/predict", files=multipart, timeout=PREDICT_TIMEOUT)))
        except httpx.HTTPError as exc:
            raise InferenceUnavailable(f"inference service unreachable: {type(exc).__name__}") from exc

    def validate(self) -> dict[str, Any]:
        try:
            return dict(self._json(self.http.post("/v1/validate", timeout=VALIDATE_TIMEOUT)))
        except httpx.HTTPError as exc:
            raise InferenceUnavailable(f"inference service unreachable: {type(exc).__name__}") from exc
