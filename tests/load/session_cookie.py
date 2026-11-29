"""Sign in with a real browser and print the session cookie for the Locust web test:

    python tests/load/session_cookie.py http://localhost:8080 r@clinic.example

The password is read from MII_LOAD_PASSWORD, or asked for. Prints `mii_session=...` for MII_LOAD_COOKIE.
"""

from __future__ import annotations

import getpass
import os
import sys

from playwright.sync_api import sync_playwright


def main(url: str, email: str) -> None:
    password = os.environ.get("MII_LOAD_PASSWORD") or getpass.getpass(f"Password for {email}: ")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("MII_E2E_CHROME") or None)
        page = browser.new_page()
        page.goto(f"{url}/login")
        page.get_by_label("E-mail").fill(email)
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("button", name="Sign out").wait_for()
        cookie = next(c for c in page.context.cookies() if c["name"] == "mii_session")
        print(f"mii_session={cookie['value']}")
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2])
