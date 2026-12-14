"""Tests for Web Dashboard onboarding marker and browser-aware extension banner."""

from __future__ import annotations

from pathlib import Path

from app.main import app
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_JS = REPO_ROOT / "server" / "app" / "static" / "dashboard.js"

client = TestClient(app)


def test_dashboard_includes_extension_detection_meta_and_banner() -> None:
    """Verify Web Dashboard serves private extension marker and dismissible banner."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert '<meta name="debrid-hub-app" content="1">' in resp.text
    assert 'id="ext-install-banner"' in resp.text
    assert 'data-server-version="' in resp.text
    assert 'id="btn-dismiss-ext-banner"' in resp.text
    assert (
        "https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb"
        in resp.text
    )
    assert '<option value="torbox">TorBox</option>' in resp.text
    assert '<option value="alldebrid">AllDebrid</option>' in resp.text
    assert "Coming Soon" not in resp.text


def test_dashboard_bundle_includes_extension_banner_logic() -> None:
    """Verify compiled dashboard bundle ships extension presence and store links."""
    js = DASHBOARD_JS.read_text(encoding="utf-8")
    assert "debridHubExtension" in js
    assert "debrid-hub-extension-ready" in js
    assert "debrid_hub_version_mismatch_dismissed" in js
    assert (
        "https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb"
        in js
    )
    assert "https://addons.mozilla.org/en-US/firefox/addon/debrid-hub/" in js
