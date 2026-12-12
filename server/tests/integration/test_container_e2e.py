"""Tier 1A deterministic Docker container end-to-end integration tests."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Generator
from typing import Any

import pytest

from tests.integration.fixtures import create_e2e_fixtures
from tests.integration.mock_rd import MockRealDebridServer

pytestmark = [
    pytest.mark.container_e2e,
    pytest.mark.skipif(
        os.getenv("RUN_CONTAINER_E2E") != "1",
        reason="Set RUN_CONTAINER_E2E=1 to run Docker container E2E tests",
    ),
]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _docker_logs(container_name: str) -> str:
    res = subprocess.run(["docker", "logs", container_name], capture_output=True, text=True, check=False)
    return f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"


def _api_json(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    api_key: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, Any]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if api_key:
        headers["X-API-Key"] = api_key
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _wait_for_health(base_url: str, container_name: str, timeout: float = 20.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            status, body = _api_json(base_url, "/health", timeout=2.0)
            if status == 200 and body.get("status") == "ok":
                return body
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_error = str(exc)
        time.sleep(0.25)
    pytest.fail(f"Container {container_name} failed health check within {timeout}s ({last_error})\n{_docker_logs(container_name)}")


def _wait_for_job(
    base_url: str,
    job_id: str,
    api_key: str,
    container_name: str,
    timeout: float = 45.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, job = _api_json(base_url, f"/api/status/{job_id}", api_key=api_key, timeout=5.0)
        if job["status"] == "completed":
            return job
        if job["status"] == "failed":
            pytest.fail(f"Job {job_id} failed: {job.get('error')}\n{_docker_logs(container_name)}")
        time.sleep(0.2)
    pytest.fail(f"Job {job_id} timed out after {timeout}s\n{_docker_logs(container_name)}")


@pytest.fixture(scope="module")
def container_env(tmp_path_factory: pytest.TempPathFactory) -> Generator[dict[str, Any], None, None]:
    root = tmp_path_factory.mktemp("debrid_e2e")
    files_dir = root / "files"
    downloads_dir = root / "downloads"
    config_dir = root / "config"
    downloads_dir.mkdir()
    config_dir.mkdir()

    fixtures = create_e2e_fixtures(files_dir, require_rar=True)
    hoster_plain = f"https://hoster.test/{fixtures['plain_file']}"
    hoster_zip = f"https://hoster.test/{fixtures['zip_file']}"

    rd_key = "e2e-test-rd-key"
    auth_key = "e2e-auth-key"
    image = os.getenv("DEBRID_HUB_TEST_IMAGE", "debrid-hub:e2e")
    container_name = f"debrid-hub-e2e-{uuid.uuid4().hex[:8]}"
    host_port = _pick_free_port()
    uid = os.getuid() or 1000
    gid = os.getgid() or 1000

    with MockRealDebridServer(
        files_dir=files_dir,
        bind_host="0.0.0.0",
        port=0,
        public_host="host.docker.internal",
        expected_api_key=rd_key,
        hoster_map={hoster_plain: fixtures["plain_file"], hoster_zip: fixtures["zip_file"]},
        magnet_map={"rarbundle": fixtures["rar_parts"]},
        poll_steps=2,
    ) as mock_server:
        run_cmd = [
            "docker",
            "run",
            "-d",
            "--name",
            container_name,
            "--add-host=host.docker.internal:host-gateway",
            "-p",
            f"127.0.0.1:{host_port}:8080",
            "-v",
            f"{downloads_dir}:/downloads",
            "-v",
            f"{config_dir}:/config",
            "-e",
            f"RD_BASE_URL=http://host.docker.internal:{mock_server.port}/rest/1.0",
            "-e",
            f"RD_API_KEY={rd_key}",
            "-e",
            f"API_AUTH_KEY={auth_key}",
            "-e",
            "UMASK=002",
            "-e",
            f"PUID={uid}",
            "-e",
            f"PGID={gid}",
            image,
        ]
        subprocess.run(run_cmd, check=True, capture_output=True, text=True)
        base_url = f"http://127.0.0.1:{host_port}"
        try:
            _wait_for_health(base_url, container_name)
            yield {
                "base_url": base_url,
                "container_name": container_name,
                "downloads_dir": downloads_dir,
                "config_dir": config_dir,
                "fixtures": fixtures,
                "hoster_plain": hoster_plain,
                "hoster_zip": hoster_zip,
                "mock_server": mock_server,
                "api_key": auth_key,
                "persisted_jobs": {},
            }
        finally:
            subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, check=False)


def test_health_binaries_and_debrid_connection(container_env: dict[str, Any]) -> None:
    status, health = _api_json(container_env["base_url"], "/health")
    assert status == 200
    assert health["status"] == "ok"
    assert health["version"]
    assert health["commit"]

    exec_res = subprocess.run(
        [
            "docker",
            "exec",
            container_env["container_name"],
            "sh",
            "-c",
            "command -v aria2c && command -v unrar && command -v 7z && aria2c --version >/dev/null",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert exec_res.returncode == 0, exec_res.stderr

    status, test_res = _api_json(
        container_env["base_url"],
        "/api/settings/test-debrid",
        method="POST",
        api_key=container_env["api_key"],
    )
    assert status == 200
    assert test_res["ok"] is True
    assert test_res["username"] == "mock-e2e-user"


def test_plain_file_download_and_umask_002(container_env: dict[str, Any]) -> None:
    status, resp = _api_json(
        container_env["base_url"],
        "/api/download",
        method="POST",
        api_key=container_env["api_key"],
        payload={"url": container_env["hoster_plain"], "subfolder": "plain-test"},
    )
    assert status == 202
    _wait_for_job(container_env["base_url"], resp["job_id"], container_env["api_key"], container_env["container_name"])

    output_file = container_env["downloads_dir"] / "plain-test" / container_env["fixtures"]["plain_file"]
    assert output_file.is_file()
    assert output_file.read_text(encoding="utf-8") == container_env["fixtures"]["plain_content"]
    assert bool(stat.S_IMODE(output_file.stat().st_mode) & stat.S_IWGRP) is True


def test_zip_download_7z_extract_and_cleanup(container_env: dict[str, Any]) -> None:
    status, resp = _api_json(
        container_env["base_url"],
        "/api/download",
        method="POST",
        api_key=container_env["api_key"],
        payload={"url": container_env["hoster_zip"], "subfolder": "zip-test"},
    )
    assert status == 202
    job_id = resp["job_id"]
    job = _wait_for_job(container_env["base_url"], job_id, container_env["api_key"], container_env["container_name"])

    zip_dir = container_env["downloads_dir"] / "zip-test"
    extracted_file = zip_dir / container_env["fixtures"]["zip_member"]
    assert extracted_file.is_file()
    assert extracted_file.read_text(encoding="utf-8") == container_env["fixtures"]["zip_content"]
    assert not (zip_dir / container_env["fixtures"]["zip_file"]).exists()
    assert container_env["fixtures"]["zip_member"] in job["extracted_files"]
    container_env["persisted_jobs"]["zip"] = job_id


def test_magnet_multipart_rar_download_unrar_extract_cleanup_and_sse(container_env: dict[str, Any]) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    init_seen = threading.Event()
    stop_stream = threading.Event()

    def _consume_sse() -> None:
        req = urllib.request.Request(f"{container_env['base_url']}/api/status/stream?apiKey={container_env['api_key']}")
        with urllib.request.urlopen(req, timeout=30) as stream:
            current_event = "message"
            for raw_line in stream:
                if stop_stream.is_set():
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event: "):
                    current_event = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    payload = json.loads(line.removeprefix("data: "))
                    events.append((current_event, payload))
                    if current_event == "init":
                        init_seen.set()

    sse_thread = threading.Thread(target=_consume_sse, daemon=True)
    sse_thread.start()
    assert init_seen.wait(timeout=5.0), "SSE stream did not emit initial init event"

    status, resp = _api_json(
        container_env["base_url"],
        "/api/download",
        method="POST",
        api_key=container_env["api_key"],
        payload={
            "url": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=rarbundle",
            "subfolder": "rar-test",
        },
    )
    assert status == 202
    job_id = resp["job_id"]
    job = _wait_for_job(container_env["base_url"], job_id, container_env["api_key"], container_env["container_name"])
    stop_stream.set()
    sse_thread.join(timeout=3.0)

    rar_dir = container_env["downloads_dir"] / "rar-test"
    extracted_file = rar_dir / container_env["fixtures"]["rar_member"]
    assert extracted_file.is_file()
    assert extracted_file.read_text(encoding="utf-8") == container_env["fixtures"]["rar_content"]
    assert not list(rar_dir.glob("split_archive.part*.rar"))
    assert container_env["fixtures"]["rar_member"] in job["extracted_files"]

    job_updates = [p for ev, p in events if ev == "job_update" and p.get("job_id") == job_id]
    assert any(p.get("status") == "completed" for p in job_updates)
    container_env["persisted_jobs"]["rar"] = job_id


def test_sqlite_job_persistence_across_restart(container_env: dict[str, Any]) -> None:
    assert (container_env["config_dir"] / "jobs.db").is_file()
    subprocess.run(["docker", "restart", container_env["container_name"]], check=True, capture_output=True)
    _wait_for_health(container_env["base_url"], container_env["container_name"])

    for kind, expected_member in (
        ("zip", container_env["fixtures"]["zip_member"]),
        ("rar", container_env["fixtures"]["rar_member"]),
    ):
        job_id = container_env["persisted_jobs"][kind]
        status, job = _api_json(
            container_env["base_url"],
            f"/api/status/{job_id}",
            api_key=container_env["api_key"],
        )
        assert status == 200
        assert job["status"] == "completed"
        assert expected_member in job["extracted_files"]


def test_graceful_docker_stop_sigterm_exits_zero(container_env: dict[str, Any]) -> None:
    stop_res = subprocess.run(
        ["docker", "stop", "-t", "10", container_env["container_name"]],
        capture_output=True,
        text=True,
        check=False,
    )
    assert stop_res.returncode == 0, stop_res.stderr

    inspect_res = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.ExitCode}}", container_env["container_name"]],
        capture_output=True,
        text=True,
        check=True,
    )
    assert inspect_res.stdout.strip() == "0"
