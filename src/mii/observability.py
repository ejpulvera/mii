"""Error reporting with Sentry (NFR-08), shared by the web app and the inference service.

Nothing that could identify a patient or a user is sent: no request bodies, cookies, headers, query strings,
local variables or user details. Off when MII_SENTRY_DSN is empty (local development and tests).
"""

from __future__ import annotations

from typing import Any

from mii.settings import Settings

_SCRUB_REQUEST = ("data", "cookies", "headers", "query_string", "env")


def scrub(event: dict[str, Any], _hint: Any = None) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        for key in _SCRUB_REQUEST:
            request.pop(key, None)
        if isinstance(request.get("url"), str):
            request["url"] = request["url"].split("?")[0]
    event.pop("user", None)
    for exc in (event.get("exception") or {}).get("values", []):
        for frame in (exc.get("stacktrace") or {}).get("frames", []):
            frame.pop("vars", None)
    return event


def init_sentry(settings: Settings, service: str) -> bool:
    if not settings.sentry_dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        server_name=f"mii-{service}",
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=0.0,
        before_send=scrub,  # type: ignore[arg-type]
    )
    return True
