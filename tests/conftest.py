"""Shared fixtures. `db` gives each test an empty database with the Sprint 1 schema and the append-only triggers.

It always runs on SQLite. It also runs on PostgreSQL when one is available: in CI (MII_ENVIRONMENT=ci with a
postgresql:// MII_DATABASE_URL) or locally when MII_TEST_POSTGRES_URL is set.
"""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine
from sqlmodel import SQLModel

from mii.db import session as dbs
from mii.services import storage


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


def _png(width: int = 896, height: int = 1152, fmt: str = "PNG") -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("L", (width, height), 128).save(out, format=fmt)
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
