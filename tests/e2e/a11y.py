"""axe-core scans (WCAG 2.1 A and AA rules). Serious and critical violations fail the test (TC-28, NFR-05);
every finding, including moderate and minor ones, is written to reports/a11y.json for the test summary report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Page

AXE = Axe()
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
FAIL_ON = {"serious", "critical"}
REPORT = Path(__file__).resolve().parents[2] / "reports" / "a11y.json"
FINDINGS: dict[str, list[dict[str, Any]]] = {}


def _summary(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": v["id"],
        "impact": v["impact"],
        "help": v["help"],
        "nodes": [
            {"target": n["target"], "html": n["html"][:200], "why": n.get("failureSummary", "")[:300]}
            for n in v["nodes"][:5]
        ],  # fmt: skip
    }


def assert_accessible(page: Page, screen: str) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)  # let Quasar finish its transitions
    result = AXE.run(page, options={"runOnly": {"type": "tag", "values": TAGS}})
    violations = [_summary(v) for v in result.response["violations"]]
    FINDINGS[screen] = violations
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(FINDINGS, indent=2))
    bad = [v for v in violations if v["impact"] in FAIL_ON]
    assert not bad, f"{screen}: " + json.dumps(bad, indent=2)
