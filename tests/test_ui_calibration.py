"""Tests proving `scripts/ui_check.py` catches deliberately broken UI fixtures.

Invariants: the negative calibration anchors share the exact HTTP, DOM, CSS, badge, and
browser-guard assertions used by live runs, so weakening or bypassing any real check makes
`--calibrate` fail rather than stay green silently.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ui_check


def _healthy_dom() -> dict[str, object]:
    """Return a DOM probe dictionary that satisfies every markdown and XSS assertion."""
    return {
        "xss": None,
        "scripts": 0,
        "onerrorAttrs": 0,
        "jsLinks": 0,
        "headings": 1,
        "tables": 1,
        "katexCount": 2,
        "mermaidLoaded": True,
        "mermaidText": "Alpha Beta",
    }


def test_http_asset_calibration_anchors_fail_on_missing_vendor_and_bad_mime() -> None:
    with ui_check._CalibrationServer("healthy") as srv:
        ui_check.check_http_assets(srv.base_url)

    with (
        ui_check._CalibrationServer("missing_vendor") as srv,
        pytest.raises(AssertionError, match="missing vendor asset"),
    ):
        ui_check.check_http_assets(srv.base_url)

    with (
        ui_check._CalibrationServer("bad_mime") as srv,
        pytest.raises(AssertionError, match="invalid JS MIME type"),
    ):
        ui_check.check_http_assets(srv.base_url)


def test_dom_and_css_calibration_assertions_reject_broken_payloads() -> None:
    ui_check.assert_markdown_xss_dom(_healthy_dom())

    xss = _healthy_dom()
    xss["xss"] = 1
    with pytest.raises(AssertionError, match="XSS executed"):
        ui_check.assert_markdown_xss_dom(xss)

    bad_script = _healthy_dom()
    bad_script["scripts"] = 1
    with pytest.raises(AssertionError, match="script tag survived"):
        ui_check.assert_markdown_xss_dom(bad_script)

    ui_check.assert_roster_badges(dict(ui_check.EXPECTED_ROSTER_BADGES))
    bad_badges = dict(ui_check.EXPECTED_ROSTER_BADGES)
    bad_badges["Token-Holder"] = "waiting"
    with pytest.raises(AssertionError, match="Token-Holder"):
        ui_check.assert_roster_badges(bad_badges)

    ui_check.assert_hub_entry_whitespace({"text": "Round 1 starts with a", "ws": "pre-wrap"})
    with pytest.raises(AssertionError, match="normal"):
        ui_check.assert_hub_entry_whitespace({"text": "Round 1 starts with a", "ws": "normal"})

    guard = ui_check.BrowserGuard()
    guard.record(
        {
            "method": "Runtime.consoleAPICalled",
            "params": {"type": "error", "args": [{"value": "calibration-boom"}]},
        }
    )
    with pytest.raises(AssertionError, match="browser guards failed"):
        guard.assert_clean()


def test_ui_check_cli_help_lists_calibrate() -> None:
    run = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "ui_check.py"), "--help"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert "--calibrate" in run.stdout


@pytest.mark.skipif(
    shutil.which("google-chrome") is None, reason="google-chrome not installed"
)
def test_ui_check_calibrate_mode_runs_all_negative_anchors_in_chrome() -> None:
    run = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "ui_check.py"), "--calibrate"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + "\n" + run.stderr
    for label in (
        "missing_vendor_asset",
        "bad_js_mime",
        "xss_unsanitized",
        "wrong_roster_badge",
        "broken_hub_css_whitespace",
        "browser_console_error",
    ):
        assert f"PASS calibrate: {label}" in run.stdout
