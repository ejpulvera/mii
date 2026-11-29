"""Golden-file parity (TC-08, TC-09): the inference service must reproduce the outputs that
research notebook 26 (v4), 14 (v3) or 04 (v2) recorded for the bundle's reference images.

Runs only when a bundle is available:  MII_BUNDLE_DIR=/path/to/unzipped/bundle pytest tests/golden
"""

import json
import os
from pathlib import Path

import pytest

BUNDLE = os.environ.get("MII_BUNDLE_DIR")
pytestmark = pytest.mark.skipif(not BUNDLE, reason="set MII_BUNDLE_DIR to an unzipped model bundle")
ATOL = float(os.environ.get("MII_GOLDEN_ATOL", "1e-4"))


@pytest.fixture(scope="module")
def client():
    meta = json.loads((Path(BUNDLE) / "bundle.json").read_text())
    # v4 bundles ("format": "mii-bundle-3") have no "framework" key; they are PyTorch too.
    is_torch = meta.get("format") == "mii-bundle-3" or meta.get("framework") == "pytorch"
    pytest.importorskip("torch" if is_torch else "tensorflow")
    from fastapi.testclient import TestClient

    os.environ.setdefault("MII_INFERENCE_SECRET", "test-secret")
    os.environ["MII_LOAD_SYNC"] = "1"
    from mii.inference.api import app

    with TestClient(app) as c:
        yield c


def _golden():
    return json.loads((Path(BUNDLE) / "golden" / "expected.json").read_text())


def test_health_reports_bundle_version(client):
    r = client.get("/v1/health").json()
    assert r["status"] == "ok", r
    assert r["model_version"] == _golden()["model_version"]


def test_model_card_served(client):
    body = client.get("/v1/model").json()
    assert set(body["thresholds"]) >= {"t_low", "t_high"}


def test_secret_required(client):
    case = _golden()["cases"][0]
    data = (Path(BUNDLE) / "golden" / case["file"]).read_bytes()
    r = client.post("/v1/predict", files={"file": ("x.png", data)})
    assert r.status_code == 401


@pytest.mark.parametrize("i", range(10))
def test_golden_case_reproduced(client, i):
    cases = _golden()["cases"]
    if i >= len(cases):
        pytest.skip("fewer golden cases in this bundle")
    case = cases[i]
    files = {}
    for field, f in zip(["file", "file2"], case.get("files", [case["file"]]), strict=False):
        files[field] = (Path(f).name, (Path(BUNDLE) / "golden" / f).read_bytes())
    r = client.post("/v1/predict", files=files, headers={"X-MII-Secret": os.environ["MII_INFERENCE_SECRET"]})
    assert r.status_code == 200, r.text
    got = r.json()
    assert abs(got["probability_malignant"] - case["probability_malignant"]) <= ATOL
    assert got["risk_tier"] == case["risk_tier"]
    assert got["heatmap_signature"]["max_row"] == case["heatmap"]["max_row"]
    assert got["heatmap_png_base64"]


def test_views_carry_original_geometry_heatmaps(client):
    case = _golden()["cases"][0]
    files = {
        f: (Path(n).name, (Path(BUNDLE) / "golden" / n).read_bytes())
        for f, n in zip(["file", "file2"], case.get("files", [case["file"]]), strict=False)
    }
    got = client.post("/v1/predict", files=files, headers={"X-MII-Secret": os.environ["MII_INFERENCE_SECRET"]}).json()
    if "views" not in got:
        pytest.skip("not a v4 bundle")
    for view in got["views"]:
        assert view["heatmap_original_png_base64"]
        width, height = view["geometry"]["original_size"]
        x, y, w, h = view["geometry"]["crop_box"]
        assert 0 <= x and 0 <= y and x + w <= width and y + h <= height


def test_validate_endpoint_reproduces_the_golden_set(client):
    r = client.post("/v1/validate", headers={"X-MII-Secret": os.environ["MII_INFERENCE_SECRET"]})
    assert r.status_code == 200
    report = r.json()
    assert report["passed"], report
    assert len(report["bundle_sha256"]) == 64
