"""End-to-end tests in a real browser (TC-28, and the user journeys of every role).

They start the real web app (`python -m mii.web`) and a stand-in inference service as separate processes, then
drive Chromium with Playwright. Run them with:

    MII_E2E=1 pytest tests/e2e

Install the browser once with `playwright install chromium`. They use PostgreSQL when MII_E2E_DATABASE_URL is set
(the analysis then runs on the Procrastinate worker inside the web process, as in production), otherwise SQLite.
Without MII_E2E=1 they are not collected, so the normal test run stays fast.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

if os.environ.get("MII_E2E") != "1":
    collect_ignore_glob = ["test_*.py"]

from cryptography.fernet import Fernet  # noqa: E402
from e2e_support import ACCOUNTS, PASSWORD, ROOT, Live, free_port, wait_for  # noqa: E402
from playwright.sync_api import Browser, Page, Playwright, sync_playwright  # noqa: E402


@pytest.fixture(scope="session")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Live]:
    tmp = tmp_path_factory.mktemp("e2e")
    port, inference_port = free_port(), free_port()
    database = os.environ.get("MII_E2E_DATABASE_URL") or f"sqlite:///{tmp / 'mii.db'}"
    inherited = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "NICEGUI_"))}  # else test mode
    env = {
        **inherited,
        "PYTHONPATH": str(ROOT / "src"),
        "PORT": str(port),
        "MII_ENVIRONMENT": "e2e",
        "MII_DATABASE_URL": database,
        "MII_STORAGE_CONNECTION": f"file://{tmp / 'blobs'}",
        "MII_FERNET_KEY": Fernet.generate_key().decode(),
        "MII_SESSION_SECRET": "e2e-session-secret-" + "x" * 20,
        "MII_INFERENCE_URL": f"http://127.0.0.1:{inference_port}",
        "MII_INFERENCE_SECRET": "test-secret",
        "MII_NEW_PASSWORD": PASSWORD,
        "NICEGUI_STORAGE_PATH": str(tmp / "nicegui"),
    }
    if database.startswith("sqlite"):
        subprocess.run([sys.executable, "-m", "mii.cli", "init-db"], env=env, check=True, cwd=tmp)
    else:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True, cwd=ROOT)
    for email, name, role in ACCOUNTS.values():
        subprocess.run([sys.executable, "-m", "mii.cli", "create-user", "--email", email, "--name", name,
                        "--role", role], env=env, check=True, cwd=tmp)  # fmt: skip

    logs = {k: tmp / f"{k}.log" for k in ("inference", "web")}
    inference = subprocess.Popen(
        [sys.executable, str(Path(__file__).parent / "fake_inference.py"), str(inference_port)],
        env=env, cwd=ROOT, stdout=logs["inference"].open("wb"), stderr=subprocess.STDOUT,
    )  # fmt: skip
    web = subprocess.Popen(
        [sys.executable, "-m", "mii.web"], env=env, cwd=tmp, stdout=logs["web"].open("wb"), stderr=subprocess.STDOUT
    )
    try:
        wait_for(f"http://127.0.0.1:{inference_port}/v1/health", inference, logs["inference"])
        wait_for(f"http://127.0.0.1:{port}/healthz", web, logs["web"])
        yield Live(f"http://127.0.0.1:{port}", tmp, env)
    finally:
        for proc in (web, inference):
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


@pytest.fixture(scope="session")
def playwright_() -> Iterator[Playwright]:
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright_: Playwright) -> Iterator[Browser]:
    executable = os.environ.get("MII_E2E_CHROME")  # a system Chrome instead of Playwright's download
    b = playwright_.chromium.launch(executable_path=executable or None, args=["--no-sandbox"])
    yield b
    b.close()


@pytest.fixture
def page(browser: Browser, live: Live, request: pytest.FixtureRequest) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 1440, "height": 950}, accept_downloads=True, base_url=live.url)
    context.tracing.start(screenshots=True, snapshots=True)
    pg = context.new_page()
    pg.set_default_timeout(20_000)
    yield pg
    failed = getattr(request.node, "rep_call", None) is not None and request.node.rep_call.failed
    out = ROOT / "reports" / "playwright"
    if failed:
        out.mkdir(parents=True, exist_ok=True)
        context.tracing.stop(path=str(out / f"{request.node.name}.zip"))
        pg.screenshot(path=str(out / f"{request.node.name}.png"), full_page=True)
    else:
        context.tracing.stop()
    context.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Iterator[None]:
    outcome = yield
    rep = outcome.get_result()  # type: ignore[attr-defined]
    setattr(item, f"rep_{rep.when}", rep)
