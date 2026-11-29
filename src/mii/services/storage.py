"""Image storage (NFR-03): every file is Fernet-encrypted by the application before it leaves the process,
then kept in private Azure Blob storage (production), Azurite (local Docker) or a local folder (tests).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet

from mii.settings import Settings

log = logging.getLogger(__name__)
DEV_KEY_FILE = Path.home() / ".config" / "mii" / "dev-fernet.key"


class Backend(Protocol):
    def put(self, name: str, data: bytes) -> str: ...
    def get(self, uri: str) -> bytes: ...
    def delete(self, uri: str) -> None: ...


class FolderBackend:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, uri: str) -> Path:
        path = (self.root / uri.removeprefix("file://")).resolve()
        if self.root not in path.parents:
            raise ValueError("path outside the storage folder")
        return path

    def put(self, name: str, data: bytes) -> str:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return f"file://{name}"

    def get(self, uri: str) -> bytes:
        return self._path(uri).read_bytes()

    def delete(self, uri: str) -> None:
        self._path(uri).unlink(missing_ok=True)


class BlobBackend:  # pragma: no cover - exercised against Azurite/Azure, not in unit tests
    def __init__(self, connection: str, container: str) -> None:
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import BlobServiceClient

        self.container = BlobServiceClient.from_connection_string(connection).get_container_client(container)
        try:
            self.container.create_container()  # private: no public access level is set
        except ResourceExistsError:
            pass

    def put(self, name: str, data: bytes) -> str:
        self.container.upload_blob(name, data, overwrite=True)
        return f"blob://{self.container.container_name}/{name}"

    def get(self, uri: str) -> bytes:
        return bytes(self.container.download_blob(uri.split("/", 3)[3]).readall())

    def delete(self, uri: str) -> None:
        self.container.delete_blob(uri.split("/", 3)[3], delete_snapshots="include")


def fernet_key(settings: Settings) -> bytes:
    """MII_FERNET_KEY in production. Locally, a key is created once in ~/.config/mii so files stay readable."""
    if settings.fernet_key:
        return settings.fernet_key.encode()
    if settings.environment == "production":
        raise RuntimeError("Set MII_FERNET_KEY in production.")
    if not DEV_KEY_FILE.exists():
        DEV_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        DEV_KEY_FILE.write_bytes(Fernet.generate_key())
        DEV_KEY_FILE.chmod(0o600)
        log.warning("Created a local development encryption key at %s", DEV_KEY_FILE)
    return DEV_KEY_FILE.read_bytes().strip()


class ImageStore:
    """Encrypts on the way in, decrypts on the way out. The backend only ever sees ciphertext."""

    def __init__(self, backend: Backend, key: bytes) -> None:
        self.backend = backend
        self.fernet = Fernet(key)

    def put(self, name: str, data: bytes) -> str:
        return self.backend.put(name, self.fernet.encrypt(data))

    def get(self, uri: str) -> bytes:
        return self.fernet.decrypt(self.backend.get(uri))

    def delete(self, uri: str) -> None:
        self.backend.delete(uri)


_store: ImageStore | None = None


def configure(store: ImageStore | None = None) -> ImageStore:
    """Build the store from settings (or install one for tests)."""
    global _store
    if store is None:
        s = Settings()
        backend: Backend
        if s.storage_connection.startswith("file://"):
            backend = FolderBackend(s.storage_connection.removeprefix("file://"))
        else:  # pragma: no cover
            backend = BlobBackend(s.storage_connection, s.image_container)
        store = ImageStore(backend, fernet_key(s))
    _store = store
    return store


def image_store() -> ImageStore:
    return _store if _store is not None else configure()
