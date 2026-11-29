"""Shared fixtures. `db` gives each test an empty database with the Sprint 1 schema and the append-only triggers.

It always runs on SQLite. It also runs on PostgreSQL when one is available: in CI (MII_ENVIRONMENT=ci with a
postgresql:// MII_DATABASE_URL) or locally when MII_TEST_POSTGRES_URL is set.
"""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine
from sqlmodel import SQLModel

from mii.db import session as dbs
from mii.services import storage

# Tests drive the job queue themselves (in memory) or run analyses inline; never start the PostgreSQL worker.
os.environ["MII_RUN_WORKER"] = "0"


def postgres_url() -> str | None:
    url = os.environ.get("MII_TEST_POSTGRES_URL", "")
    if not url and os.environ.get("MII_ENVIRONMENT") == "ci":
        url = os.environ.get("MII_DATABASE_URL", "")
    return url if url.startswith("postgresql") else None


BACKENDS = ["sqlite"] + (["postgresql"] if postgres_url() else [])


@pytest.fixture(params=BACKENDS)
def db(request: pytest.FixtureRequest, tmp_path: os.PathLike[str]) -> Iterator[Engine]:
    url = f"sqlite:///{tmp_path}/mii.db" if request.param == "sqlite" else postgres_url()
    engine = dbs.configure(url)
    SQLModel.metadata.drop_all(engine)
    dbs.create_all()
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


# NiceGUI's simulated browser (the `user` fixture) for the UI tests in tests/ui.
pytest_plugins = ["nicegui.testing.user_plugin"]


# ---------------------------------------------------------------- Sprint 2: images and storage


@pytest.fixture
def store(tmp_path: Path) -> Iterator[storage.ImageStore]:
    """An encrypted image store in a temporary folder, installed as the app's store."""
    s = storage.configure(storage.ImageStore(storage.FolderBackend(tmp_path / "blobs"), Fernet.generate_key()))
    yield s
    storage._store = None


_shade = iter(range(10_000))


def _png(width: int = 896, height: int = 1152, fmt: str = "PNG") -> bytes:
    """A different grey level on every call, so two views are never byte-identical by accident."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("L", (width, height), 40 + next(_shade) % 200).save(out, format=fmt)
    return out.getvalue()


@pytest.fixture
def make_image() -> Callable[..., bytes]:
    """make_image(width, height, fmt="PNG"|"JPEG") -> file bytes."""
    return _png


@pytest.fixture
def make_dicom() -> Callable[..., bytes]:
    """make_dicom(width, height, laterality="R", view="CC", burned_in=False) -> a DICOM file with identifiers."""

    def build(
        width: int = 896, height: int = 1152, laterality: str = "R", view: str = "CC", burned_in: bool = False
    ) -> bytes:
        import numpy as np
        from pydicom.dataset import FileDataset, FileMetaDataset
        from pydicom.uid import ExplicitVRLittleEndian, generate_uid

        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.1.2"  # digital mammography
        meta.MediaStorageSOPInstanceUID = generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset("x.dcm", {}, file_meta=meta, preamble=b"\0" * 128)
        ds.PatientName = "Dela Cruz^Maria"
        ds.PatientID = "12-345678901-2"
        ds.PatientBirthDate = "19700101"
        ds.InstitutionName = "Example Hospital"
        ds.ReferringPhysicianName = "Santos^Jose"
        ds.add_new(0x00091001, "LO", "private vendor note")
        ds.ImageLaterality = laterality
        ds.ViewPosition = view
        ds.BurnedInAnnotation = "YES" if burned_in else "NO"
        ds.Modality = "MG"
        ds.Rows, ds.Columns = height, width
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 8, 8, 7, 0
        ds.PixelData = np.full((height, width), 100, np.uint8).tobytes()
        out = io.BytesIO()
        ds.save_as(out, enforce_file_format=True)
        return out.getvalue()

    return build


# ---------------------------------------------------------------- Sprint 3: a fake inference service
class FakeInference:
    """Answers like the real service (same JSON), with probabilities chosen per breast (file name R-… / L-…)."""

    def __init__(self) -> None:
        self.version = "mii-cbis-3.0"
        self.sha = "a" * 64
        self.thresholds = {"t_low": 0.165, "t_high": 0.504}
        self.probability = {"R": 0.9289, "L": 0.1221}
        self.fail_next = 0  # answer 503 this many times
        self.validate_passes = True
        self.calls: list[str] = []

    def tier(self, p: float) -> str:
        return "High" if p >= self.thresholds["t_high"] else "Low" if p < self.thresholds["t_low"] else "Intermediate"

    def handler(self, request: Any) -> Any:
        import base64
        import re

        import httpx

        self.calls.append(request.url.path)
        if request.headers.get("X-MII-Secret") != "test-secret":
            return httpx.Response(401, json={"detail": "missing or wrong service secret"})
        if self.fail_next > 0:
            self.fail_next -= 1
            return httpx.Response(503, json={"detail": "model is warming up"})
        info = {
            "model_version": self.version,
            "bundle_sha256": self.sha,
            "thresholds": self.thresholds,
            "calibration": {"a": 1.196, "b": -0.155},
            "model_card": {"name": "MII"},
        }
        if request.url.path == "/v1/model":
            return httpx.Response(200, json=info)
        if request.url.path == "/v1/validate":
            return httpx.Response(
                200,
                json={
                    "passed": self.validate_passes,
                    "max_diff": 0.0 if self.validate_passes else 0.01,
                    "model_version": self.version,
                    "bundle_sha256": self.sha,
                    "cases": [{}] * 10,
                },
            )
        names = re.findall(rb'filename="([^"]+)"', request.content)
        side = names[0].decode()[0]
        p = self.probability[side]
        png = base64.b64encode(_png(64, 80)).decode()
        views = [
            {
                "heatmap_png_base64": png,
                "heatmap_signature": {},
                "heatmap_original_png_base64": png,
                "geometry": {"original_size": [896, 1152], "crop_box": [0, 0, 896, 1152], "flipped": side == "R"},
            }
            for _ in names
        ]
        return httpx.Response(200, json={
            "probability_malignant": p, "probability_uncalibrated": round(p * 0.98, 4), "risk_tier": self.tier(p),
            "thresholds": self.thresholds, "model_version": self.version, "n_views": len(names),
            "model_contributions": {"EfficientNetB3": 0.0406, "DenseNet121": 0.0451, "ResNet50": 0.0210},
            "latency_s": 4.6, "views": views})  # fmt: skip


@pytest.fixture
def fake_inference() -> Iterator[FakeInference]:
    import httpx

    from mii import jobs
    from mii.services.inference_client import InferenceClient

    fake = FakeInference()
    jobs.set_inference(
        InferenceClient("http://inference.test", "test-secret", transport=httpx.MockTransport(fake.handler))
    )
    yield fake
    jobs.set_inference(None)
