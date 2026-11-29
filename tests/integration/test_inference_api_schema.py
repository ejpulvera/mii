"""Schemathesis property-based API tests of the inference service (TC-29; the API part of NFR-03).

Schemathesis reads the service's OpenAPI document and sends generated requests, valid and invalid, to every
endpoint. Each answer must be documented (status code, content type, JSON schema) and never a server error.
The real model is replaced by a stub, so this checks the HTTP layer; the model itself is checked by TC-09.
"""

from __future__ import annotations

import io
from typing import Any

import pytest

schemathesis = pytest.importorskip("schemathesis")
pytest.importorskip("fastapi")

from hypothesis import HealthCheck, settings  # noqa: E402
from PIL import Image  # noqa: E402
from schemathesis.specs.openapi.checks import positive_data_acceptance  # noqa: E402

from mii.inference import api  # noqa: E402

SECRET = "schema-test-secret"


class StubModel:
    version = "mii-stub"
    bundle_sha256 = "b" * 64
    max_views = 2
    meta = {"format": "mii-bundle-3", "thresholds": {"t_low": 0.165, "t_high": 0.504}}
    model_card = {"name": "MII", "version": "mii-stub"}

    def validate(self) -> dict[str, Any]:
        return {"passed": True, "max_diff": 0.0, "model_version": self.version, "bundle_sha256": self.bundle_sha256,
                "cases": []}  # fmt: skip

    def predict_files(self, uploads: list[tuple[bytes, str]], with_heatmap: bool = True) -> dict[str, Any]:
        for data, _ in uploads:
            Image.open(io.BytesIO(data)).verify()  # anything that isn't an image is refused, as by the real model
        return {"probability_malignant": 0.5, "risk_tier": "Intermediate", "model_version": self.version,
                "n_views": len(uploads), "views": []}  # fmt: skip


@pytest.fixture(autouse=True)
def stub_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MII_INFERENCE_SECRET", SECRET)
    monkeypatch.setenv("MII_LOAD_SYNC", "0")
    monkeypatch.delenv("MII_IMAGE_URL_HOSTS", raising=False)
    monkeypatch.setitem(api._state, "model", StubModel())


schema = schemathesis.openapi.from_asgi("/openapi.json", api.app)


@schema.parametrize()
@settings(max_examples=25, deadline=None, suppress_health_check=list(HealthCheck))
def test_every_endpoint_answers_as_documented(case: Any) -> None:
    # Any bytes match the schema of an upload, but only images are accepted (415), so "schema-valid data must be
    # accepted" can't hold for files; every other check runs.
    case.call_and_validate(headers={"X-MII-Secret": SECRET}, excluded_checks=[positive_data_acceptance])


def test_post_endpoints_refuse_a_missing_secret() -> None:
    from fastapi.testclient import TestClient

    client = TestClient(api.app)
    for path in ("/v1/validate", "/v1/predict", "/v1/predict-url"):
        assert client.post(path).status_code == 401, path
