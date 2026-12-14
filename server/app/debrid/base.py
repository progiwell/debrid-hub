"""Abstract base class for all Debrid providers."""

from __future__ import annotations

import abc
import asyncio
import inspect
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any, Self

import httpx

from app.schemas import CloudProgress, LinkType, ResolvedFile

CloudProgressCallback = Callable[[CloudProgress], Awaitable[None] | None]


async def emit_progress(
    on_progress: CloudProgressCallback | None,
    update: CloudProgress,
) -> None:
    """Invoke a sync or async CloudProgress callback safely."""
    if on_progress is None:
        return
    result = on_progress(update)
    if inspect.isawaitable(result):
        await result


def format_unix_timestamp(ts: float | None) -> str | None:
    """Convert a positive Unix epoch timestamp to an ISO-8601 UTC string."""
    if ts is None:
        return None
    val = float(ts)
    if val <= 0:
        return None
    return datetime.fromtimestamp(val, tz=UTC).isoformat().replace("+00:00", "Z")


def format_cloud_speed(speed_bps: float | None) -> str | None:
    """Format raw bytes-per-second speed into a human-readable string."""
    if speed_bps is None or speed_bps < 0:
        return None
    val = float(speed_bps)
    if val < 1024:
        return f"{round(val)} B/s"
    for unit in ("KB/s", "MB/s", "GB/s"):
        val /= 1024.0
        if val < 1024.0 or unit == "GB/s":
            formatted = f"{val:.1f}".rstrip("0").rstrip(".")
            return f"{formatted} {unit}"
    return None


def get_provider_manager_url(provider_name: str, link_type: LinkType | str) -> str:
    """Return the provider's web manager URL for a given link type."""
    normalized = (provider_name or "").strip().lower()
    lt = link_type.value if isinstance(link_type, LinkType) else str(link_type or "").strip().lower()
    is_hoster = lt == LinkType.HOSTER.value

    if normalized in ("realdebrid", "real-debrid", "rd"):
        return "https://real-debrid.com/downloads" if is_hoster else "https://real-debrid.com/torrents"
    if normalized in ("alldebrid", "all-debrid", "ad"):
        return "https://alldebrid.com/links/" if is_hoster else "https://alldebrid.com/magnets/"
    if normalized in ("torbox", "tb"):
        return "https://torbox.app/dashboard"
    if normalized in ("debridlink", "debrid-link", "dl"):
        return (
            "https://debrid-link.com/webapp/downloader"
            if is_hoster
            else "https://debrid-link.com/webapp/seedbox"
        )
    if normalized in ("premiumize", "premiumize.me", "pm"):
        return "https://www.premiumize.me/files" if is_hoster else "https://www.premiumize.me/transfers"
    return "https://real-debrid.com/torrents"


@dataclass
class PollSnapshot:
    """Normalized state returned by a single provider status poll."""

    done: bool
    progress: CloudProgress
    failed: bool = False
    error_message: str | None = None
    is_active: bool = False
    payload: Any = None


async def poll_until_ready(
    fetch_snapshot: Callable[[], Awaitable[PollSnapshot]],
    *,
    item_label: str,
    poll_interval: float = 2.0,
    max_stalled_attempts: int | None = None,
    stall_timeout: float = 180.0,
    max_timeout: float = 1800.0,
    on_progress: CloudProgressCallback | None = None,
) -> Any:
    """Poll a provider status callback until ready, failed, stalled, or timed out.

    ``max_stalled_attempts`` bounds consecutive stalled polls (resetting whenever
    progress advances or the provider reports active transfer), while ``max_timeout``
    enforces a hard wall-clock upper bound.
    """
    started_at = monotonic()
    last_activity_at = started_at
    last_progress = -1.0
    stalled_attempts = 0

    while True:
        snapshot = await fetch_snapshot()
        await emit_progress(on_progress, snapshot.progress)

        if snapshot.done:
            return snapshot.payload
        if snapshot.failed:
            raise RuntimeError(snapshot.error_message or f"{item_label} failed")

        progress_val = snapshot.progress.progress
        speed_int = snapshot.progress.speed
        is_progressing = False
        if progress_val is not None and progress_val > last_progress:
            last_progress = progress_val
            is_progressing = True

        speed_positive = speed_int is not None and speed_int > 0
        now = monotonic()
        if snapshot.is_active or is_progressing or speed_positive:
            last_activity_at = now
            stalled_attempts = 0
        else:
            stalled_attempts += 1

        if now - started_at >= max_timeout:
            raise TimeoutError(
                f"{item_label} did not finish downloading within timeout ({int(max_timeout)}s, last status: {snapshot.progress.status})"
            )
        if max_stalled_attempts is not None:
            if stalled_attempts >= max_stalled_attempts:
                raise TimeoutError(
                    f"{item_label} did not finish downloading within timeout (last status: {snapshot.progress.status})"
                )
        elif now - last_activity_at >= stall_timeout:
            raise TimeoutError(
                f"{item_label} did not finish downloading within timeout (stalled for {int(stall_timeout)}s, last status: {snapshot.progress.status})"
            )

        await asyncio.sleep(poll_interval)


def is_info_hash(text: str) -> bool:
    """Check if text is a 40-character hex or 32-character base32 torrent info-hash."""
    cleaned = text.strip()
    return bool(
        re.fullmatch(r"[a-fA-F0-9]{40}", cleaned) or re.fullmatch(r"[a-zA-Z2-7]{32}", cleaned)
    )


def classify_url(url: str) -> LinkType:
    """Classify whether an input URL is a magnet URI, a torrent file, or a direct/hoster URL."""
    cleaned = url.strip()
    if cleaned.lower().startswith("magnet:?") and "xt=urn:" in cleaned.lower():
        return LinkType.MAGNET
    if is_info_hash(cleaned):
        return LinkType.MAGNET
    if cleaned.lower().endswith(".torrent") or cleaned.lower().startswith("torrent:"):
        return LinkType.TORRENT
    return LinkType.HOSTER



class BaseDebridProvider(abc.ABC):
    """Abstract base class establishing the contract for Multi-Debrid providers."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = client
        self._owns_client = False

    def _create_client(self) -> httpx.AsyncClient:
        """Create a new httpx.AsyncClient with appropriate environment fallbacks."""
        try:
            return httpx.AsyncClient(timeout=self.timeout)
        except httpx.InvalidURL:
            # Handle environments where NO_PROXY contains bracketed IPv6 notation (e.g. [::1])
            return httpx.AsyncClient(timeout=self.timeout, trust_env=False)

    async def __aenter__(self) -> Self:
        if self._client is None:
            self._client = self._create_client()
            self._owns_client = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP client session if owned by this instance."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
            self._owns_client = False

    async def _http_request(
        self,
        method: str,
        endpoint: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        provider_label: str = "Debrid",
    ) -> httpx.Response:
        """Execute an HTTP request reusing the active client session or a temporary one."""
        url = f"{self.base_url}{endpoint}"
        request_kwargs: dict[str, Any] = {
            "method": method,
            "url": url,
            "headers": headers,
            "params": params,
            "data": data,
        }
        if files is not None:
            request_kwargs["files"] = files

        if self._client is not None:
            response = await self._client.request(**request_kwargs)
        else:
            async with self._create_client() as direct_client:
                response = await direct_client.request(**request_kwargs)

        if response.is_error:
            raise RuntimeError(
                f"{provider_label} API error {response.status_code} ({method} {endpoint}): {response.text}"
            )
        return response

    @abc.abstractmethod
    async def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Issue an authenticated HTTP request to the provider API."""
        raise NotImplementedError

    @abc.abstractmethod
    async def unrestrict_link(self, link: str) -> dict[str, Any]:
        """Unrestrict a file hoster link into direct CDN metadata."""
        raise NotImplementedError

    @abc.abstractmethod
    async def add_magnet(self, magnet: str) -> dict[str, Any]:
        """Add a magnet link to the provider cloud."""
        raise NotImplementedError

    def get_manager_url(self, link_type: LinkType | str) -> str:
        """Return the web manager URL for inspecting items on this provider."""
        return get_provider_manager_url("realdebrid", link_type)

    @abc.abstractmethod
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
        raise NotImplementedError

    async def resolve_to_direct_links(
        self,
        url: str,
        poll_interval: float = 2.0,
        max_attempts: int | None = None,
        stall_timeout: float = 180.0,
        max_timeout: float = 1800.0,
        on_progress: CloudProgressCallback | None = None,
    ) -> list[str]:
        """Resolve either a magnet URI or hoster link into direct URLs."""
        files = await self.resolve_to_direct_files(
            url,
            poll_interval=poll_interval,
            max_attempts=max_attempts,
            stall_timeout=stall_timeout,
            max_timeout=max_timeout,
            on_progress=on_progress,
        )
        return [f.url for f in files]

    @abc.abstractmethod
    async def test_account(self) -> dict[str, Any]:
        """Test API key validity and return provider account status."""
        raise NotImplementedError
