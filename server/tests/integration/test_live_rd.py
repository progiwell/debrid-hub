"""Tier 2 IP-safe live Real-Debrid smoke tests (local / NAS host only, never CI)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import threading
import urllib.request
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from app.torrent_utils import create_magnet_from_torrent, extract_torrent_metadata

from tests.integration.live_helpers import (
    build_multipart_torrent_body,
    check_directory_writable,
    cleanup_rd_torrents_by_hash,
    extract_hex_info_hash,
    hex_to_base32_info_hash,
    hub_request,
    list_rd_torrents,
    wait_for_job,
)

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_TESTS") != "1",
        reason="Set RUN_LIVE_TESTS=1 on a home/NAS host to run IP-safe live Real-Debrid tests",
    ),
]


def is_ci_environment() -> bool:
    """Return True when executing inside CI/datacenter runners (blocked for RD IP safety)."""
    return (
        os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true"
        or os.getenv("CI", "").strip().lower() == "true"
    )


@pytest.fixture(scope="module", autouse=True)
def _enforce_ip_safety() -> None:
    if is_ci_environment():
        pytest.fail("Refusing to run live Real-Debrid tests inside CI/datacenter environment (IP-safety policy).")


def _live_cfg() -> dict[str, Any]:
    port = os.getenv("PORT", "38415")
    base_url = os.getenv("DEBRID_HUB_URL", f"http://127.0.0.1:{port}").rstrip("/")
    torrent_path = os.getenv("TEST_TORRENT_PATH", "").strip()
    magnet_uri = os.getenv("TEST_MAGNET_URI", "").strip()
    if not magnet_uri and torrent_path and Path(torrent_path).is_file():
        info_hash, name = extract_torrent_metadata(Path(torrent_path).read_bytes())
        magnet_uri = create_magnet_from_torrent(info_hash, name)
    return {
        "base_url": base_url,
        "api_auth_key": os.getenv("API_AUTH_KEY", "").strip(),
        "rd_api_key": os.getenv("RD_API_KEY", "").strip(),
        "rd_base_url": os.getenv("RD_BASE_URL", "https://api.real-debrid.com/rest/1.0").rstrip("/"),
        "download_path": os.getenv("NAS_DOWNLOAD_PATH", "").strip(),
        "config_path": os.getenv("NAS_CONFIG_PATH", "").strip(),
        "container_name": os.getenv("DOCKER_CONTAINER_NAME", "debrid-hub").strip(),
        "torrent_path": torrent_path,
        "magnet_uri": magnet_uri,
        "hoster_url": os.getenv("TEST_HOSTER_URL", "").strip(),
        "archive_url": os.getenv("TEST_ARCHIVE_URL", "").strip(),
    }


@contextlib.contextmanager
def _cleanup_guard(cfg: dict[str, Any], target_hashes: set[str]) -> Generator[list[str], None, None]:
    if not cfg["rd_api_key"]:
        pytest.skip("Set RD_API_KEY so live test torrents can be cleaned up via Real-Debrid API")
    baseline_ids = {str(t.get("id")) for t in list_rd_torrents(cfg["rd_base_url"], cfg["rd_api_key"])}
    created_jobs: list[str] = []
    try:
        yield created_jobs
    finally:
        for job_id in created_jobs:
            with contextlib.suppress(Exception):
                hub_request(cfg, f"/api/status/{job_id}", method="DELETE")
        cleanup_rd_torrents_by_hash(cfg["rd_base_url"], cfg["rd_api_key"], target_hashes, baseline_ids)


def test_live_health_and_settings() -> None:
    cfg = _live_cfg()
    status, health = hub_request(cfg, "/health")
    assert status == 200
    assert health["status"] == "ok"
    assert health["version"]

    status, settings = hub_request(cfg, "/api/settings")
    assert status == 200
    assert "download_dir" in settings


def test_live_rd_account_validation() -> None:
    cfg = _live_cfg()
    status, res = hub_request(cfg, "/api/settings/test-debrid", method="POST")
    assert status == 200
    assert res["ok"] is True, res.get("message")

    if cfg["rd_api_key"]:
        req = urllib.request.Request(
            f"{cfg['rd_base_url']}/user",
            headers={"Authorization": f"Bearer {cfg['rd_api_key']}"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8")).get("username")


def test_live_storage_write_permissions() -> None:
    cfg = _live_cfg()
    paths = [Path(p) for p in (cfg["download_path"], cfg["config_path"]) if p]
    if not paths:
        pytest.skip("Set NAS_DOWNLOAD_PATH or NAS_CONFIG_PATH to verify host storage permissions")
    for path in paths:
        check_directory_writable(path)


def test_live_runtime_binaries_available() -> None:
    cfg = _live_cfg()
    if shutil.which("docker") and cfg["container_name"]:
        inspect = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Running}}", cfg["container_name"]],
            capture_output=True,
            text=True,
            check=False,
        )
        if inspect.returncode == 0 and inspect.stdout.strip() == "true":
            res = subprocess.run(
                [
                    "docker",
                    "exec",
                    cfg["container_name"],
                    "sh",
                    "-c",
                    "command -v aria2c && command -v unrar && command -v 7z && aria2c --version >/dev/null",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == 0, res.stderr
            return

    missing = [b for b in ("aria2c", "unrar", "7z") if not shutil.which(b)]
    if missing:
        pytest.skip(f"Container {cfg['container_name']} not running and local binaries missing: {missing}")


def test_live_magnet_download_and_sse() -> None:
    cfg = _live_cfg()
    magnet_uri = cfg["magnet_uri"]
    if not magnet_uri:
        pytest.skip("Set TEST_MAGNET_URI or TEST_TORRENT_PATH for live magnet download test")
    info_hash = extract_hex_info_hash(magnet_uri)
    hashes = {info_hash} if info_hash else set()

    events: list[tuple[str, dict[str, Any]]] = []
    init_seen = threading.Event()
    stop_stream = threading.Event()
    stream_url = f"{cfg['base_url']}/api/status/stream"
    if cfg["api_auth_key"]:
        stream_url += f"?apiKey={cfg['api_auth_key']}"

    def _consume_sse() -> None:
        with urllib.request.urlopen(urllib.request.Request(stream_url), timeout=60) as stream:
            current_event = "message"
            for raw_line in stream:
                if stop_stream.is_set():
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event: "):
                    current_event = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    events.append((current_event, json.loads(line.removeprefix("data: "))))
                    if current_event == "init":
                        init_seen.set()

    with _cleanup_guard(cfg, hashes) as created_jobs:
        sse_thread = threading.Thread(target=_consume_sse, daemon=True)
        sse_thread.start()
        assert init_seen.wait(timeout=10.0), "SSE stream did not emit initial init event"

        subfolder = f"_live_smoke_{uuid.uuid4().hex[:8]}"
        status, resp = hub_request(
            cfg,
            "/api/download",
            method="POST",
            payload={"url": magnet_uri, "subfolder": subfolder, "source": "live-smoke"},
        )
        assert status == 202
        created_jobs.append(resp["job_id"])
        job = wait_for_job(cfg, resp["job_id"])
        stop_stream.set()
        sse_thread.join(timeout=3.0)
        assert job["completed_files"] >= 1
        assert any(ev == "job_update" and p.get("job_id") == resp["job_id"] and p.get("status") == "completed" for ev, p in events)


def test_live_raw_info_hash_hex_and_base32() -> None:
    cfg = _live_cfg()
    hex_hash = extract_hex_info_hash(cfg["magnet_uri"]) if cfg["magnet_uri"] else None
    if not hex_hash:
        pytest.skip("Set TEST_MAGNET_URI or TEST_TORRENT_PATH for live raw info-hash test")
    b32_hash = hex_to_base32_info_hash(hex_hash)
    subfolder = f"_live_smoke_{uuid.uuid4().hex[:8]}"

    with _cleanup_guard(cfg, {hex_hash}) as created_jobs:
        for raw_hash in (hex_hash, b32_hash):
            status, resp = hub_request(
                cfg,
                "/api/download",
                method="POST",
                payload={"url": raw_hash, "subfolder": subfolder, "source": "live-smoke"},
            )
            assert status == 202
            assert resp["link_type"] == "magnet"
            created_jobs.append(resp["job_id"])
            wait_for_job(cfg, resp["job_id"])


def test_live_torrent_file_upload() -> None:
    cfg = _live_cfg()
    torrent_path = Path(cfg["torrent_path"]) if cfg["torrent_path"] else None
    if not torrent_path or not torrent_path.is_file():
        pytest.skip("Set TEST_TORRENT_PATH to a tiny legal .torrent file for upload test")
    content = torrent_path.read_bytes()
    info_hash, _ = extract_torrent_metadata(content)
    subfolder = f"_live_smoke_{uuid.uuid4().hex[:8]}"
    body, content_type = build_multipart_torrent_body(
        torrent_path.name,
        content,
        fields={"subfolder": subfolder, "source": "live-smoke"},
    )

    with _cleanup_guard(cfg, {info_hash}) as created_jobs:
        status, resp = hub_request(
            cfg,
            "/api/upload/torrent",
            method="POST",
            raw_body=body,
            content_type=content_type,
        )
        assert status == 202
        assert resp["link_type"] == "torrent"
        created_jobs.append(resp["job_id"])
        job = wait_for_job(cfg, resp["job_id"])
        assert job["completed_files"] >= 1


def test_live_hoster_unrestrict_optional() -> None:
    cfg = _live_cfg()
    if not cfg["hoster_url"]:
        pytest.skip("Set TEST_HOSTER_URL to test direct hoster unrestrict & download")
    subfolder = f"_live_smoke_{uuid.uuid4().hex[:8]}"
    with _cleanup_guard(cfg, set()) as created_jobs:
        status, resp = hub_request(
            cfg,
            "/api/download",
            method="POST",
            payload={"url": cfg["hoster_url"], "subfolder": subfolder, "source": "live-smoke"},
        )
        assert status == 202
        assert resp["link_type"] == "hoster"
        created_jobs.append(resp["job_id"])
        wait_for_job(cfg, resp["job_id"])


def test_live_archive_extraction_optional() -> None:
    cfg = _live_cfg()
    if not cfg["archive_url"]:
        pytest.skip("Set TEST_ARCHIVE_URL to test live archive download & extraction")
    info_hash = extract_hex_info_hash(cfg["archive_url"])
    hashes = {info_hash} if info_hash else set()
    subfolder = f"_live_smoke_{uuid.uuid4().hex[:8]}"
    with _cleanup_guard(cfg, hashes) as created_jobs:
        status, resp = hub_request(
            cfg,
            "/api/download",
            method="POST",
            payload={"url": cfg["archive_url"], "subfolder": subfolder, "source": "live-smoke"},
        )
        assert status == 202
        created_jobs.append(resp["job_id"])
        job = wait_for_job(cfg, resp["job_id"])
        assert len(job["extracted_files"]) >= 1
