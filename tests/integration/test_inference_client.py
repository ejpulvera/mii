"""How the web app reacts to the inference service's answers."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.services import models_registry
from mii.services.auth import create_user
from mii.services.inference_client import InferenceClient, InferenceUnavailable


def client(handler: Any) -> InferenceClient:
    return InferenceClient("http://inference.test", "s", transport=httpx.MockTransport(handler))


def test_server_errors_are_retryable() -> None:
    with pytest.raises(InferenceUnavailable, match="error 500"):
        client(lambda r: httpx.Response(500, text="boom")).model()


def test_refusals_are_not_retryable() -> None:
    with pytest.raises(ValueError, match="422.*Could not read"):
        client(lambda r: httpx.Response(422, json={"detail": "Could not read this image"})).predict(
            [("R-CC.png", b"x")]
        )


def test_unreachable_service() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    for call in (lambda c: c.model(), lambda c: c.predict([("R-CC.png", b"x")]), lambda c: c.validate()):
        with pytest.raises(InferenceUnavailable, match="unreachable"):
            call(client(down))


@pytest.mark.usefixtures("db")
def test_same_name_different_files_is_rejected() -> None:
    info = {"model_version": "mii-cbis-3.0", "bundle_sha256": "a" * 64, "thresholds": {"t_low": 0.165, "t_high": 0.504}}
    report = {"passed": True, "max_diff": 0.0, "model_version": "mii-cbis-3.0", "bundle_sha256": "a" * 64}
    with session_scope() as s:
        dev = create_user(
            s, email="d@clinic.example", full_name="D", role=Role.MODEL_DEVELOPER, password="a long developer password"
        )
        assert models_registry.record_validation(s, info, report, by=dev.user_id) is not None
        changed = {**info, "bundle_sha256": "c" * 64}
        assert (
            models_registry.record_validation(s, changed, {**report, "bundle_sha256": "c" * 64}, by=dev.user_id) is None
        )
        with pytest.raises(ValueError, match="not been validated"):
            models_registry.activate(s, "mii-cbis-9.9", by=dev.user_id)
        with pytest.raises(models_registry.ModelNotActive, match="runs mii-cbis-3.0"):
            models_registry.require_active(s, changed)
