"""Multi-Debrid provider package and factory."""

from __future__ import annotations

from typing import Any

from app.debrid.alldebrid import AllDebridProvider
from app.debrid.base import (
    BaseDebridProvider,
    CloudProgressCallback,
    classify_url,
    format_cloud_speed,
    get_provider_manager_url,
    is_info_hash,
)
from app.debrid.debridlink import DebridLinkProvider
from app.debrid.premiumize import PremiumizeProvider
from app.debrid.realdebrid import RealDebridClient, RealDebridProvider
from app.debrid.torbox import TorBoxProvider

SUPPORTED_PROVIDERS: list[str] = ["realdebrid", "alldebrid", "torbox", "debridlink", "premiumize"]


def get_debrid_provider(
    provider_name: str,
    api_key: str,
    base_url: str | None = None,
    **kwargs: Any,
) -> BaseDebridProvider:
    """Instantiate and return the appropriate Debrid provider."""
    normalized = provider_name.strip().lower()
    extra_kwargs = dict(kwargs)
    if base_url:
        extra_kwargs["base_url"] = base_url

    if normalized in ("realdebrid", "real-debrid", "rd"):
        return RealDebridProvider(api_key=api_key, **extra_kwargs)
    if normalized in ("alldebrid", "all-debrid", "ad"):
        return AllDebridProvider(api_key=api_key, **extra_kwargs)
    if normalized in ("torbox", "tb"):
        return TorBoxProvider(api_key=api_key, **extra_kwargs)
    if normalized in ("debridlink", "debrid-link", "dl"):
        return DebridLinkProvider(api_key=api_key, **extra_kwargs)
    if normalized in ("premiumize", "premiumize.me", "pm"):
        return PremiumizeProvider(api_key=api_key, **extra_kwargs)

    raise ValueError(
        f"Unsupported debrid provider: '{provider_name}'. Supported: {', '.join(SUPPORTED_PROVIDERS)}"
    )


__all__ = [
    "SUPPORTED_PROVIDERS",
    "AllDebridProvider",
    "BaseDebridProvider",
    "CloudProgressCallback",
    "DebridLinkProvider",
    "PremiumizeProvider",
    "RealDebridClient",
    "RealDebridProvider",
    "TorBoxProvider",
    "classify_url",
    "format_cloud_speed",
    "get_debrid_provider",
    "get_provider_manager_url",
    "is_info_hash",
]
