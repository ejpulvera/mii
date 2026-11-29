"""Shared helpers for the end-to-end tests (kept out of conftest.py so test modules can import them)."""

from __future__ import annotations

import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import Page

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "correct horse battery"
ACCOUNTS = {
    "developer": ("d@clinic.example", "D. Reyes", "model_developer"),
    "technologist": ("t@clinic.example", "T. Cruz", "technologist"),
    "radiologist": ("r@clinic.example", "R. Santos", "radiologist"),
    "administrator": ("a@clinic.example", "A. Lim", "administrator"),
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for(url: str, proc: subprocess.Popen[bytes], log: Path, seconds: float = 60) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise RuntimeError(f"{url} exited early:\n{log.read_text()[-3000:]}")
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} did not start:\n{log.read_text()[-3000:]}")


_shade = iter(range(40, 240, 7))


@dataclass
class Live:
    url: str
    tmp: Path
    env: dict[str, str]

    def image(self, name: str) -> Path:
        """A synthetic 896 x 1152 mammogram; the stand-in service scores it by the first letter (R or L)."""
        path = self.tmp / name
        Image.new("L", (896, 1152), next(_shade)).save(path, format="PNG")
        return path


def sign_in(page: Page, who: str) -> None:
    page.goto("/logout")
    page.get_by_label("E-mail").fill(ACCOUNTS[who][0])
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda url: "/login" not in url and "/auth/" not in url)
    page.get_by_role("heading", level=1).wait_for()
