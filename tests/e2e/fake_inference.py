"""A stand-in inference service for end-to-end tests: `python tests/e2e/fake_inference.py PORT`.

It answers with the same JSON as the real service (FakeInference in tests/conftest.py): right breasts score
0.9289 (High) and left breasts 0.1221 (Low). The real model is checked separately by the golden-parity tests.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import FakeInference  # noqa: E402

fake = FakeInference()


async def answer(request: Request) -> Response:
    body = await request.body()
    forwarded = httpx.Request(request.method, str(request.url), headers=list(request.headers.items()), content=body)
    r = fake.handler(forwarded)
    return Response(r.content, status_code=r.status_code, media_type="application/json")


async def health(_: Request) -> Response:
    return Response(json.dumps({"status": "ok", "model_version": fake.version}), media_type="application/json")


app = Starlette(
    routes=[
        Route("/v1/health", health),
        Route("/v1/model", answer),
        Route("/v1/validate", answer, methods=["POST"]),
        Route("/v1/predict", answer, methods=["POST"]),
    ]
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
