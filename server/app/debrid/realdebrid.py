"""Real-Debrid REST API provider implementation."""

from __future__ import annotations

import asyncio
import inspect
from time import monotonic
from typing import Any

import httpx

from app.debrid.base import (
    BaseDebridProvider,
    CloudProgressCallback,
    classify_url,
    format_cloud_speed,
    get_provider_manager_url,
)
from app.schemas import CloudProgress, LinkType, ResolvedFile


async def _emit_progress(
    on_progress: CloudProgressCallback | None,
    update: CloudProgress,
) -> None:
    """Invoke a sync or async progress callback safely."""
    if on_progress is None:
        return
    result = on_progress(update)
    if inspect.isawaitable(result):
        await result


class RealDebridProvider(BaseDebridProvider):
    """Client for interacting with Real-Debrid REST API v1.0."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.real-debrid.com/rest/1.0",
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
    ) -> httpx.Response:
        """Issue an authenticated HTTP request to the Real-Debrid REST API."""
        if not self.api_key:
            raise ValueError("Real-Debrid API key is required but was not provided.")

        url = f"{self.base_url}{endpoint}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

        if self._client is not None:
            response = await self._client.request(
                method=method,
                url=url,
                headers=headers,
                params=params,
                data=data,
            )
        else:
            async with self._create_client() as direct_client:
                response = await direct_client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    data=data,
                )

        if response.is_error:
            raise RuntimeError(
                f"Real-Debrid API error {response.status_code} ({method} {endpoint}): {response.text}"
            )
        return response

    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Unrestrict a hoster or Real-Debrid torrent link into a direct CDN URL."""
        response = await self._request("POST", "/unrestrict/link", data={"link": link})
        return response.json()

    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Add a magnet link to Real-Debrid torrents."""
        response = await self._request("POST", "/torrents/addMagnet", data={"magnet": magnet})
        return response.json()

    async def select_files(self, torrent_id: str, files: str = "all") -> None:
        """Select files within a Real-Debrid torrent to start caching/downloading."""
        await self._request(
            "POST", f"/torrents/selectFiles/{torrent_id}", data={"files": files}
        )

    async def get_torrent_info(self, torrent_id: str) -> dict[str, Any]:
        """Retrieve current status and generated links for a Real-Debrid torrent."""
        response = await self._request("GET", f"/torrents/info/{torrent_id}")
        return response.json()

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the Real-Debrid web manager URL for the given link type."""
        return get_provider_manager_url("realdebrid", link_type)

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
            download_url = result.get("download")
            if not download_url:
                raise RuntimeError(f"No download URL in Real-Debrid response: {result}")
            filename = result.get("filename")
            filesize = result.get("filesize")
            await _emit_progress(
                on_progress,
                CloudProgress(
                    status="downloaded",
                    progress=100.0,
                    filename=filename,
                    debrid_url=self.get_manager_url(LinkType.HOSTER),
                ),
            )
            return [ResolvedFile(url=download_url, filename=filename, filesize=filesize)]

        # Magnet flow
        magnet_res = await self.add_magnet(url)
        torrent_id = magnet_res.get("id")
        if not torrent_id:
            raise RuntimeError(
                f"No torrent ID returned by Real-Debrid addMagnet: {magnet_res}"
            )

        await self.select_files(torrent_id, files="all")

        active_states = {"downloading", "compressing", "uploading"}
        terminal_error_states = {"magnet_error", "error", "virus", "dead"}
        info: dict[str, Any] = {}
        started_at = monotonic()
        last_activity_at = started_at
        last_progress = -1.0
        stalled_attempts = 0
        manager_url = self.get_manager_url(link_type)

        while True:
            info = await self.get_torrent_info(torrent_id)
            status = str(info.get("status") or "")
            raw_progress = info.get("progress")
            raw_speed = info.get("speed")
            raw_seeders = info.get("seeders")
            filename = info.get("filename") or info.get("original_filename")

            progress_val = float(raw_progress) if raw_progress is not None else None
            speed_int = int(raw_speed) if raw_speed is not None else None
            seeders_int = int(raw_seeders) if raw_seeders is not None else None

            await _emit_progress(
                on_progress,
                CloudProgress(
                    status=status or None,
                    progress=progress_val,
                    speed=speed_int,
                    speed_display=format_cloud_speed(speed_int),
                    seeders=seeders_int,
                    filename=filename,
                    debrid_url=manager_url,
                ),
            )

            if status == "downloaded":
                break
            if status in terminal_error_states:
                raise RuntimeError(f"Torrent {torrent_id} failed with status: {status}")

            is_progressing = False
            if progress_val is not None and progress_val > last_progress:
                last_progress = progress_val
                is_progressing = True

            speed_positive = speed_int is not None and speed_int > 0
            now = monotonic()
            if status in active_states and (
                is_progressing or speed_positive or status in {"compressing", "uploading"}
            ):
                last_activity_at = now
                stalled_attempts = 0
            else:
                stalled_attempts += 1

            if now - started_at >= max_timeout:
                raise TimeoutError(
                    f"Torrent {torrent_id} did not finish downloading within timeout ({int(max_timeout)}s, last status: {status})"
                )
            if max_attempts is not None:
                if stalled_attempts >= max_attempts:
                    raise TimeoutError(
                        f"Torrent {torrent_id} did not finish downloading within timeout (last status: {status})"
                    )
            elif now - last_activity_at >= stall_timeout:
                raise TimeoutError(
                    f"Torrent {torrent_id} did not finish downloading within timeout (stalled for {int(stall_timeout)}s, last status: {status})"
                )

            await asyncio.sleep(poll_interval)

        links = info.get("links", [])
        semaphore = asyncio.Semaphore(5)

        async def _unrestrict_link_item(item_link: str) -> ResolvedFile | None:
            async with semaphore:
                unrestricted = await self.unrestrict_link(item_link)
                dl = unrestricted.get("download")
                if dl:
                    return ResolvedFile(
                        url=dl,
                        filename=unrestricted.get("filename"),
                        filesize=unrestricted.get("filesize"),
                    )
                return None

        tasks = [_unrestrict_link_item(link) for link in links]
        results = await asyncio.gather(*tasks)
        return [r for r in results if r is not None]

    async def test_account(self) -> dict[str, Any]:
        """Validate Real-Debrid API token and return account info."""
        response = await self._request("GET", "/user")
        data = response.json()
        return {
            "valid": True,
            "provider": "realdebrid",
            "username": data.get("username", "unknown"),
            "email": data.get("email"),
            "type": data.get("type", "unknown"),
            "expiration": data.get("expiration"),
        }


# Backwards compatibility alias
RealDebridClient = RealDebridProvider
