"""TorBox REST API v1 provider implementation."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.debrid.base import (
    BaseDebridProvider,
    CloudProgressCallback,
    PollSnapshot,
    classify_url,
    format_cloud_speed,
    get_provider_manager_url,
    poll_until_ready,
)
from app.schemas import CloudProgress, LinkType, ResolvedFile

_PLAN_NAMES: dict[int, str] = {
    0: "free",
    1: "essential",
    2: "pro",
    3: "standard",
}

_ERROR_STATES = {"error", "failed", "expired", "cancelled", "deleted"}


def _normalize_torbox_status(raw_state: str, download_present: bool) -> str:
    """Map TorBox download_state string into standard CloudProgress status labels."""
    if download_present:
        return "downloaded"
    state = raw_state.strip().lower()
    if "meta" in state:
        return "magnet_conversion"
    if "queue" in state:
        return "queued"
    if "upload" in state:
        return "uploading"
    if any(token in state for token in ("check", "compress", "extract", "zip")):
        return "compressing"
    return state or "downloading"


class TorBoxProvider(BaseDebridProvider):
    """Client for interacting with TorBox REST API v1."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.torbox.app/v1/api",
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(api_key=api_key, base_url=base_url, timeout=timeout, client=client)

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Issue an authenticated HTTP request to the TorBox REST API."""
        if not self.api_key:
            raise ValueError("TorBox API key is required but was not provided.")

        return await self._http_request(
            method,
            endpoint,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
            params=params,
            data=data,
            files=files,
            provider_label="TorBox",
        )

    def _unwrap(self, response: httpx.Response, endpoint: str) -> Any:
        """Validate TorBox response envelope and return the data field."""
        payload = response.json()
        if payload.get("success") is False:
            detail = payload.get("detail") or payload.get("error") or str(payload)
            raise RuntimeError(f"TorBox API error ({endpoint}): {detail}")
        return payload.get("data")

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the TorBox web dashboard URL."""
        return get_provider_manager_url("torbox", link_type)

    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Submit a hoster URL to TorBox web downloads (/webdl/createwebdownload)."""
        response = await self._request("POST", "/webdl/createwebdownload", data={"link": link})
        data = self._unwrap(response, "/webdl/createwebdownload")
        return data if isinstance(data, dict) else {}

    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Submit a magnet URI to TorBox torrents (/torrents/createtorrent)."""
        response = await self._request(
            "POST",
            "/torrents/createtorrent",
            files={"magnet": (None, magnet)},
        )
        data = self._unwrap(response, "/torrents/createtorrent")
        return data if isinstance(data, dict) else {}

    async def add_torrent_file(
        self,
        torrent_bytes: bytes,
        filename: str = "upload.torrent",
    ) -> dict[str, Any]:
        """Upload a raw .torrent file to TorBox via POST /torrents/createtorrent."""
        response = await self._request(
            "POST",
            "/torrents/createtorrent",
            files={"file": (filename, torrent_bytes, "application/x-bittorrent")},
        )
        data = self._unwrap(response, "/torrents/createtorrent")
        return data if isinstance(data, dict) else {}

    async def get_item_status(self, kind: str, item_id: int | str) -> dict[str, Any]:
        """Fetch status metadata for a TorBox torrent or web download."""
        endpoint = "/webdl/mylist" if kind == "webdl" else "/torrents/mylist"
        response = await self._request(
            "GET",
            endpoint,
            params={"id": str(item_id), "bypass_cache": "true"},
        )
        data = self._unwrap(response, endpoint)
        if isinstance(data, dict) and data:
            if data.get("id") is None or str(data.get("id")) == str(item_id):
                return data
            raise RuntimeError(f"Item {item_id} not found in TorBox {endpoint}: {data}")
        if isinstance(data, list):
            for item in data:
                if str(item.get("id")) == str(item_id):
                    return item
        raise RuntimeError(f"Item {item_id} not found in TorBox {endpoint}: {data}")

    async def request_download_link(
        self,
        kind: str,
        item_id: int | str,
        file_id: int | str | None = None,
    ) -> str:
        """Request a direct CDN download link from TorBox."""
        endpoint = "/webdl/requestdl" if kind == "webdl" else "/torrents/requestdl"
        id_key = "web_id" if kind == "webdl" else "torrent_id"
        params: dict[str, Any] = {
            "token": self.api_key,
            id_key: str(item_id),
        }
        if file_id is not None:
            params["file_id"] = str(file_id)

        response = await self._request("GET", endpoint, params=params)
        data = self._unwrap(response, endpoint)
        if not isinstance(data, str) or not data.strip():
            raise RuntimeError(f"No download URL returned by TorBox {endpoint}: {data}")
        return data

    async def resolve_to_direct_files(
        self,
        url: str,
        poll_interval: float = 2.0,
        max_attempts: int | None = None,
        stall_timeout: float = 180.0,
        max_timeout: float = 1800.0,
        on_progress: CloudProgressCallback | None = None,
    ) -> list[ResolvedFile]:
        """Resolve magnet URI or hoster link into direct CDN URLs with filename metadata."""
        if self._client is None:
            async with self:
                return await self.resolve_to_direct_files(
                    url,
                    poll_interval=poll_interval,
                    max_attempts=max_attempts,
                    stall_timeout=stall_timeout,
                    max_timeout=max_timeout,
                    on_progress=on_progress,
                )

        link_type = classify_url(url)
        kind = "webdl" if link_type == LinkType.HOSTER else "torrent"
        if kind == "webdl":
            created = await self.unrestrict_link(url)
            item_id = created.get("webdownload_id") or created.get("id")
        else:
            created = await self.add_magnet(url)
            item_id = created.get("torrent_id") or created.get("id")

        if item_id is None:
            raise RuntimeError(f"No item ID returned by TorBox: {created}")

        manager_url = self.get_manager_url(link_type)
        item_label = f"{'WebDL' if kind == 'webdl' else 'Torrent'} {item_id}"

        async def _fetch_snapshot() -> PollSnapshot:
            info = await self.get_item_status(kind, item_id)
            download_present = bool(info.get("download_present"))
            raw_state = str(info.get("download_state") or "").strip().lower()
            normalized_status = _normalize_torbox_status(raw_state, download_present)

            raw_progress = info.get("progress")
            if download_present:
                progress_val: float | None = 100.0
            elif raw_progress is not None:
                val = float(raw_progress)
                if 0.0 <= val <= 1.0:
                    val *= 100.0
                progress_val = round(min(max(val, 0.0), 100.0), 1)
            else:
                progress_val = None

            raw_speed = info.get("download_speed")
            speed_int = int(raw_speed) if raw_speed is not None else None
            raw_seeders = info.get("seeds")
            seeders_int = int(raw_seeders) if raw_seeders is not None else None
            failed = not download_present and raw_state in _ERROR_STATES

            return PollSnapshot(
                done=download_present,
                failed=failed,
                error_message=f"{item_label} failed with status: {raw_state}" if failed else None,
                is_active=(not download_present and normalized_status in {"compressing", "uploading"}),
                progress=CloudProgress(
                    status=normalized_status,
                    progress=progress_val,
                    speed=speed_int,
                    speed_display=format_cloud_speed(speed_int),
                    seeders=seeders_int,
                    filename=info.get("name"),
                    debrid_url=manager_url,
                ),
                payload=info,
            )

        info = await poll_until_ready(
            _fetch_snapshot,
            item_label=item_label,
            poll_interval=poll_interval,
            max_stalled_attempts=max_attempts,
            stall_timeout=stall_timeout,
            max_timeout=max_timeout,
            on_progress=on_progress,
        )

        file_entries = info.get("files") or []
        if not file_entries:
            dl_url = await self.request_download_link(kind, item_id)
            return [ResolvedFile(url=dl_url, filename=info.get("name"), filesize=info.get("size"))]

        semaphore = asyncio.Semaphore(5)

        async def _resolve_file(entry: dict[str, Any]) -> ResolvedFile:
            async with semaphore:
                dl_url = await self.request_download_link(kind, item_id, file_id=entry.get("id"))
            return ResolvedFile(
                url=dl_url,
                filename=entry.get("short_name") or entry.get("name"),
                filesize=entry.get("size"),
            )

        return list(await asyncio.gather(*[_resolve_file(entry) for entry in file_entries]))

    async def test_account(self) -> dict[str, Any]:
        """Validate TorBox API token and return account info."""
        response = await self._request("GET", "/user/me")
        data = self._unwrap(response, "/user/me") or {}
        raw_plan = data.get("plan")
        plan_label = (
            _PLAN_NAMES.get(int(raw_plan))
            if isinstance(raw_plan, int) or (isinstance(raw_plan, str) and raw_plan.isdigit())
            else None
        )
        if not plan_label:
            plan_label = "premium" if data.get("is_subscribed") else "free"
        return {
            "valid": True,
            "provider": "torbox",
            "username": data.get("email") or str(data.get("id", "unknown")),
            "email": data.get("email"),
            "type": plan_label,
            "expiration": data.get("premium_expires_at"),
        }
