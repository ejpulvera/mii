"""NFR-03: images are encrypted by the application before they are stored."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import Fernet, InvalidToken

from mii.services import storage
from mii.settings import Settings


def test_round_trip_and_ciphertext_at_rest(tmp_path: Path) -> None:
    store = storage.ImageStore(storage.FolderBackend(tmp_path), Fernet.generate_key())
    uri = store.put("case/1.png", b"\x89PNG mammogram bytes")
    assert b"mammogram" not in (tmp_path / "case" / "1.png").read_bytes()
    assert store.get(uri) == b"\x89PNG mammogram bytes"
    store.delete(uri)
    assert not (tmp_path / "case" / "1.png").exists()


def test_wrong_key_cannot_read(tmp_path: Path) -> None:
    uri = storage.ImageStore(storage.FolderBackend(tmp_path), Fernet.generate_key()).put("a.png", b"secret")
    with pytest.raises(InvalidToken):
        storage.ImageStore(storage.FolderBackend(tmp_path), Fernet.generate_key()).get(uri)


def test_folder_backend_stays_inside_its_folder(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="outside"):
        storage.FolderBackend(tmp_path / "root").put("../escape.bin", b"x")


def test_configure_from_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MII_STORAGE_CONNECTION", f"file://{tmp_path}")
    monkeypatch.setenv("MII_FERNET_KEY", Fernet.generate_key().decode())
    store = storage.configure()
    assert storage.image_store() is store and store.get(store.put("x.bin", b"abc")) == b"abc"
    storage._store = None


def test_production_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MII_ENVIRONMENT", "production")
    monkeypatch.delenv("MII_FERNET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="MII_FERNET_KEY"):
        storage.fernet_key(Settings(_env_file=None))


def test_local_dev_key_is_created_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage, "DEV_KEY_FILE", tmp_path / "k" / "dev-fernet.key")
    monkeypatch.delenv("MII_FERNET_KEY", raising=False)
    monkeypatch.setenv("MII_ENVIRONMENT", "local")
    first = storage.fernet_key(Settings(_env_file=None))
    assert storage.fernet_key(Settings(_env_file=None)) == first
    Fernet(first)
