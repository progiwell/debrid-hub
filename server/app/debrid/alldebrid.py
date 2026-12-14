"""AllDebrid REST API v4 provider implementation."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.debrid.base import (
    BaseDebridProvider,
    CloudProgressCallback,
    PollSnapshot,
    classify_url,
    emit_progress,
    format_cloud_speed,
    format_unix_timestamp,
    get_provider_manager_url,
    poll_until_ready,
)
from app.schemas import CloudProgress, LinkType, ResolvedFile

_STATUS_MAP: dict[int, str] = {
    0: "queued",
    1: "downloading",
    2: "compressing",
    3: "uploading",
    4: "downloaded",
}


class AllDebridProvider(BaseDebridProvider):
    """Client for interacting with AllDebrid REST API v4."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.alldebrid.com/v4",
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
        """Issue an authenticated HTTP request to the AllDebrid REST API."""
        if not self.api_key:
            raise ValueError("AllDebrid API key is required but was not provided.")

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
            provider_label="AllDebrid",
        )

    def _unwrap(self, response: httpx.Response, endpoint: str) -> dict[str, Any]:
        """Validate AllDebrid response envelope and return the data object."""
        payload = response.json()
        if payload.get("status") != "success":
            err = payload.get("error") if isinstance(payload.get("error"), dict) else {}
            code = err.get("code", "UNKNOWN")
            message = err.get("message", str(payload))
            raise RuntimeError(f"AllDebrid API error ({endpoint}) [{code}]: {message}")
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the AllDebrid web manager URL for the given link type."""
        return get_provider_manager_url("alldebrid", link_type)

    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Unlock a file hoster or magnet link via /link/unlock."""
        response = await self._request("POST", "/link/unlock", data={"link": link})
        return self._unwrap(response, "/link/unlock")

    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Upload a magnet link or info-hash to AllDebrid."""
        response = await self._request("POST", "/magnet/upload", data={"magnets[]": magnet})
        data = self._unwrap(response, "/magnet/upload")
        magnets = data.get("magnets") or []
        if not magnets:
            raise RuntimeError(f"No magnet returned by AllDebrid upload: {data}")
        entry = magnets[0]
        if entry.get("error"):
            err = entry["error"]
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            raise RuntimeError(f"AllDebrid magnet upload error: {msg}")
        return entry

    async def add_torrent_file(
        self,
        torrent_bytes: bytes,
        filename: str = "upload.torrent",
    ) -> dict[str, Any]:
        """Upload a raw .torrent file to AllDebrid via POST /v4/magnet/upload/file."""
        response = await self._request(
            "POST",
            "/magnet/upload/file",
            files={"files[]": (filename, torrent_bytes, "application/x-bittorrent")},
        )
        data = self._unwrap(response, "/magnet/upload/file")
        entries = data.get("files") or []
        if not entries:
            raise RuntimeError(f"No torrent entry returned by AllDebrid upload/file: {data}")
        entry = entries[0]
        if entry.get("error"):
            err = entry["error"]
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            raise RuntimeError(f"AllDebrid torrent file upload error: {msg}")
        return entry

    async def get_magnet_status(self, magnet_id: int | str) -> dict[str, Any]:
        """Fetch current status and generated links for an AllDebrid magnet."""
        response = await self._request("GET", "/magnet/status", params={"id": str(magnet_id)})
        data = self._unwrap(response, "/magnet/status")
        magnets = data.get("magnets")
        if isinstance(magnets, dict):
            if magnets.get("id") is None or str(magnets.get("id")) == str(magnet_id):
                return magnets
            raise RuntimeError(f"Magnet {magnet_id} not found in AllDebrid status response: {data}")
        if isinstance(magnets, list):
            for item in magnets:
                if str(item.get("id")) == str(magnet_id):
                    return item
        raise RuntimeError(f"Magnet {magnet_id} not found in AllDebrid status response: {data}")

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
        if link_type == LinkType.HOSTER:
            result = await self.unrestrict_link(url)
            download_url = result.get("link")
            if not download_url:
                raise RuntimeError(f"No download URL in AllDebrid response: {result}")
            filename = result.get("filename") or result.get("file")
            filesize = result.get("filesize") if result.get("filesize") is not None else result.get("size")
            await emit_progress(
                on_progress,
                CloudProgress(
                    status="downloaded",
                    progress=100.0,
                    filename=filename,
                    debrid_url=self.get_manager_url(LinkType.HOSTER),
                ),
            )
            return [ResolvedFile(url=download_url, filename=filename, filesize=filesize)]

        upload = await self.add_magnet(url)
        magnet_id = upload.get("id")
        if magnet_id is None:
            raise RuntimeError(f"No magnet ID returned by AllDebrid upload: {upload}")

        manager_url = self.get_manager_url(link_type)

        async def _fetch_snapshot() -> PollSnapshot:
            info = await self.get_magnet_status(magnet_id)
            raw_code = info.get("statusCode")
            status_code = int(raw_code) if raw_code is not None else -1
            status_label = _STATUS_MAP.get(status_code) or str(info.get("status") or "").lower() or None

            total_size = info.get("size")
            downloaded = info.get("downloaded")
            if status_code == 4:
                progress_val: float | None = 100.0
            elif total_size and downloaded is not None and float(total_size) > 0:
                pct = (float(downloaded) / float(total_size)) * 100.0
                progress_val = round(min(max(pct, 0.0), 100.0), 1)
            else:
                progress_val = None

            raw_speed = info.get("downloadSpeed")
            speed_int = int(raw_speed) if raw_speed is not None else None
            raw_seeders = info.get("seeders")
            seeders_int = int(raw_seeders) if raw_seeders is not None else None
            filename = info.get("filename") or upload.get("name")

            failed = status_code < 0 or status_code >= 5
            return PollSnapshot(
                done=(status_code == 4),
                failed=failed,
                error_message=(
                    f"Magnet {magnet_id} failed with status: {info.get('status') or status_code}"
                    if failed
                    else None
                ),
                is_active=(status_code in (2, 3)),
                progress=CloudProgress(
                    status=status_label,
                    progress=progress_val,
                    speed=speed_int,
                    speed_display=format_cloud_speed(speed_int),
                    seeders=seeders_int,
                    filename=filename,
                    debrid_url=manager_url,
                ),
                payload=info,
            )

        info = await poll_until_ready(
            _fetch_snapshot,
            item_label=f"Magnet {magnet_id}",
            poll_interval=poll_interval,
            max_stalled_attempts=max_attempts,
            stall_timeout=stall_timeout,
            max_timeout=max_timeout,
            on_progress=on_progress,
        )

        raw_links = info.get("links") or []
        semaphore = asyncio.Semaphore(5)

        async def _unlock_item(entry: str | dict[str, Any]) -> ResolvedFile | None:
            raw_link = entry if isinstance(entry, str) else entry.get("link")
            if not raw_link:
                return None
            async with semaphore:
                unlocked = await self.unrestrict_link(raw_link)
            dl = unlocked.get("link")
            if not dl:
                return None
            fallback_name = entry.get("filename") if isinstance(entry, dict) else None
            fallback_size = entry.get("size") if isinstance(entry, dict) else None
            return ResolvedFile(
                url=dl,
                filename=unlocked.get("filename") or unlocked.get("file") or fallback_name,
                filesize=(
                    unlocked.get("filesize")
                    if unlocked.get("filesize") is not None
                    else (unlocked.get("size") if unlocked.get("size") is not None else fallback_size)
                ),
            )

        results = await asyncio.gather(*[_unlock_item(item) for item in raw_links])
        resolved = [r for r in results if r is not None]
        if not resolved:
            raise RuntimeError(f"No downloadable files returned by AllDebrid for magnet {magnet_id}")
        return resolved

    async def test_account(self) -> dict[str, Any]:
        """Validate AllDebrid API token and return account info."""
        response = await self._request("GET", "/user")
        data = self._unwrap(response, "/user")
        user = data.get("user") if isinstance(data.get("user"), dict) else data
        return {
            "valid": True,
            "provider": "alldebrid",
            "username": user.get("username", "unknown"),
            "email": user.get("email"),
            "type": "premium" if user.get("isPremium") else "free",
            "expiration": format_unix_timestamp(user.get("premiumUntil")),
        }
