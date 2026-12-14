"""Premiumize.me REST API v1 provider implementation."""

from __future__ import annotations

from typing import Any

import httpx

from app.debrid.base import (
    BaseDebridProvider,
    CloudProgressCallback,
    PollSnapshot,
    classify_url,
    emit_progress,
    format_unix_timestamp,
    get_provider_manager_url,
    poll_until_ready,
)
from app.schemas import CloudProgress, LinkType, ResolvedFile

_ERROR_STATES = {"error", "timeout", "banned", "deleted"}
_ACTIVE_STATES = {"finishing"}


def _extract_directdl_files(data: dict[str, Any]) -> list[ResolvedFile]:
    """Extract ResolvedFile entries from Premiumize /transfer/directdl response."""
    resolved: list[ResolvedFile] = []
    content = data.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            dl = item.get("link") or item.get("stream_link")
            if dl:
                resolved.append(
                    ResolvedFile(
                        url=dl,
                        filename=item.get("name") or item.get("path"),
                        filesize=item.get("size"),
                    )
                )
    if not resolved and data.get("location"):
        resolved.append(
            ResolvedFile(
                url=data["location"],
                filename=data.get("filename"),
                filesize=data.get("filesize"),
            )
        )
    return resolved


class PremiumizeProvider(BaseDebridProvider):
    """Client for interacting with Premiumize.me REST API."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://www.premiumize.me/api",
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
        """Issue an authenticated HTTP request to the Premiumize REST API."""
        if not self.api_key:
            raise ValueError("Premiumize API key is required but was not provided.")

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
            provider_label="Premiumize",
        )

    def _unwrap(self, response: httpx.Response, endpoint: str) -> dict[str, Any]:
        """Validate Premiumize response status and return JSON dictionary."""
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("status") != "success":
            msg = payload.get("message", str(payload)) if isinstance(payload, dict) else str(payload)
            raise RuntimeError(f"Premiumize API error ({endpoint}): {msg}")
        return payload

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the Premiumize web manager URL for the given link type."""
        return get_provider_manager_url("premiumize", link_type)

    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Resolve a hoster or cached magnet link via POST /transfer/directdl."""
        response = await self._request("POST", "/transfer/directdl", data={"src": link})
        return self._unwrap(response, "/transfer/directdl")

    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Queue an uncached magnet or link via POST /transfer/create."""
        response = await self._request("POST", "/transfer/create", data={"src": magnet})
        return self._unwrap(response, "/transfer/create")

    async def add_torrent_file(
        self,
        torrent_bytes: bytes,
        filename: str = "upload.torrent",
    ) -> dict[str, Any]:
        """Upload a raw .torrent file via POST /transfer/create."""
        response = await self._request(
            "POST",
            "/transfer/create",
            files={"file": (filename, torrent_bytes, "application/x-bittorrent")},
        )
        return self._unwrap(response, "/transfer/create")

    async def get_transfer_status(self, transfer_id: str) -> dict[str, Any]:
        """Fetch current transfer entry from GET /transfer/list."""
        response = await self._request("GET", "/transfer/list")
        data = self._unwrap(response, "/transfer/list")
        transfers = data.get("transfers") or []
        if isinstance(transfers, list):
            for item in transfers:
                if isinstance(item, dict) and str(item.get("id")) == str(transfer_id):
                    return item
        raise RuntimeError(f"Transfer {transfer_id} not found in Premiumize /transfer/list: {data}")

    async def _collect_folder_files(self, folder_id: str) -> list[ResolvedFile]:
        """Collect all downloadable files inside a Premiumize cloud folder."""
        files: list[ResolvedFile] = []
        queue: list[str] = [folder_id]
        visited: set[str] = set()

        while queue:
            current_id = queue.pop(0)
            if current_id in visited:
                continue
            visited.add(current_id)

            response = await self._request("GET", "/folder/list", params={"id": current_id})
            data = self._unwrap(response, "/folder/list")
            for entry in data.get("content") or []:
                if not isinstance(entry, dict):
                    continue
                if entry.get("type") == "folder" and entry.get("id"):
                    queue.append(str(entry["id"]))
                else:
                    dl = entry.get("link") or entry.get("stream_link")
                    if dl:
                        files.append(
                            ResolvedFile(
                                url=dl,
                                filename=entry.get("name"),
                                filesize=entry.get("size"),
                            )
                        )
        return files

    async def _get_item_details(self, item_id: str) -> list[ResolvedFile]:
        """Fetch download metadata for a single Premiumize cloud item."""
        response = await self._request("GET", "/item/details", params={"id": item_id})
        data = self._unwrap(response, "/item/details")
        dl = data.get("link") or data.get("stream_link")
        if not dl:
            return []
        return [
            ResolvedFile(
                url=dl,
                filename=data.get("name"),
                filesize=data.get("size"),
            )
        ]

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
            direct = await self.unrestrict_link(url)
            resolved = _extract_directdl_files(direct)
            if not resolved:
                raise RuntimeError(f"No download URL in Premiumize response: {direct}")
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

        # Try instant directdl first for cached magnets
        try:
            direct = await self.unrestrict_link(url)
            resolved = _extract_directdl_files(direct)
            if resolved:
                await emit_progress(
                    on_progress,
                    CloudProgress(
                        status="downloaded",
                        progress=100.0,
                        filename=resolved[0].filename,
                        debrid_url=self.get_manager_url(link_type),
                    ),
                )
                return resolved
        except RuntimeError:
            pass

        created = await self.add_magnet(url)
        transfer_id = created.get("id")
        if not transfer_id:
            raise RuntimeError(f"No transfer ID returned by Premiumize /transfer/create: {created}")

        manager_url = self.get_manager_url(link_type)
        item_label = f"Transfer {transfer_id}"

        async def _fetch_snapshot() -> PollSnapshot:
            info = await self.get_transfer_status(str(transfer_id))
            raw_status = str(info.get("status") or "").strip().lower()
            raw_progress = info.get("progress")
            if raw_status in ("finished", "seeding"):
                progress_val: float | None = 100.0
            elif raw_progress is not None:
                val = float(raw_progress)
                if 0.0 <= val <= 1.0:
                    val *= 100.0
                progress_val = round(min(max(val, 0.0), 100.0), 1)
            else:
                progress_val = None

            has_target = bool(info.get("folder_id") or info.get("file_id"))
            done = raw_status in ("finished", "seeding") and has_target
            failed = raw_status in _ERROR_STATES
            normalized_status = (
                "downloaded"
                if done
                else ("queued" if raw_status == "waiting" else ("downloading" if raw_status == "running" else raw_status or "downloading"))
            )

            return PollSnapshot(
                done=done,
                failed=failed,
                error_message=(
                    f"{item_label} failed with status: {info.get('message') or raw_status}"
                    if failed
                    else None
                ),
                is_active=(not done and raw_status in _ACTIVE_STATES),
                progress=CloudProgress(
                    status=normalized_status,
                    progress=progress_val,
                    filename=info.get("name") or created.get("name"),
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

        resolved_files: list[ResolvedFile] = []
        if info.get("file_id"):
            resolved_files = await self._get_item_details(str(info["file_id"]))
        elif info.get("folder_id"):
            resolved_files = await self._collect_folder_files(str(info["folder_id"]))

        if not resolved_files:
            raise RuntimeError(f"No downloadable files returned by Premiumize for transfer {transfer_id}")
        return resolved_files

    async def test_account(self) -> dict[str, Any]:
        """Validate Premiumize API key and return account info."""
        data = self._unwrap(await self._request("GET", "/account/info"), "/account/info")
        premium_until = data.get("premium_until")
        is_premium = bool(premium_until and float(premium_until) > 0)
        return {
            "valid": True,
            "provider": "premiumize",
            "username": str(data.get("customer_id") or "unknown"),
            "email": None,
            "type": "premium" if is_premium else "free",
            "expiration": format_unix_timestamp(premium_until),
        }
