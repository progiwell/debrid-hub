"""Shared Docker/uvicorn + Mock Real-Debrid + Click'n'Load harness for browser E2E tests."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Self

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVER_DIR = REPO_ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from app.torrent_utils import extract_torrent_metadata
from tests.integration.fixtures import create_e2e_fixtures
from tests.integration.mock_rd import MockRealDebridServer


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def detect_lan_ip() -> str:
    """Detect the primary non-loopback IPv4 address for non-localhost Firefox MV3 E2E tests."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def encrypt_cnl_v2(plaintext: str, hex_key: str) -> str:
    """Encrypt URL payload using AES-128-CBC (IV=key) compatible with CNL v2 content scripts."""
    cleaned_key = hex_key.strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", cleaned_key):
        raise ValueError(f"Expected 32-char hex CNL key, got {hex_key!r}")
    script = (
        "const crypto = require('crypto');"
        "const key = Buffer.from(process.argv[1], 'hex');"
        "const cipher = crypto.createCipheriv('aes-128-cbc', key, key);"
        "const out = Buffer.concat([cipher.update(process.argv[2], 'utf8'), cipher.final()]);"
        "process.stdout.write(out.toString('base64'));"
    )
    res = subprocess.run(
        ["node", "-e", script, cleaned_key, plaintext],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def create_sample_torrent(dest: Path, name: str = "e2e_sample.txt") -> tuple[Path, str]:
    """Create a deterministic minimal bencoded .torrent file and return (path, info_hash)."""
    name_bytes = name.encode()
    info_dict = (
        b"d6:lengthi16384e"
        + f"4:name{len(name_bytes)}:".encode()
        + name_bytes
        + b"12:piece lengthi16384e6:pieces20:"
        + (b"\x00" * 20)
        + b"e"
    )
    torrent_bytes = b"d8:announce19:http://tracker.test4:info" + info_dict + b"e"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(torrent_bytes)
    info_hash, _ = extract_torrent_metadata(torrent_bytes)
    return dest, info_hash


def render_cnl_test_page(v2_url: str, plain_url: str, flashgot_url: str, hex_key: str) -> str:
    """Render an HTML page containing CNL v2 encrypted, plaintext, and FlashGot triggers."""
    crypted = encrypt_cnl_v2(v2_url, hex_key)
    fg_href = f"http://127.0.0.1:9666/flashgot?urls={urllib.parse.quote(flashgot_url, safe='')}"
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>CNL E2E</title></head>"
        "<body>"
        "<form id='cnl-v2-form' action='http://127.0.0.1:9666/flash/addcrypted2' method='post'>"
        f"<input type='hidden' name='jk' value=\"function f(){{ return '{hex_key}'; }}\" />"
        f"<input type='hidden' name='crypted' value='{html.escape(crypted, quote=True)}' />"
        "<button type='submit' id='cnl-v2-submit'>CNL v2</button>"
        "</form>"
        "<form id='cnl-plain-form' action='http://127.0.0.1:9666/flash/add' method='post'>"
        f"<textarea name='urls'>{html.escape(plain_url)}</textarea>"
        "<button type='submit' id='cnl-plain-submit'>CNL Plain</button>"
        "</form>"
        f"<a id='cnl-flashgot-link' href='{html.escape(fg_href, quote=True)}'>"
        "<span id='cnl-flashgot-text'>FlashGot Link</span></a>"
        "</body></html>"
    )


class CnlTestServer:
    """Minimal HTTP server serving the Click'n'Load test page for extension content scripts."""

    def __init__(self, html_body: str, bind_host: str = "0.0.0.0") -> None:
        self.html_body = html_body.encode()
        self.bind_host = bind_host
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            raise RuntimeError("CnlTestServer has not been started")
        return int(self._httpd.server_address[1])

    def start(self) -> Self:
        body = self.html_body

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                path = urllib.parse.urlparse(self.path).path
                if path == "/health":
                    self.send_response(200)
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"ok")
                    return
                if path == "/cnl.html":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        class _Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = _Server((self.bind_host, 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def _install_local_aria2_shim(bin_dir: Path, python_exe: str) -> Path:
    """Create a Python fallback aria2c binary for `--local` runs when host aria2c is missing."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim = bin_dir / "aria2c"
    shim.write_text(
        f"#!{python_exe}\n"
        "import sys, pathlib, urllib.parse, urllib.request\n"
        "args = sys.argv[1:]\n"
        "out_dir, out_name, url = '.', '', ''\n"
        "i = 0\n"
        "while i < len(args):\n"
        "    a = args[i]\n"
        "    if a in ('--dir', '-d') and i + 1 < len(args):\n"
        "        out_dir = args[i + 1]; i += 2; continue\n"
        "    if a in ('--out', '-o') and i + 1 < len(args):\n"
        "        out_name = args[i + 1]; i += 2; continue\n"
        "    if a == '--' and i + 1 < len(args):\n"
        "        url = args[i + 1]; break\n"
        "    if a.startswith('http://') or a.startswith('https://'):\n"
        "        url = a\n"
        "    i += 1\n"
        "name = out_name or pathlib.Path(urllib.parse.urlparse(url).path).name or 'download.bin'\n"
        "dest = pathlib.Path(out_dir) / name\n"
        "dest.parent.mkdir(parents=True, exist_ok=True)\n"
        "with urllib.request.urlopen(url, timeout=15) as r:\n"
        "    dest.write_bytes(r.read())\n"
        "print('[#1 100%]', flush=True)\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return bin_dir


def _wait_for_health(url: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    raise RuntimeError(f"Debrid Hub server failed health check at {url}/health")


def main() -> int:
    parser = argparse.ArgumentParser(description="Start browser E2E backend harness.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--docker-image", help="Docker image tag to boot (e.g. debrid-hub:e2e)")
    group.add_argument("--local", action="store_true", help="Run local uvicorn process instead of Docker")
    args = parser.parse_args()

    stop_event = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_a: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_a: stop_event.set())

    with tempfile.TemporaryDirectory(prefix="debrid_ext_e2e_") as tmp_str:
        root = Path(tmp_str)
        files_dir, downloads_dir, config_dir = root / "files", root / "downloads", root / "config"
        downloads_dir.mkdir()
        config_dir.mkdir()
        use_docker = bool(args.docker_image)
        fixtures = create_e2e_fixtures(files_dir, require_rar=use_docker)
        torrent_path, torrent_hash = create_sample_torrent(root / "sample.torrent")

        cnl_v2_url = "https://hoster.test/cnl_v2_sample.txt"
        cnl_plain_url = "https://hoster.test/cnl_plain_sample.txt"
        cnl_flashgot_url = "https://hoster.test/cnl_flashgot_sample.txt"
        magnet_uri = "magnet:?xt=urn:btih:1111111111111111111111111111111111111111&dn=e2emagnet"
        rar_magnet_uri = (
            "magnet:?xt=urn:btih:2222222222222222222222222222222222222222&dn=e2erar"
            if fixtures["rar_parts"]
            else ""
        )
        cnl_hex = bytes(range(16)).hex()
        cnl_html = render_cnl_test_page(cnl_v2_url, cnl_plain_url, cnl_flashgot_url, cnl_hex)

        rd_key = "e2e-rd-key"
        auth_token = os.getenv("E2E_AUTH_TOKEN", "e2e-local-token")
        hub_port = _pick_free_port()
        lan_ip = detect_lan_ip()
        container_name = f"debrid-ext-e2e-{uuid.uuid4().hex[:8]}"
        uvicorn_proc: subprocess.Popen[str] | None = None

        magnet_map = {
            torrent_hash: [fixtures["plain_file"]],
            "e2emagnet": [fixtures["zip_file"]],
            "*": [fixtures["plain_file"]],
        }
        if fixtures["rar_parts"]:
            magnet_map["e2erar"] = list(fixtures["rar_parts"])

        with (
            MockRealDebridServer(
                files_dir=files_dir,
                bind_host="0.0.0.0" if use_docker else "127.0.0.1",
                public_host="host.docker.internal" if use_docker else "127.0.0.1",
                expected_api_key=rd_key,
                hoster_map={
                    cnl_v2_url: fixtures["plain_file"],
                    cnl_plain_url: fixtures["plain_file"],
                    cnl_flashgot_url: fixtures["plain_file"],
                },
                magnet_map=magnet_map,
                poll_steps=1,
            ) as mock_rd,
            CnlTestServer(cnl_html) as cnl_srv,
        ):
            try:
                if use_docker:
                    uid = getattr(os, "getuid", lambda: 1000)() or 1000
                    gid = getattr(os, "getgid", lambda: 1000)() or 1000
                    subprocess.run(
                        [
                            "docker", "run", "-d", "--name", container_name,
                            "--add-host=host.docker.internal:host-gateway",
                            "-p", f"0.0.0.0:{hub_port}:8080",
                            "-v", f"{downloads_dir}:/downloads", "-v", f"{config_dir}:/config",
                            "-e", f"RD_BASE_URL=http://host.docker.internal:{mock_rd.port}/rest/1.0",
                            "-e", f"RD_API_KEY={rd_key}", "-e", f"API_AUTH_KEY={auth_token}",
                            "-e", "UMASK=002", "-e", f"PUID={uid}", "-e", f"PGID={gid}",
                            args.docker_image,
                        ],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                else:
                    env = os.environ.copy()
                    if shutil.which("aria2c") is None:
                        shim_dir = _install_local_aria2_shim(root / "bin", sys.executable)
                        env["PATH"] = f"{shim_dir}{os.pathsep}{env.get('PATH', '')}"
                    env.update({
                        "PYTHONPATH": str(SERVER_DIR),
                        "RD_BASE_URL": mock_rd.rd_base_url,
                        "RD_API_KEY": rd_key,
                        "API_AUTH_KEY": auth_token,
                        "DOWNLOAD_DIR": str(downloads_dir),
                        "CONFIG_FILE": str(config_dir / "settings.json"),
                        "JOBS_DB_PATH": str(config_dir / "jobs.db"),
                        "AUTO_EXTRACT": "true" if shutil.which("7z") else "false",
                    })
                    uvicorn_proc = subprocess.Popen(
                        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(hub_port)],
                        cwd=str(SERVER_DIR),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                _wait_for_health(f"http://127.0.0.1:{hub_port}")
                print(json.dumps({
                    "hub_url": f"http://127.0.0.1:{hub_port}",
                    "hub_lan_url": f"http://{lan_ip}:{hub_port}",
                    "cnl_url": f"http://127.0.0.1:{cnl_srv.port}/cnl.html",
                    "cnl_lan_url": f"http://{lan_ip}:{cnl_srv.port}/cnl.html",
                    "torrent_path": str(torrent_path),
                    "magnet_uri": magnet_uri,
                    "rar_magnet_uri": rar_magnet_uri,
                    "cnl_v2_url": cnl_v2_url,
                    "cnl_plain_url": cnl_plain_url,
                    "cnl_flashgot_url": cnl_flashgot_url,
                    "downloads_dir": str(downloads_dir),
                }), flush=True)
                stop_event.wait()
            except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
                if use_docker:
                    logs = subprocess.run(["docker", "logs", container_name], capture_output=True, text=True, check=False)
                    print(f"Harness failed: {exc}\n{logs.stdout}\n{logs.stderr}", file=sys.stderr)
                elif uvicorn_proc is not None:
                    uvicorn_proc.terminate()
                    out, err = uvicorn_proc.communicate(timeout=3)
                    print(f"Harness failed: {exc}\n{out}\n{err}", file=sys.stderr)
                return 1
            finally:
                if use_docker:
                    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, check=False)
                elif uvicorn_proc is not None and uvicorn_proc.poll() is None:
                    uvicorn_proc.terminate()
                    try:
                        uvicorn_proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        uvicorn_proc.kill()
                        uvicorn_proc.wait(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
