"""Shared helpers for Tier 2 IP-safe live Real-Debrid smoke tests."""

from __future__ import annotations

import base64
import json
import logging
import re
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from app.torrent_utils import extract_magnet_hash

logger = logging.getLogger(__name__)

_HEX_HASH_RE = re.compile(r"^[a-fA-F0-9]{40}$")
_B32_HASH_RE = re.compile(r"^[a-zA-Z2-7]{32}$")


def hex_to_base32_info_hash(hex_hash: str) -> str:
    """Convert a 40-character hex info-hash to an uppercase 32-character base32 hash."""
    cleaned = hex_hash.strip()
    if not _HEX_HASH_RE.fullmatch(cleaned):
        raise ValueError(f"Expected 40-character hex info-hash, got {hex_hash!r}")
    return base64.b32encode(bytes.fromhex(cleaned)).decode("ascii")


def base32_to_hex_info_hash(b32_hash: str) -> str:
    """Convert a 32-character base32 info-hash to a lowercase 40-character hex hash."""
    cleaned = b32_hash.strip()
    if not _B32_HASH_RE.fullmatch(cleaned):
        raise ValueError(f"Expected 32-character base32 info-hash, got {b32_hash!r}")
    return base64.b32decode(cleaned.upper()).hex().lower()


def extract_hex_info_hash(source: str) -> str | None:
    """Extract a normalized 40-character lowercase hex info-hash from a magnet or raw hash."""
    cleaned = source.strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith("magnet:?"):
        return extract_magnet_hash(cleaned)
    if _HEX_HASH_RE.fullmatch(cleaned):
        return cleaned.lower()
    if _B32_HASH_RE.fullmatch(cleaned):
        return base32_to_hex_info_hash(cleaned)
    return None


def build_multipart_torrent_body(
    filename: str,
    content: bytes,
    fields: dict[str, str] | None = None,
) -> tuple[bytes, str]:
    """Encode a multipart/form-data payload for POST /api/upload/torrent."""
    boundary = f"debridhub-{uuid.uuid4().hex}"
    parts: list[bytes] = []

    for name, value in (fields or {}).items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode()
        )

    safe_name = Path(filename).name.replace('"', "")
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            "Content-Type: application/x-bittorrent\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def list_rd_torrents(rd_base_url: str, rd_api_key: str, timeout: float = 15.0) -> list[dict[str, Any]]:
    """List active torrents on Real-Debrid for cleanup diffing."""
    req = urllib.request.Request(
        f"{rd_base_url.rstrip('/')}/torrents",
        headers={"Authorization": f"Bearer {rd_api_key}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data if isinstance(data, list) else []


def delete_rd_torrent(rd_base_url: str, rd_api_key: str, torrent_id: str, timeout: float = 15.0) -> None:
    """Delete a torrent from Real-Debrid by ID."""
    req = urllib.request.Request(
        f"{rd_base_url.rstrip('/')}/torrents/delete/{torrent_id}",
        headers={"Authorization": f"Bearer {rd_api_key}"},
        method="DELETE",
    )
    with urllib.request.urlopen(req, timeout=timeout):
        return


def cleanup_rd_torrents_by_hash(
    rd_base_url: str,
    rd_api_key: str,
    target_hashes: set[str],
    baseline_ids: set[str],
) -> list[str]:
    """Delete newly created Real-Debrid torrents matching any hash in `target_hashes`."""
    normalized = {h.strip().lower() for h in target_hashes if h and h.strip()}
    if not normalized:
        return []

    deleted: list[str] = []
    for item in list_rd_torrents(rd_base_url, rd_api_key):
        tid = str(item.get("id") or "")
        item_hash = str(item.get("hash") or "").strip().lower()
        if not tid or tid in baseline_ids or item_hash not in normalized:
            continue
        try:
            delete_rd_torrent(rd_base_url, rd_api_key, tid)
            deleted.append(tid)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to delete test torrent %s from Real-Debrid: %s", tid, exc)
    return deleted


def check_directory_writable(path: Path) -> None:
    """Verify `path` exists as a directory and supports create/write/unlink."""
    if not path.is_dir():
        raise FileNotFoundError(f"Configured storage directory does not exist: {path}")
    probe = path / f".debrid_hub_write_probe_{uuid.uuid4().hex}"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink(missing_ok=True)


def hub_request(
    cfg: dict[str, Any],
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    """Send an authenticated HTTP request to the target Debrid Hub server and parse JSON."""
    headers: dict[str, str] = {}
    data = raw_body
    if cfg.get("api_auth_key"):
        headers["X-API-Key"] = cfg["api_auth_key"]
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    elif content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{cfg['base_url']}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def wait_for_job(cfg: dict[str, Any], job_id: str, timeout: float = 180.0) -> dict[str, Any]:
    """Poll Debrid Hub until `job_id` completes or raises on failure/timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, job = hub_request(cfg, f"/api/status/{job_id}")
        if job["status"] == "completed":
            return job
        if job["status"] == "failed":
            raise RuntimeError(f"Live job {job_id} failed: {job.get('error')}")
        time.sleep(1.0)
    raise TimeoutError(f"Live job {job_id} timed out after {timeout}s")
