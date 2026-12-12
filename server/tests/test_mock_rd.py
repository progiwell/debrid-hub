"""Offline unit tests for MockRealDebridServer and deterministic E2E fixtures."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest
from app.debrid.realdebrid import RealDebridProvider

from tests.integration.fixtures import create_e2e_fixtures
from tests.integration.mock_rd import MockRealDebridServer


def test_mock_rd_auth_and_account_verification(tmp_path: Path) -> None:
    fixtures = create_e2e_fixtures(tmp_path, require_rar=False)
    assert fixtures["plain_file"] == "plain_sample.txt"

    with MockRealDebridServer(tmp_path, expected_api_key="secret-key") as srv:
        req = urllib.request.Request(f"{srv.rd_base_url}/user")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=3)
        assert exc_info.value.code == 401

        req_bad = urllib.request.Request(
            f"{srv.rd_base_url}/user",
            headers={"Authorization": "Bearer wrong-key"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_bad:
            urllib.request.urlopen(req_bad, timeout=3)
        assert exc_bad.value.code == 401


@pytest.mark.asyncio
async def test_mock_rd_hoster_and_magnet_resolution_with_realdebrid_provider(tmp_path: Path) -> None:
    fixtures = create_e2e_fixtures(tmp_path, require_rar=False)
    hoster_url = "https://hoster.test/plain_sample.txt"
    magnet_uri = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=bundle"

    with MockRealDebridServer(
        tmp_path,
        expected_api_key="test-key",
        hoster_map={hoster_url: fixtures["plain_file"]},
        magnet_map={"bundle": [fixtures["plain_file"], fixtures["zip_file"]]},
        poll_steps=2,
    ) as srv:
        provider = RealDebridProvider(api_key="test-key", base_url=srv.rd_base_url)
        async with provider:
            account = await provider.test_account()
            assert account["valid"] is True
            assert account["username"] == "mock-e2e-user"

            hoster_files = await provider.resolve_to_direct_files(hoster_url, poll_interval=0.01)
            assert len(hoster_files) == 1
            assert hoster_files[0].filename == fixtures["plain_file"]
            assert hoster_files[0].url == f"{srv.base_url}/files/{fixtures['plain_file']}"

            statuses: list[str | None] = []
            magnet_files = await provider.resolve_to_direct_files(
                magnet_uri,
                poll_interval=0.01,
                on_progress=lambda update: statuses.append(update.status),
            )
            assert "downloading" in statuses
            assert "downloaded" in statuses
            assert [f.filename for f in magnet_files] == [fixtures["plain_file"], fixtures["zip_file"]]
            assert all(f.url.startswith(f"{srv.base_url}/files/") for f in magnet_files)


def test_mock_rd_file_server_head_get_and_range_requests(tmp_path: Path) -> None:
    fixtures = create_e2e_fixtures(tmp_path, require_rar=False)
    plain_bytes = (tmp_path / fixtures["plain_file"]).read_bytes()

    with MockRealDebridServer(tmp_path) as srv:
        file_url = f"{srv.base_url}/files/{fixtures['plain_file']}"

        head_req = urllib.request.Request(file_url, method="HEAD")
        with urllib.request.urlopen(head_req, timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("Accept-Ranges") == "bytes"
            assert int(resp.headers.get("Content-Length", "0")) == len(plain_bytes)

        with urllib.request.urlopen(file_url, timeout=3) as resp:
            assert resp.status == 200
            assert resp.read() == plain_bytes

        range_req = urllib.request.Request(file_url, headers={"Range": "bytes=0-63"})
        with urllib.request.urlopen(range_req, timeout=3) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == f"bytes 0-63/{len(plain_bytes)}"
            assert resp.read() == plain_bytes[:64]

        suffix_req = urllib.request.Request(file_url, headers={"Range": "bytes=-16"})
        with urllib.request.urlopen(suffix_req, timeout=3) as resp:
            assert resp.status == 206
            assert resp.read() == plain_bytes[-16:]

        bad_range_req = urllib.request.Request(file_url, headers={"Range": f"bytes={len(plain_bytes) + 10}-"})
        with pytest.raises(urllib.error.HTTPError) as exc_range:
            urllib.request.urlopen(bad_range_req, timeout=3)
        assert exc_range.value.code == 416

        for bad_path in ("/files/does_not_exist.bin", "/files/..%2Fsecret.txt"):
            with pytest.raises(urllib.error.HTTPError) as exc_missing:
                urllib.request.urlopen(f"{srv.base_url}{bad_path}", timeout=3)
            assert exc_missing.value.code == 404


def test_mock_rd_delete_torrent(tmp_path: Path) -> None:
    create_e2e_fixtures(tmp_path, require_rar=False)
    with MockRealDebridServer(tmp_path, expected_api_key="test-key", magnet_map={"*": ["plain_sample.txt"]}) as srv:
        add_req = urllib.request.Request(
            f"{srv.rd_base_url}/torrents/addMagnet",
            data=b"magnet=magnet%3A%3Fxt%3Durn%3Abtih%3A1234",
            headers={"Authorization": "Bearer test-key"},
            method="POST",
        )
        with urllib.request.urlopen(add_req, timeout=3) as resp:
            assert resp.status == 201
            tid = json.loads(resp.read().decode("utf-8"))["id"]

        del_req = urllib.request.Request(
            f"{srv.rd_base_url}/torrents/delete/{tid}",
            headers={"Authorization": "Bearer test-key"},
            method="DELETE",
        )
        with urllib.request.urlopen(del_req, timeout=3) as resp:
            assert resp.status == 204
        assert tid in srv.deleted_torrents


def test_create_e2e_fixtures_creates_plain_and_zip(tmp_path: Path) -> None:
    fixtures = create_e2e_fixtures(tmp_path, require_rar=False)
    assert (tmp_path / fixtures["plain_file"]).read_text(encoding="utf-8") == fixtures["plain_content"]
    zip_path = tmp_path / fixtures["zip_file"]
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.namelist() == [fixtures["zip_member"]]
        assert zf.read(fixtures["zip_member"]).decode("utf-8") == fixtures["zip_content"]
