"""Offline unit tests for AllDebridProvider, TorBoxProvider, DebridLinkProvider, PremiumizeProvider, and base helpers."""

from __future__ import annotations

from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
import pytest
from app.config import Settings
from app.debrid import (
    SUPPORTED_PROVIDERS,
    AllDebridProvider,
    DebridLinkProvider,
    PremiumizeProvider,
    TorBoxProvider,
    get_debrid_provider,
    get_provider_manager_url,
)
from app.debrid.base import format_unix_timestamp
from app.main import get_effective_base_url
from app.schemas import CloudProgress, LinkType, ResolvedFile


def test_factory_and_manager_urls() -> None:
    assert SUPPORTED_PROVIDERS == ["realdebrid", "alldebrid", "torbox", "debridlink", "premiumize"]

    for alias in ("alldebrid", "all-debrid", "AD"):
        p = get_debrid_provider(alias, api_key="ad_key")
        assert isinstance(p, AllDebridProvider)
        assert p.base_url == "https://api.alldebrid.com/v4"

    custom = get_debrid_provider("alldebrid", api_key="ad_key", base_url="https://custom.ad.test/v4")
    assert isinstance(custom, AllDebridProvider)
    assert custom.base_url == "https://custom.ad.test/v4"

    for alias in ("torbox", "TB"):
        p = get_debrid_provider(alias, api_key="tb_key", base_url="https://custom.torbox.test/v1/api")
        assert isinstance(p, TorBoxProvider)
        assert p.base_url == "https://custom.torbox.test/v1/api"

    for alias in ("debridlink", "debrid-link", "DL"):
        p = get_debrid_provider(alias, api_key="dl_key", base_url="https://custom.dl.test/api/v2")
        assert isinstance(p, DebridLinkProvider)
        assert p.base_url == "https://custom.dl.test/api/v2"

    for alias in ("premiumize", "premiumize.me", "PM"):
        p = get_debrid_provider(alias, api_key="pm_key", base_url="https://custom.pm.test/api")
        assert isinstance(p, PremiumizeProvider)
        assert p.base_url == "https://custom.pm.test/api"

    assert get_provider_manager_url("alldebrid", LinkType.HOSTER) == "https://alldebrid.com/links/"
    assert get_provider_manager_url("ad", LinkType.MAGNET) == "https://alldebrid.com/magnets/"
    assert get_provider_manager_url("torbox", LinkType.TORRENT) == "https://torbox.app/dashboard"
    assert get_provider_manager_url("debridlink", LinkType.HOSTER) == "https://debrid-link.com/webapp/downloader"
    assert get_provider_manager_url("debrid-link", LinkType.MAGNET) == "https://debrid-link.com/webapp/seedbox"
    assert get_provider_manager_url("premiumize", LinkType.HOSTER) == "https://www.premiumize.me/files"
    assert get_provider_manager_url("pm", LinkType.MAGNET) == "https://www.premiumize.me/transfers"


def test_format_unix_timestamp_and_effective_base_url() -> None:
    assert format_unix_timestamp(None) is None
    assert format_unix_timestamp(0) is None
    assert format_unix_timestamp(-5) is None
    assert format_unix_timestamp(1774224000) == "2026-03-23T00:00:00Z"

    settings = Settings(rd_base_url="https://api.real-debrid.com/rest/1.0")
    assert get_effective_base_url("realdebrid", settings) == "https://api.real-debrid.com/rest/1.0"
    assert get_effective_base_url("RD", settings) == "https://api.real-debrid.com/rest/1.0"
    assert get_effective_base_url("alldebrid", settings) is None
    assert get_effective_base_url("torbox", settings) is None


# ---------------------------------------------------------------------------
# AllDebridProvider
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alldebrid_test_account_success_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer ad_token"
        if request.url.path == "/v4/user":
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "user": {
                            "username": "ad_tester",
                            "email": "ad@example.com",
                            "isPremium": True,
                            "premiumUntil": 1774224000,
                        }
                    },
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        info = await provider.test_account()
        assert info == {
            "valid": True,
            "provider": "alldebrid",
            "username": "ad_tester",
            "email": "ad@example.com",
            "type": "premium",
            "expiration": "2026-03-23T00:00:00Z",
        }

    # Free user + API error envelope + HTTP error + missing key
    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.headers["authorization"] == "Bearer free_key":
            return httpx.Response(
                200,
                json={"status": "success", "data": {"user": {"username": "free_u", "isPremium": False}}},
            )
        if request.headers["authorization"] == "Bearer bad_envelope":
            return httpx.Response(
                200,
                json={"status": "error", "error": {"code": "AUTH_BAD_APIKEY", "message": "Bad apikey"}},
            )
        return httpx.Response(401, json={"error": "unauthorized"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as mock_client:
        free_res = await AllDebridProvider(api_key="free_key", client=mock_client).test_account()
        assert free_res["type"] == "free"
        assert free_res["expiration"] is None

        with pytest.raises(RuntimeError, match=r"AUTH_BAD_APIKEY.*Bad apikey"):
            await AllDebridProvider(api_key="bad_envelope", client=mock_client).test_account()

        with pytest.raises(RuntimeError, match="AllDebrid API error 401"):
            await AllDebridProvider(api_key="http_err", client=mock_client).test_account()

    with pytest.raises(ValueError, match="AllDebrid API key is required"):
        await AllDebridProvider(api_key="").test_account()


@pytest.mark.asyncio
async def test_alldebrid_hoster_resolve() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v4/link/unlock"
        form = parse_qs(request.read().decode())
        assert form["link"] == ["https://1fichier.com/?abc"]
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "link": "https://sld1.alldebrid.com/dl/archive.rar",
                    "filename": "archive.rar",
                    "filesize": 2048,
                },
            },
        )

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        files = await provider.resolve_to_direct_files(
            "https://1fichier.com/?abc", on_progress=updates.append
        )

    assert files == [
        ResolvedFile(url="https://sld1.alldebrid.com/dl/archive.rar", filename="archive.rar", filesize=2048)
    ]
    assert len(updates) == 1
    assert updates[0].status == "downloaded"
    assert updates[0].progress == 100.0
    assert updates[0].debrid_url == "https://alldebrid.com/links/"


@pytest.mark.asyncio
async def test_alldebrid_magnet_polling_list_and_dict_shapes() -> None:
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.url.path == "/v4/magnet/upload":
            return httpx.Response(
                200,
                json={"status": "success", "data": {"magnets": [{"id": 9001, "name": "Ubuntu.ISO"}]}},
            )
        if request.url.path == "/v4/magnet/status":
            poll_count += 1
            if poll_count == 1:
                # Dict response shape (v4 single id)
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {
                            "magnets": {
                                "id": 9001,
                                "filename": "Ubuntu.ISO",
                                "status": "Downloading",
                                "statusCode": 1,
                                "downloaded": 500,
                                "size": 1000,
                                "downloadSpeed": 204800,
                                "seeders": 9,
                            }
                        },
                    },
                )
            # List response shape (v4.1)
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "magnets": [
                            {
                                "id": 9001,
                                "filename": "Ubuntu.ISO",
                                "status": "Ready",
                                "statusCode": 4,
                                "links": [
                                    {"link": "https://alldebrid.com/f/1", "filename": "part1.iso", "size": 600},
                                    "https://alldebrid.com/f/2",
                                ],
                            }
                        ]
                    },
                },
            )
        if request.url.path == "/v4/link/unlock":
            link_val = parse_qs(request.read().decode())["link"][0]
            if link_val.endswith("/1"):
                return httpx.Response(
                    200,
                    json={"status": "success", "data": {"link": "https://cdn.ad/part1.iso"}},
                )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"link": "https://cdn.ad/part2.iso", "file": "part2.iso", "size": 400},
                },
            )
        return httpx.Response(404)

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        files = await provider.resolve_to_direct_files(
            "magnet:?xt=urn:btih:abcdef", poll_interval=0.001, on_progress=updates.append
        )

    assert poll_count == 2
    assert files == [
        ResolvedFile(url="https://cdn.ad/part1.iso", filename="part1.iso", filesize=600),
        ResolvedFile(url="https://cdn.ad/part2.iso", filename="part2.iso", filesize=400),
    ]
    assert updates[0].status == "downloading"
    assert updates[0].progress == 50.0
    assert updates[0].speed_display == "200 KB/s"
    assert updates[0].seeders == 9
    assert updates[0].debrid_url == "https://alldebrid.com/magnets/"
    assert updates[1].status == "downloaded"
    assert updates[1].progress == 100.0


@pytest.mark.asyncio
async def test_alldebrid_magnet_errors_and_timeouts() -> None:
    def upload_err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"magnets": [{"error": {"code": "MAGNET_INVALID", "message": "Bad magnet"}}]},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upload_err_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="Bad magnet"):
            await AllDebridProvider(api_key="ad_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:bad"
            )

    def failed_status_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v4/magnet/upload":
            return httpx.Response(200, json={"status": "success", "data": {"magnets": [{"id": 77}]}})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"magnets": [{"id": 77, "status": "Dead", "statusCode": 7}]},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(failed_status_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="failed with status: Dead"):
            await AllDebridProvider(api_key="ad_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:dead", poll_interval=0.001
            )

    clock = {"t": 0.0}
    polls = 0

    def stall_handler(request: httpx.Request) -> httpx.Response:
        nonlocal polls
        if request.url.path == "/v4/magnet/upload":
            return httpx.Response(200, json={"status": "success", "data": {"magnets": [{"id": 88}]}})
        polls += 1
        if polls >= 2:
            clock["t"] = 200.0
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "magnets": [
                        {
                            "id": 88,
                            "status": "Downloading",
                            "statusCode": 1,
                            "downloaded": 100,
                            "size": 1000,
                            "downloadSpeed": 0,
                        }
                    ]
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(stall_handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        with pytest.raises(TimeoutError, match="did not finish downloading within timeout"):
            await provider.resolve_to_direct_files(
                "magnet:?xt=urn:btih:stall", poll_interval=0.001, max_attempts=2
            )

        polls = 0
        clock["t"] = 0.0
        with (
            patch("app.debrid.base.monotonic", side_effect=lambda: clock["t"]),
            pytest.raises(TimeoutError, match="stalled for 180s"),
        ):
            await provider.resolve_to_direct_files(
                "magnet:?xt=urn:btih:stall", poll_interval=0.001, stall_timeout=180.0
            )


@pytest.mark.asyncio
async def test_alldebrid_get_magnet_status_rejects_mismatched_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"magnets": [{"id": 999, "status": "Ready", "statusCode": 4}]},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        with pytest.raises(RuntimeError, match="Magnet 888 not found"):
            await provider.get_magnet_status(888)


@pytest.mark.asyncio
async def test_alldebrid_add_torrent_file_success_and_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v4/magnet/upload/file"
        assert "multipart/form-data" in request.headers["content-type"]
        assert b"d8:announce" in request.content
        if b"bad.torrent" in request.content:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"files": [{"error": {"code": "MAGNET_INVALID_FILE", "message": "Invalid torrent"}}]},
                },
            )
        assert b"sample.torrent" in request.content
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"files": [{"id": 555, "name": "sample", "size": 1234, "ready": True}]},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = AllDebridProvider(api_key="ad_token", client=mock_client)
        entry = await provider.add_torrent_file(b"d8:announce0:e", filename="sample.torrent")
        assert entry["id"] == 555
        assert entry["ready"] is True

        with pytest.raises(RuntimeError, match="Invalid torrent"):
            await provider.add_torrent_file(b"d8:announce0:e", filename="bad.torrent")


# ---------------------------------------------------------------------------
# TorBoxProvider
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_torbox_test_account_success_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tb_token"
        assert request.url.path == "/v1/api/user/me"
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "id": 42,
                    "email": "tb@example.com",
                    "plan": 2,
                    "is_subscribed": True,
                    "premium_expires_at": "2030-05-01T00:00:00Z",
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        info = await TorBoxProvider(api_key="tb_token", client=mock_client).test_account()
        assert info == {
            "valid": True,
            "provider": "torbox",
            "username": "tb@example.com",
            "email": "tb@example.com",
            "type": "pro",
            "expiration": "2030-05-01T00:00:00Z",
        }

    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "detail": "Invalid token"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="Invalid token"):
            await TorBoxProvider(api_key="bad", client=mock_client).test_account()

    with pytest.raises(ValueError, match="TorBox API key is required"):
        await TorBoxProvider(api_key="").test_account()


@pytest.mark.asyncio
async def test_torbox_hoster_resolve_single_and_multi_file() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/api/webdl/createwebdownload":
            form = parse_qs(request.read().decode())
            assert form["link"] == ["https://rapidgator.net/file/123"]
            return httpx.Response(200, json={"success": True, "data": {"webdownload_id": 55}})
        if request.url.path == "/v1/api/webdl/mylist":
            assert request.url.params["id"] == "55"
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "id": 55,
                        "name": "movie.mkv",
                        "size": 4096,
                        "download_present": True,
                        "download_state": "completed",
                        "files": [],
                    },
                },
            )
        if request.url.path == "/v1/api/webdl/requestdl":
            assert request.url.params["token"] == "tb_token"
            assert request.url.params["web_id"] == "55"
            return httpx.Response(200, json={"success": True, "data": "https://cdn.torbox.app/movie.mkv"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        files = await TorBoxProvider(api_key="tb_token", client=mock_client).resolve_to_direct_files(
            "https://rapidgator.net/file/123", poll_interval=0.001
        )

    assert files == [ResolvedFile(url="https://cdn.torbox.app/movie.mkv", filename="movie.mkv", filesize=4096)]


@pytest.mark.asyncio
async def test_torbox_magnet_polling_and_errors() -> None:
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.url.path == "/v1/api/torrents/createtorrent":
            assert "multipart/form-data" in request.headers["content-type"]
            assert b"magnet:?xt=urn:btih:tb123" in request.content
            return httpx.Response(200, json={"success": True, "data": {"torrent_id": 67890}})
        if request.url.path == "/v1/api/torrents/mylist":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "success": True,
                        "data": [
                            {
                                "id": 67890,
                                "name": "Linux.ISO",
                                "progress": 0.45,
                                "download_speed": 1048576,
                                "seeds": 15,
                                "download_present": False,
                                "download_state": "downloading",
                            }
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "id": 67890,
                        "name": "Linux.ISO",
                        "progress": 1.0,
                        "download_present": True,
                        "download_state": "completed",
                        "files": [
                            {"id": 0, "short_name": "linux.iso", "size": 1000},
                            {"id": 1, "name": "linux.sha256", "size": 64},
                        ],
                    },
                },
            )
        if request.url.path == "/v1/api/torrents/requestdl":
            assert request.url.params["token"] == "tb_token"
            assert request.url.params["torrent_id"] == "67890"
            fid = request.url.params["file_id"]
            return httpx.Response(200, json={"success": True, "data": f"https://cdn.torbox.app/dl/{fid}"})
        return httpx.Response(404)

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        files = await TorBoxProvider(api_key="tb_token", client=mock_client).resolve_to_direct_files(
            "magnet:?xt=urn:btih:tb123", poll_interval=0.001, on_progress=updates.append
        )

    assert poll_count == 2
    assert files == [
        ResolvedFile(url="https://cdn.torbox.app/dl/0", filename="linux.iso", filesize=1000),
        ResolvedFile(url="https://cdn.torbox.app/dl/1", filename="linux.sha256", filesize=64),
    ]
    assert updates[0].status == "downloading"
    assert updates[0].progress == 45.0
    assert updates[0].speed_display == "1 MB/s"
    assert updates[0].seeders == 15
    assert updates[0].debrid_url == "https://torbox.app/dashboard"
    assert updates[1].status == "downloaded"
    assert updates[1].progress == 100.0


@pytest.mark.asyncio
async def test_torbox_terminal_error_timeout_mismatch_and_torrent_file() -> None:
    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/api/torrents/createtorrent":
            return httpx.Response(200, json={"success": True, "data": {"torrent_id": 10}})
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {"id": 10, "download_present": False, "download_state": "error"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="failed with status: error"):
            await TorBoxProvider(api_key="tb_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:err", poll_interval=0.001
            )

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/api/torrents/createtorrent":
            return httpx.Response(200, json={"success": True, "data": {"torrent_id": 11}})
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {"id": 11, "download_present": False, "download_state": "queued", "progress": 0},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as mock_client:
        with pytest.raises(TimeoutError, match="did not finish downloading within timeout"):
            await TorBoxProvider(api_key="tb_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:timeout", poll_interval=0.001, max_attempts=2
            )

    def mismatch_and_file_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/api/torrents/mylist":
            return httpx.Response(
                200,
                json={"success": True, "data": [{"id": 999, "download_present": True}]},
            )
        if request.url.path == "/v1/api/torrents/createtorrent":
            assert "multipart/form-data" in request.headers["content-type"]
            assert b"sample.torrent" in request.content
            assert b"d8:announce" in request.content
            return httpx.Response(200, json={"success": True, "data": {"torrent_id": 321}})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(mismatch_and_file_handler)) as mock_client:
        provider = TorBoxProvider(api_key="tb_token", client=mock_client)
        with pytest.raises(RuntimeError, match="Item 777 not found"):
            await provider.get_item_status("torrent", 777)

        res = await provider.add_torrent_file(b"d8:announce0:e", filename="sample.torrent")
        assert res["torrent_id"] == 321


# ---------------------------------------------------------------------------
# DebridLinkProvider
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_debridlink_test_account_success_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v2/account/infos"
        if request.headers["authorization"] == "Bearer dl_token":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "value": {
                        "username": "dl_user",
                        "email": "dl@example.com",
                        "accountType": 1,
                        "premiumExpire": 1774224000,
                    },
                },
            )
        if request.headers["authorization"] == "Bearer dl_left":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "value": {
                        "username": "dl_left_u",
                        "isPremium": True,
                        "premiumLeft": 3600,
                    },
                },
            )
        return httpx.Response(200, json={"success": False, "error": "badToken"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        info = await DebridLinkProvider(api_key="dl_token", client=mock_client).test_account()
        assert info == {
            "valid": True,
            "provider": "debridlink",
            "username": "dl_user",
            "email": "dl@example.com",
            "type": "premium",
            "expiration": "2026-03-23T00:00:00Z",
        }

        left_info = await DebridLinkProvider(api_key="dl_left", client=mock_client).test_account()
        assert left_info["type"] == "premium"
        assert left_info["expiration"] is not None

        with pytest.raises(RuntimeError, match="badToken"):
            await DebridLinkProvider(api_key="bad", client=mock_client).test_account()

    with pytest.raises(ValueError, match="Debrid-Link API key is required"):
        await DebridLinkProvider(api_key="").test_account()


@pytest.mark.asyncio
async def test_debridlink_hoster_resolve_single_and_list() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/v2/downloader/add"
        form = parse_qs(request.read().decode())
        if form["url"] == ["https://1fichier.com/?multi"]:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "value": [
                        {"downloadUrl": "https://cdn.dl.com/f1.rar", "filename": "f1.rar", "filesize": 100},
                        {"url": "https://cdn.dl.com/f2.rar", "name": "f2.rar", "size": 200},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "value": {
                    "downloadUrl": "https://cdn.dl.com/movie.mkv",
                    "filename": "movie.mkv",
                    "filesize": 4096,
                },
            },
        )

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = DebridLinkProvider(api_key="dl_token", client=mock_client)
        single = await provider.resolve_to_direct_files(
            "https://rapidgator.net/file/1", on_progress=updates.append
        )
        multi = await provider.resolve_to_direct_files("https://1fichier.com/?multi")

    assert single == [ResolvedFile(url="https://cdn.dl.com/movie.mkv", filename="movie.mkv", filesize=4096)]
    assert updates[0].status == "downloaded"
    assert updates[0].debrid_url == "https://debrid-link.com/webapp/downloader"
    assert multi == [
        ResolvedFile(url="https://cdn.dl.com/f1.rar", filename="f1.rar", filesize=100),
        ResolvedFile(url="https://cdn.dl.com/f2.rar", filename="f2.rar", filesize=200),
    ]


@pytest.mark.asyncio
async def test_debridlink_magnet_polling_and_torrent_file() -> None:
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.url.path == "/api/v2/seedbox/add":
            ct = request.headers.get("content-type", "")
            if "multipart/form-data" in ct:
                assert b"sample.torrent" in request.content
                return httpx.Response(200, json={"success": True, "value": {"id": "dl_t_file"}})
            form = parse_qs(request.read().decode())
            assert form["url"] == ["magnet:?xt=urn:btih:dl123"]
            return httpx.Response(200, json={"success": True, "value": {"id": "dl_t1"}})
        if request.url.path == "/api/v2/seedbox/list":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "success": True,
                        "value": [
                            {
                                "id": "dl_t1",
                                "name": "Debian.ISO",
                                "downloadPercent": 50.0,
                                "downloadSpeed": 512000,
                                "peersConnected": 12,
                                "status": 4,
                                "files": [],
                            }
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "value": [
                        {
                            "id": "dl_t1",
                            "name": "Debian.ISO",
                            "downloadPercent": 100.0,
                            "status": 100,
                            "files": [
                                {"name": "debian.iso", "size": 2000, "downloadUrl": "https://cdn.dl.com/debian.iso"},
                                {"name": "debian.sha", "size": 64, "downloadUrl": "https://cdn.dl.com/debian.sha"},
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = DebridLinkProvider(api_key="dl_token", client=mock_client)
        files = await provider.resolve_to_direct_files(
            "magnet:?xt=urn:btih:dl123", poll_interval=0.001, on_progress=updates.append
        )
        t_entry = await provider.add_torrent_file(b"d8:announce0:e", filename="sample.torrent")
        assert t_entry["id"] == "dl_t_file"

    assert poll_count == 2
    assert files == [
        ResolvedFile(url="https://cdn.dl.com/debian.iso", filename="debian.iso", filesize=2000),
        ResolvedFile(url="https://cdn.dl.com/debian.sha", filename="debian.sha", filesize=64),
    ]
    assert updates[0].status == "downloading"
    assert updates[0].progress == 50.0
    assert updates[0].speed_display == "500 KB/s"
    assert updates[0].seeders == 12
    assert updates[0].debrid_url == "https://debrid-link.com/webapp/seedbox"
    assert updates[1].status == "downloaded"
    assert updates[1].progress == 100.0


@pytest.mark.asyncio
async def test_debridlink_errors_mismatch_and_timeout() -> None:
    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/seedbox/add":
            return httpx.Response(200, json={"success": True, "value": {"id": "dl_err"}})
        return httpx.Response(
            200,
            json={
                "success": True,
                "value": [{"id": "dl_err", "downloadPercent": 0, "errorString": "dead torrent", "files": []}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="dead torrent"):
            await DebridLinkProvider(api_key="dl_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:err", poll_interval=0.001
            )

    def mismatch_and_timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/seedbox/add":
            return httpx.Response(200, json={"success": True, "value": {"id": "dl_stall"}})
        if request.url.params.get("ids") == "missing":
            return httpx.Response(200, json={"success": True, "value": [{"id": "other_id"}]})
        return httpx.Response(
            200,
            json={
                "success": True,
                "value": [{"id": "dl_stall", "downloadPercent": 0, "waiting": True, "files": []}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(mismatch_and_timeout_handler)) as mock_client:
        provider = DebridLinkProvider(api_key="dl_token", client=mock_client)
        with pytest.raises(RuntimeError, match="Torrent missing not found"):
            await provider.get_seedbox_item("missing")
        with pytest.raises(TimeoutError, match="did not finish downloading within timeout"):
            await provider.resolve_to_direct_files(
                "magnet:?xt=urn:btih:stall", poll_interval=0.001, max_attempts=2
            )


# ---------------------------------------------------------------------------
# PremiumizeProvider
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_premiumize_test_account_success_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/account/info"
        if request.headers["authorization"] == "Bearer pm_token":
            return httpx.Response(
                200,
                json={"status": "success", "customer_id": "7654321", "premium_until": 1774224000},
            )
        if request.headers["authorization"] == "Bearer pm_free":
            return httpx.Response(
                200,
                json={"status": "success", "customer_id": "111", "premium_until": 0},
            )
        return httpx.Response(200, json={"status": "error", "message": "Invalid apikey"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        info = await PremiumizeProvider(api_key="pm_token", client=mock_client).test_account()
        assert info == {
            "valid": True,
            "provider": "premiumize",
            "username": "7654321",
            "email": None,
            "type": "premium",
            "expiration": "2026-03-23T00:00:00Z",
        }
        free_info = await PremiumizeProvider(api_key="pm_free", client=mock_client).test_account()
        assert free_info["type"] == "free"
        assert free_info["expiration"] is None

        with pytest.raises(RuntimeError, match="Invalid apikey"):
            await PremiumizeProvider(api_key="bad", client=mock_client).test_account()

    with pytest.raises(ValueError, match="Premiumize API key is required"):
        await PremiumizeProvider(api_key="").test_account()


@pytest.mark.asyncio
async def test_premiumize_hoster_and_cached_magnet_directdl() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/transfer/directdl"
        src = parse_qs(request.read().decode())["src"][0]
        if src.startswith("magnet:?"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "content": [
                        {"name": "cached.mkv", "size": 2048, "link": "https://pm.cdn/cached.mkv"},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "location": "https://pm.cdn/hoster.zip",
                "filename": "hoster.zip",
                "filesize": 1024,
            },
        )

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = PremiumizeProvider(api_key="pm_token", client=mock_client)
        hoster_files = await provider.resolve_to_direct_files(
            "https://rapidgator.net/file/1", on_progress=updates.append
        )
        magnet_files = await provider.resolve_to_direct_files("magnet:?xt=urn:btih:cached")

    assert hoster_files == [ResolvedFile(url="https://pm.cdn/hoster.zip", filename="hoster.zip", filesize=1024)]
    assert updates[0].status == "downloaded"
    assert updates[0].debrid_url == "https://www.premiumize.me/files"
    assert magnet_files == [ResolvedFile(url="https://pm.cdn/cached.mkv", filename="cached.mkv", filesize=2048)]


@pytest.mark.asyncio
async def test_premiumize_uncached_magnet_polling_folder_and_torrent_file() -> None:
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.url.path == "/api/transfer/directdl":
            return httpx.Response(200, json={"status": "error", "message": "Not cached"})
        if request.url.path == "/api/transfer/create":
            ct = request.headers.get("content-type", "")
            if "multipart/form-data" in ct:
                assert b"sample.torrent" in request.content
                return httpx.Response(200, json={"status": "success", "id": "pm_tr_file"})
            return httpx.Response(200, json={"status": "success", "id": "pm_tr1", "name": "Arch.ISO"})
        if request.url.path == "/api/transfer/list":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "transfers": [{"id": "pm_tr1", "name": "Arch.ISO", "status": "running", "progress": 0.6}],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "transfers": [
                        {"id": "pm_tr1", "name": "Arch.ISO", "status": "finished", "folder_id": "fld_1"}
                    ],
                },
            )
        if request.url.path == "/api/folder/list":
            fid = request.url.params.get("id")
            if fid == "fld_1":
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "content": [
                            {"type": "folder", "id": "fld_sub", "name": "sub"},
                            {"type": "file", "name": "arch.iso", "size": 5000, "link": "https://pm.cdn/arch.iso"},
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "content": [
                        {"type": "file", "name": "arch.sig", "size": 64, "stream_link": "https://pm.cdn/arch.sig"},
                    ],
                },
            )
        return httpx.Response(404)

    updates: list[CloudProgress] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = PremiumizeProvider(api_key="pm_token", client=mock_client)
        files = await provider.resolve_to_direct_files(
            "magnet:?xt=urn:btih:uncached", poll_interval=0.001, on_progress=updates.append
        )
        t_res = await provider.add_torrent_file(b"d8:announce0:e", filename="sample.torrent")
        assert t_res["id"] == "pm_tr_file"

    assert poll_count == 2
    assert files == [
        ResolvedFile(url="https://pm.cdn/arch.iso", filename="arch.iso", filesize=5000),
        ResolvedFile(url="https://pm.cdn/arch.sig", filename="arch.sig", filesize=64),
    ]
    assert updates[0].status == "downloading"
    assert updates[0].progress == 60.0
    assert updates[0].debrid_url == "https://www.premiumize.me/transfers"
    assert updates[1].status == "downloaded"
    assert updates[1].progress == 100.0


@pytest.mark.asyncio
async def test_premiumize_errors_mismatch_and_timeout() -> None:
    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/transfer/directdl":
            return httpx.Response(200, json={"status": "error", "message": "Not cached"})
        if request.url.path == "/api/transfer/create":
            return httpx.Response(200, json={"status": "success", "id": "pm_err"})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "transfers": [{"id": "pm_err", "status": "error", "message": "Dead swarm"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as mock_client:
        with pytest.raises(RuntimeError, match="Dead swarm"):
            await PremiumizeProvider(api_key="pm_token", client=mock_client).resolve_to_direct_files(
                "magnet:?xt=urn:btih:err", poll_interval=0.001
            )

    def mismatch_and_timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/transfer/directdl":
            return httpx.Response(200, json={"status": "error", "message": "Not cached"})
        if request.url.path == "/api/transfer/create":
            return httpx.Response(200, json={"status": "success", "id": "pm_stall"})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "transfers": [{"id": "pm_stall", "status": "waiting", "progress": 0}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(mismatch_and_timeout_handler)) as mock_client:
        provider = PremiumizeProvider(api_key="pm_token", client=mock_client)
        with pytest.raises(RuntimeError, match="Transfer missing not found"):
            await provider.get_transfer_status("missing")
        with pytest.raises(TimeoutError, match="did not finish downloading within timeout"):
            await provider.resolve_to_direct_files(
                "magnet:?xt=urn:btih:stall", poll_interval=0.001, max_attempts=2
            )
