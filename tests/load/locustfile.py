"""Load and latency tests (TC-27, NFR-02) with Locust. Not part of pytest; run them by hand or from the
manual "load" workflow, against a local Docker stack or the deployed services.

Inference service: p95 time to score one breast (CC + MLO, with heat-maps) must be at most 30 s on 2 vCPU,
once warm. Uses the first golden case of the bundle unless MII_LOAD_CC / MII_LOAD_MLO point to other images.

    locust -f tests/load/locustfile.py InferenceUser --host http://localhost:8001 \
        --headless -u 2 -r 1 -t 5m --csv reports/load-inference

Web app: p95 for the worklist, history and model card pages must be at most 2 s with 20 users (seed 500 cases
first with `python -m mii.cli seed-demo --cases 500`). The pages need a signed-in session: print a cookie with
`python tests/load/session_cookie.py http://localhost:8080 r@clinic.example` and pass it as MII_LOAD_COOKIE.

    locust -f tests/load/locustfile.py WebUser --host http://localhost:8080 \
        --headless -u 20 -r 5 -t 3m --csv reports/load-web

The run exits with code 1 when a target is missed, so a workflow fails visibly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from locust import HttpUser, between, events, task
from locust.env import Environment

TARGETS_MS = {
    ("POST", "/v1/predict"): 30_000,
    ("GET", "/worklist"): 2_000,
    ("GET", "/history"): 2_000,
    ("GET", "/model"): 2_000,
}


def _golden_pair() -> tuple[Path, Path]:
    if os.environ.get("MII_LOAD_CC") and os.environ.get("MII_LOAD_MLO"):
        return Path(os.environ["MII_LOAD_CC"]), Path(os.environ["MII_LOAD_MLO"])
    bundle = Path(os.environ.get("MII_BUNDLE_DIR", ""))
    expected = json.loads((bundle / "golden" / "expected.json").read_text())
    case = (expected["cases"] if isinstance(expected, dict) else expected)[0]
    files = case.get("files", [case.get("file")])
    first, second = (bundle / "golden" / files[0]), (bundle / "golden" / files[-1])
    return first, second


class InferenceUser(HttpUser):
    """A web-app worker sending one breast at a time, as in production."""

    wait_time = between(1, 3)

    def on_start(self) -> None:
        cc, mlo = _golden_pair()
        self.files = {"file": (cc.name, cc.read_bytes()), "file2": (mlo.name, mlo.read_bytes())}
        self.headers = {"X-MII-Secret": os.environ.get("MII_INFERENCE_SECRET", "dev")}
        self.client.get("/v1/health", name="/v1/health")

    @task
    def predict(self) -> None:
        with self.client.post("/v1/predict", files=self.files, headers=self.headers, timeout=180,
                              catch_response=True) as r:  # fmt: skip
            if r.status_code != 200 or "probability_malignant" not in r.text:
                r.failure(f"{r.status_code}: {r.text[:200]}")


class WebUser(HttpUser):
    """A radiologist moving between the worklist, the history and the model card."""

    wait_time = between(2, 5)

    def on_start(self) -> None:
        cookie = os.environ.get("MII_LOAD_COOKIE", "")
        name, _, value = cookie.partition("=")
        if not value:
            raise RuntimeError("Set MII_LOAD_COOKIE=mii_session=... (see tests/load/session_cookie.py)")
        self.client.cookies.set(name, value)

    @task(5)
    def worklist(self) -> None:
        self._page("/worklist")

    @task(2)
    def history(self) -> None:
        self._page("/history")

    @task(1)
    def model_card(self) -> None:
        self._page("/model")

    def _page(self, path: str) -> None:
        with self.client.get(path, name=path, allow_redirects=False, catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"{r.status_code} (signed out? refresh MII_LOAD_COOKIE)")


@events.quitting.add_listener
def check_targets(environment: Environment, **_: object) -> None:
    """Fail the run when a p95 target is missed or more than 1% of requests failed."""
    missed = []
    for (method, name), limit in TARGETS_MS.items():
        entry = environment.stats.entries.get((name, method))
        if entry is None or entry.num_requests == 0:
            continue
        p95 = entry.get_response_time_percentile(0.95)
        print(f"{method} {name}: n={entry.num_requests} p50={entry.median_response_time} ms p95={p95} ms "
              f"(target {limit} ms)")  # fmt: skip
        if p95 > limit:
            missed.append(f"{name} p95 {p95} ms > {limit} ms")
    if environment.stats.total.fail_ratio > 0.01:
        missed.append(f"{environment.stats.total.fail_ratio:.1%} of requests failed")
    if missed:
        print("TARGETS MISSED: " + "; ".join(missed))
        environment.process_exit_code = 1
