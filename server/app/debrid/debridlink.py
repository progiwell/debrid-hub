"""Debrid-Link REST API v2 provider implementation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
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

_ACCOUNT_TYPES: dict[int, str] = {
    0: "free",
    1: "premium",
    2: "lifetime",
}


def _extract_hoster_files(payload: Any) -> list[ResolvedFile]:
    """Extract ResolvedFile entries from Debrid-Link /downloader/add response."""
    entries = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
    resolved: list[ResolvedFile] = []
    for entry in entries:
        dl = entry.get("downloadUrl") or entry.get("url")
        if dl:
            resolved.append(
                ResolvedFile(
                    url=dl,
                    filename=entry.get("filename") or entry.get("name"),
                    filesize=entry.get("filesize") if entry.get("filesize") is not None else entry.get("size"),
                )
            )
    return resolved


def _normalize_seedbox_status(info: dict[str, Any], done: bool) -> str:
    """Map Debrid-Link seedbox fields into standard CloudProgress status labels."""
    if done:
        return "downloaded"
    raw_status = info.get("status")
    status_code = int(raw_status) if isinstance(raw_status, int) and not isinstance(raw_status, bool) else None
    if info.get("waiting") or status_code in (1, 3):
        return "queued"
    if status_code == 2:
        return "compressing"
    if status_code in (5, 6):
        return "uploading"
    return "downloading"


class DebridLinkProvider(BaseDebridProvider):
    """Client for interacting with Debrid-Link REST API v2."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://debrid-link.com/api/v2",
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
        """Issue an authenticated HTTP request to the Debrid-Link REST API."""
        if not self.api_key:
            raise ValueError("Debrid-Link API key is required but was not provided.")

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
            provider_label="Debrid-Link",
        )

    def _unwrap(self, response: httpx.Response, endpoint: str) -> Any:
        """Validate Debrid-Link response envelope and return the value field."""
        payload = response.json()
        if payload.get("success") is False or payload.get("status") == "error":
            detail = payload.get("error") or str(payload)
            raise RuntimeError(f"Debrid-Link API error ({endpoint}): {detail}")
        return payload.get("value")

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the Debrid-Link web manager URL for the given link type."""
        return get_provider_manager_url("debridlink", link_type)

    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Unrestrict a file hoster URL via POST /downloader/add."""
        response = await self._request("POST", "/downloader/add", data={"url": link})
        value = self._unwrap(response, "/downloader/add")
        if isinstance(value, list):
            return {"items": value}
        return value if isinstance(value, dict) else {}

    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Submit a magnet URI or info-hash to Debrid-Link seedbox."""
        response = await self._request(
            "POST",
            "/seedbox/add",
            data={"url": magnet, "async": "true"},
        )
        value = self._unwrap(response, "/seedbox/add")
        return value if isinstance(value, dict) else {}

    async def add_torrent_file(
        self,
        torrent_bytes: bytes,
        filename: str = "upload.torrent",
    ) -> dict[str, Any]:
        """Upload a raw .torrent file to Debrid-Link via POST /seedbox/add."""
        response = await self._request(
            "POST",
            "/seedbox/add",
            data={"async": "true"},
            files={"file": (filename, torrent_bytes, "application/x-bittorrent")},
        )
        value = self._unwrap(response, "/seedbox/add")
        return value if isinstance(value, dict) else {}

    async def get_seedbox_item(self, torrent_id: str) -> dict[str, Any]:
        """Fetch current status and file list for a Debrid-Link seedbox item."""
        response = await self._request("GET", "/seedbox/list", params={"ids": str(torrent_id)})
        value = self._unwrap(response, "/seedbox/list")
        if isinstance(value, dict) and value:
            if value.get("id") is not None and str(value.get("id")) == str(torrent_id):
                return value
            raise RuntimeError(f"Torrent {torrent_id} not found in Debrid-Link /seedbox/list: {value}")
        if isinstance(value, list):
            for item in value:
                if str(item.get("id")) == str(torrent_id):
                    return item
        raise RuntimeError(f"Torrent {torrent_id} not found in Debrid-Link /seedbox/list: {value}")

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
            raw_result = await self.unrestrict_link(url)
            payload = raw_result.get("items") if "items" in raw_result else raw_result
            resolved = _extract_hoster_files(payload)
            if not resolved:
                raise RuntimeError(f"No download URL in Debrid-Link response: {raw_result}")
            await emit_progress(
                on_progress,
                CloudProgress(
                    status="downloaded",
                    progress=100.0,
                    filename=resolved[0].filename,
                    debrid_url=self.get_manager_url(LinkType.HOSTER),
                ),
            )
            return resolved

        added = await self.add_magnet(url)
        torrent_id = added.get("id")
        if not torrent_id:
            raise RuntimeError(f"No torrent ID returned by Debrid-Link /seedbox/add: {added}")

        manager_url = self.get_manager_url(link_type)
        item_label = f"Torrent {torrent_id}"

        async def _fetch_snapshot() -> PollSnapshot:
            info = await self.get_seedbox_item(str(torrent_id))
            raw_pct = info.get("downloadPercent")
            progress_val = round(min(max(float(raw_pct), 0.0), 100.0), 1) if raw_pct is not None else None
            files = info.get("files") or []
            done = (progress_val is not None and progress_val >= 100.0) and bool(files)
            error_msg = info.get("errorString") or info.get("error")
            failed = (not done) and bool(error_msg)

            raw_status = info.get("status")
            status_code = (
                int(raw_status) if isinstance(raw_status, int) and not isinstance(raw_status, bool) else None
            )
            normalized_status = _normalize_seedbox_status(info, done)

            raw_speed = info.get("downloadSpeed")
            speed_int = int(raw_speed) if raw_speed is not None else None
            raw_seeders = info.get("peersConnected") if info.get("peersConnected") is not None else info.get("seeders")
            seeders_int = int(raw_seeders) if raw_seeders is not None else None

            return PollSnapshot(
                done=done,
                failed=failed,
                error_message=f"{item_label} failed with error: {error_msg}" if failed else None,
                is_active=(not done and status_code == 2),
                progress=CloudProgress(
                    status=normalized_status,
                    progress=100.0 if done else progress_val,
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

        files = info.get("files") or []
        resolved = [
            ResolvedFile(
                url=f["downloadUrl"],
                filename=f.get("name"),
                filesize=f.get("size"),
            )
            for f in files
            if f.get("downloadUrl")
        ]
        if not resolved:
            raise RuntimeError(f"No downloadable files returned by Debrid-Link for torrent {torrent_id}")
        return resolved

    async def test_account(self) -> dict[str, Any]:
        """Validate Debrid-Link API token and return account info."""
        response = await self._request("GET", "/account/infos")
        data = self._unwrap(response, "/account/infos")
        user = data if isinstance(data, dict) else {}

        acct_type = user.get("accountType")
        if isinstance(acct_type, int) and not isinstance(acct_type, bool) and acct_type in _ACCOUNT_TYPES:
            plan = _ACCOUNT_TYPES[acct_type]
        else:
            plan = "premium" if user.get("isPremium") else "free"

        expiration = format_unix_timestamp(user.get("premiumExpire"))
        if expiration is None and user.get("premiumLeft"):
            left = float(user["premiumLeft"])
            if left > 0:
                expiration = (
                    (datetime.now(UTC) + timedelta(seconds=left)).isoformat().replace("+00:00", "Z")
                )

        return {
            "valid": True,
            "provider": "debridlink",
            "username": user.get("username", "unknown"),
            "email": user.get("email"),
            "type": plan,
            "expiration": expiration,
        }
