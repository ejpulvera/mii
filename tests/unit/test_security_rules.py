"""TC-29: one-time sign-in tickets, cookie and header settings, Sentry scrubbing, and the SSRF guard."""

from __future__ import annotations

import pytest

from mii.observability import scrub
from mii.web import security


def test_a_ticket_works_once_and_only_for_its_browser() -> None:
    t = security.issue("browser-a", {"user_id": "u1", "role": "radiologist"}, now=100.0)
    assert security.redeem(t, "browser-b", now=101.0) is None  # stolen ticket, other browser
    t = security.issue("browser-a", {"user_id": "u1", "role": "radiologist"}, now=100.0)
    assert security.redeem(t, "browser-a", now=101.0) == {"user_id": "u1", "role": "radiologist"}
    assert security.redeem(t, "browser-a", now=102.0) is None  # replay


def test_a_ticket_expires_after_30_seconds() -> None:
    t = security.issue("browser-a", {"user_id": "u1"}, now=100.0)
    assert security.redeem(t, "browser-a", now=100.0 + security.TICKET_SECONDS + 1) is None


def test_cookie_is_secure_only_in_production() -> None:
    assert security.cookie_options(True)["https_only"] is True
    assert security.cookie_options(False)["https_only"] is False
    assert security.cookie_options(True)["same_site"] == "lax"
    assert security.cookie_options(True)["max_age"] <= 12 * 3600


def test_hsts_only_in_production() -> None:
    assert "Strict-Transport-Security" in security.headers(True)
    assert "Strict-Transport-Security" not in security.headers(False)
    assert "frame-ancestors 'none'" in security.headers(False)["Content-Security-Policy"]
    assert "https:" not in security.CSP  # nothing is loaded from other sites


def test_sentry_events_carry_no_request_data_user_or_variables() -> None:
    event = {
        "request": {
            "url": "https://mii.example/read/abc?t=secret",
            "data": "PT-2026-0001",
            "cookies": "x",
            "headers": {"Cookie": "x"},
            "query_string": "t=secret",
        },  # fmt: skip
        "user": {"email": "r@clinic.example"},
        "exception": {"values": [{"stacktrace": {"frames": [{"function": "f", "vars": {"code": "PT-2026-0001"}}]}}]},
    }
    out = scrub(event)
    assert out["request"] == {"url": "https://mii.example/read/abc"}
    assert "user" not in out
    assert "vars" not in out["exception"]["values"][0]["stacktrace"]["frames"][0]


def test_image_urls_are_refused_unless_the_host_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi import HTTPException
    from pydantic import HttpUrl

    api = pytest.importorskip("mii.inference.api")
    monkeypatch.delenv("MII_IMAGE_URL_HOSTS", raising=False)
    with pytest.raises(HTTPException) as off:
        api.check_image_url(HttpUrl("https://miiblobs.blob.core.windows.net/images/a.png"))
    assert off.value.status_code == 403
    monkeypatch.setenv("MII_IMAGE_URL_HOSTS", "miiblobs.blob.core.windows.net")
    api.check_image_url(HttpUrl("https://miiblobs.blob.core.windows.net/images/a.png"))
    for bad in ("http://miiblobs.blob.core.windows.net/a.png", "https://169.254.169.254/latest/meta-data",
                "https://miiblobs.blob.core.windows.net.evil.example/a.png"):  # fmt: skip
        with pytest.raises(HTTPException):
            api.check_image_url(HttpUrl(bad))


def test_sentry_starts_with_our_privacy_options() -> None:
    """An upgrade that renames an option (sentry-sdk 3 did) must fail here, not when production starts."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from mii.observability import init_sentry
    from mii.settings import Settings

    try:
        assert init_sentry(Settings(sentry_dsn="https://public@o0.ingest.sentry.io/1", environment="ci"), "web")
        options = sentry_sdk.get_client().options
        assert options["send_default_pii"] is False
        assert options["include_local_variables"] is False
        assert options["before_send"] is scrub
    finally:
        sentry_sdk.init()  # no DSN: sends nothing


def test_web_runs_as_one_worker_even_when_heroku_asks_for_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """Heroku's buildpack sets WEB_CONCURRENCY=2; NiceGUI refuses to start with more than one worker."""
    import inspect

    import uvicorn

    from mii.web import app as web_app

    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    assert uvicorn.Config("mii.web.app:app", workers=1).workers == 1  # an explicit value wins over the variable
    assert "workers=1" in inspect.getsource(web_app.main)


def test_plain_http_is_sent_to_https_in_production_only() -> None:
    """Heroku ends TLS at its router and passes X-Forwarded-Proto; http visitors get a permanent redirect."""
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    def page(request: object) -> PlainTextResponse:
        return PlainTextResponse("page")

    def client(production: bool) -> TestClient:
        site = Starlette(routes=[Route("/login", page)])
        site.add_middleware(security.SecurityHeaders, production=production)
        return TestClient(site, base_url="http://mii.example", follow_redirects=False)

    sent = client(True).get("/login?next=/worklist", headers={"X-Forwarded-Proto": "http"})
    assert sent.status_code == 308
    assert sent.headers["location"] == "https://mii.example/login?next=/worklist"
    assert "Strict-Transport-Security" in sent.headers
    assert client(True).get("/login", headers={"X-Forwarded-Proto": "https"}).text == "page"
    assert client(False).get("/login", headers={"X-Forwarded-Proto": "http"}).text == "page"  # local and tests
