"""Lightweight Mock Real-Debrid API and HTTP Range file server for deterministic E2E tests."""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self


def _parse_range_header(range_header: str, total_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header (bytes=...) into an inclusive (start, end) tuple."""
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not match or total_size <= 0:
        return None
    start_str, end_str = match.groups()
    if not start_str and not end_str:
        return None
    if not start_str:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, total_size - suffix_len)
        return start, total_size - 1
    start = int(start_str)
    end = int(end_str) if end_str else total_size - 1
    if start >= total_size or end < start:
        return None
    return start, min(end, total_size - 1)


class MockRealDebridServer:
    """Thread-backed mock Real-Debrid REST API and HTTP Range file server."""

    def __init__(
        self,
        files_dir: Path,
        *,
        bind_host: str = "127.0.0.1",
        port: int = 0,
        public_host: str | None = None,
        expected_api_key: str = "test-rd-key",
        magnet_map: dict[str, list[str]] | None = None,
        hoster_map: dict[str, str] | None = None,
        poll_steps: int = 2,
    ) -> None:
        self.files_dir = Path(files_dir)
        self.bind_host = bind_host
        self._requested_port = port
        self.public_host = public_host or ("127.0.0.1" if bind_host == "0.0.0.0" else bind_host)
        self.expected_api_key = expected_api_key
        self.magnet_map = magnet_map or {}
        self.hoster_map = hoster_map or {}
        self.poll_steps = max(1, poll_steps)

        self._lock = threading.Lock()
        self._torrent_seq = 0
        self._torrents: dict[str, dict[str, Any]] = {}
        self.deleted_torrents: set[str] = set()
        self.requests_log: list[tuple[str, str]] = []
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            raise RuntimeError("MockRealDebridServer has not been started")
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{self.public_host}:{self.port}"

    @property
    def rd_base_url(self) -> str:
        return f"{self.base_url}/rest/1.0"

    def _resolve_magnet_files(self, magnet: str) -> list[str]:
        for key, files in self.magnet_map.items():
            if key != "*" and key.lower() in magnet.lower():
                return list(files)
        if "*" in self.magnet_map:
            return list(self.magnet_map["*"])
        return []

    def _resolve_hoster_filename(self, link: str) -> str | None:
        if link.startswith("https://mock-rd.local/d/"):
            parts = urllib.parse.urlparse(link).path.removeprefix("/d/").split("/", 1)
            return urllib.parse.unquote(parts[1]) if len(parts) == 2 else None
        if link in self.hoster_map:
            return self.hoster_map[link]
        basename = Path(urllib.parse.urlparse(link).path).name
        if basename in self.hoster_map:
            return self.hoster_map[basename]
        return None

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_json(self, status: int, payload: Any) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_empty(self, status: int) -> None:
                self.send_response(status)
                if status != 204:
                    self.send_header("Content-Length", "0")
                self.end_headers()

            def _read_form(self) -> dict[str, str]:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8") if length > 0 else ""
                parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
                return {k: v[0] for k, v in parsed.items() if v}

            def _require_auth(self) -> bool:
                expected = f"Bearer {server.expected_api_key}"
                if self.headers.get("Authorization") != expected:
                    self._send_json(401, {"error": "bad_token"})
                    return False
                return True

            def _record(self, path: str) -> None:
                with server._lock:
                    server.requests_log.append((self.command, path))

            def _serve_file(self, rel_path: str, *, send_body: bool) -> None:
                filename = urllib.parse.unquote(rel_path)
                if not filename or filename != Path(filename).name or filename in (".", ".."):
                    self._send_empty(404)
                    return
                target = (server.files_dir / filename).resolve()
                if not target.is_relative_to(server.files_dir.resolve()) or not target.is_file():
                    self._send_empty(404)
                    return

                data = target.read_bytes()
                total = len(data)
                range_hdr = self.headers.get("Range")
                if send_body and range_hdr:
                    byte_range = _parse_range_header(range_hdr, total)
                    if byte_range is None:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    start, end = byte_range
                    chunk = data[start : end + 1]
                    self.send_response(206)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return

                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(total))
                self.end_headers()
                if send_body:
                    self.wfile.write(data)

            def do_HEAD(self) -> None:
                path = urllib.parse.urlparse(self.path).path
                self._record(path)
                if path.startswith("/files/"):
                    self._serve_file(path.removeprefix("/files/"), send_body=False)
                    return
                self._send_empty(404)

            def do_GET(self) -> None:
                path = urllib.parse.urlparse(self.path).path
                self._record(path)
                if path.startswith("/files/"):
                    self._serve_file(path.removeprefix("/files/"), send_body=True)
                    return
                if not path.startswith("/rest/1.0/"):
                    self._send_empty(404)
                    return
                if not self._require_auth():
                    return
                if path == "/rest/1.0/user":
                    self._send_json(
                        200,
                        {
                            "id": 1,
                            "username": "mock-e2e-user",
                            "email": "e2e@progiwell.test",
                            "type": "premium",
                            "expiration": "2099-01-01T00:00:00.000Z",
                        },
                    )
                    return
                if path == "/rest/1.0/torrents":
                    with server._lock:
                        items = [
                            {
                                "id": tid,
                                "hash": torrent.get("hash", ""),
                                "filename": torrent["files"][0],
                                "status": "downloaded" if torrent["polls"] >= server.poll_steps else "downloading",
                            }
                            for tid, torrent in server._torrents.items()
                        ]
                    self._send_json(200, items)
                    return
                if path.startswith("/rest/1.0/torrents/info/"):
                    tid = path.removeprefix("/rest/1.0/torrents/info/")
                    with server._lock:
                        torrent = server._torrents.get(tid)
                        if not torrent:
                            self._send_json(404, {"error": "unknown_resource"})
                            return
                        torrent["polls"] += 1
                        polls = torrent["polls"]
                        files = list(torrent["files"])
                    if polls < server.poll_steps:
                        self._send_json(
                            200,
                            {
                                "id": tid,
                                "status": "downloading",
                                "progress": 50,
                                "speed": 1048576,
                                "seeders": 10,
                                "filename": files[0],
                                "links": [],
                            },
                        )
                        return
                    self._send_json(
                        200,
                        {
                            "id": tid,
                            "status": "downloaded",
                            "progress": 100,
                            "filename": files[0],
                            "links": [f"https://mock-rd.local/d/{tid}/{fn}" for fn in files],
                        },
                    )
                    return
                self._send_json(404, {"error": "unknown_endpoint"})

            def do_POST(self) -> None:
                path = urllib.parse.urlparse(self.path).path
                self._record(path)
                if not path.startswith("/rest/1.0/"):
                    self._send_empty(404)
                    return
                if not self._require_auth():
                    return
                form = self._read_form()
                if path == "/rest/1.0/torrents/addMagnet":
                    magnet = form.get("magnet", "")
                    files = server._resolve_magnet_files(magnet)
                    if not magnet or not files:
                        self._send_json(400, {"error": "magnet_not_mapped"})
                        return
                    hash_match = re.search(r"xt=urn:btih:([a-fA-F0-9]{40})", magnet, re.IGNORECASE)
                    torrent_hash = hash_match.group(1).lower() if hash_match else ""
                    with server._lock:
                        server._torrent_seq += 1
                        tid = f"t_{server._torrent_seq}"
                        server._torrents[tid] = {
                            "files": files,
                            "hash": torrent_hash,
                            "selected": False,
                            "polls": 0,
                        }
                    self._send_json(201, {"id": tid, "uri": f"{server.rd_base_url}/torrents/info/{tid}"})
                    return
                if path.startswith("/rest/1.0/torrents/selectFiles/"):
                    tid = path.removeprefix("/rest/1.0/torrents/selectFiles/")
                    with server._lock:
                        torrent = server._torrents.get(tid)
                        if not torrent:
                            self._send_json(404, {"error": "unknown_resource"})
                            return
                        torrent["selected"] = True
                    self._send_empty(204)
                    return
                if path == "/rest/1.0/unrestrict/link":
                    filename = server._resolve_hoster_filename(form.get("link", ""))
                    if not filename:
                        self._send_json(404, {"error": "hoster_unavailable"})
                        return
                    target = (server.files_dir / filename).resolve()
                    if not target.is_relative_to(server.files_dir.resolve()) or not target.is_file():
                        self._send_json(404, {"error": "file_missing"})
                        return
                    encoded_name = urllib.parse.quote(filename)
                    self._send_json(
                        200,
                        {
                            "id": f"dl_{filename}",
                            "filename": filename,
                            "filesize": target.stat().st_size,
                            "download": f"{server.base_url}/files/{encoded_name}",
                        },
                    )
                    return
                self._send_json(404, {"error": "unknown_endpoint"})

            def do_DELETE(self) -> None:
                path = urllib.parse.urlparse(self.path).path
                self._record(path)
                if not path.startswith("/rest/1.0/"):
                    self._send_empty(404)
                    return
                if not self._require_auth():
                    return
                if path.startswith("/rest/1.0/torrents/delete/"):
                    tid = path.removeprefix("/rest/1.0/torrents/delete/")
                    with server._lock:
                        server._torrents.pop(tid, None)
                        server.deleted_torrents.add(tid)
                    self._send_empty(204)
                    return
                self._send_json(404, {"error": "unknown_endpoint"})

        return Handler

    def start(self) -> MockRealDebridServer:
        class _ReusableHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = _ReusableHTTPServer((self.bind_host, self._requested_port), self._make_handler())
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
