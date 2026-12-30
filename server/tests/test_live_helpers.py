"""Offline unit tests for Tier 2 live-smoke helpers and IP-safety CI guard."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tests.integration.live_helpers import (
    base32_to_hex_info_hash,
    build_multipart_torrent_body,
    check_directory_writable,
    cleanup_rd_torrents_by_hash,
    extract_hex_info_hash,
    hex_to_base32_info_hash,
)
from tests.integration.mock_rd import MockRealDebridServer
from tests.integration.test_live_rd import is_ci_environment


def test_hex_and_base32_info_hash_roundtrip() -> None:
    hex_hash = "0123456789abcdef0123456789abcdef01234567"
    b32_hash = hex_to_base32_info_hash(hex_hash)
    assert len(b32_hash) == 32
    assert base32_to_hex_info_hash(b32_hash) == hex_hash

    assert extract_hex_info_hash(f"magnet:?xt=urn:btih:{hex_hash}&dn=test") == hex_hash
    assert extract_hex_info_hash(f"magnet:?xt=urn:btih:{b32_hash}&dn=test") == hex_hash
    assert extract_hex_info_hash(hex_hash.upper()) == hex_hash
    assert extract_hex_info_hash(b32_hash.lower()) == hex_hash
    assert extract_hex_info_hash("https://hoster.test/file.rar") is None

    with pytest.raises(ValueError):
        hex_to_base32_info_hash("short")
    with pytest.raises(ValueError):
        base32_to_hex_info_hash("invalid")


def test_build_multipart_torrent_body() -> None:
    payload = b"d4:infod4:name4:teste4:test"
    body, content_type = build_multipart_torrent_body(
        "../sample.torrent",
        payload,
        fields={"subfolder": "_live_smoke", "source": "live-smoke"},
    )
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="file"; filename="sample.torrent"' in body
    assert b'name="subfolder"' in body
    assert b"_live_smoke" in body
    assert payload in body


def test_cleanup_rd_torrents_by_hash_preserves_baseline_and_deletes_new_matches(tmp_path: Path) -> None:
    target_hash = "0123456789abcdef0123456789abcdef01234567"
    other_hash = "fedcba9876543210fedcba9876543210fedcba98"
    (tmp_path / "sample.txt").write_text("ok", encoding="utf-8")

    with MockRealDebridServer(
        tmp_path,
        expected_api_key="key-123",
        magnet_map={"*": ["sample.txt"]},
    ) as srv:
        def _add(magnet: str) -> str:
            req = urllib.request.Request(
                f"{srv.rd_base_url}/torrents/addMagnet",
                data=f"magnet={urllib.parse.quote(magnet)}".encode(),
                headers={"Authorization": "Bearer key-123"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                return json.loads(resp.read().decode("utf-8"))["id"]

        baseline_id = _add(f"magnet:?xt=urn:btih:{target_hash}&dn=baseline")
        new_match_id = _add(f"magnet:?xt=urn:btih:{target_hash}&dn=test")
        unrelated_id = _add(f"magnet:?xt=urn:btih:{other_hash}&dn=unrelated")

        deleted = cleanup_rd_torrents_by_hash(
            srv.rd_base_url,
            "key-123",
            target_hashes={target_hash},
            baseline_ids={baseline_id},
        )
        assert deleted == [new_match_id]
        assert new_match_id in srv.deleted_torrents
        assert baseline_id not in srv.deleted_torrents
        assert unrelated_id not in srv.deleted_torrents


def test_check_directory_writable(tmp_path: Path) -> None:
    check_directory_writable(tmp_path)
    assert not list(tmp_path.glob(".debrid_hub_write_probe_*"))

    with pytest.raises(FileNotFoundError):
        check_directory_writable(tmp_path / "does-not-exist")


def test_live_ci_guard_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    assert is_ci_environment() is False

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert is_ci_environment() is True

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("CI", "true")
    assert is_ci_environment() is True
