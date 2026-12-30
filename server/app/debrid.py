"""Real-Debrid REST API client and URL classification (backwards-compatibility module)."""

from __future__ import annotations

from importlib import import_module

from app.debrid.base import BaseDebridProvider, classify_url, is_info_hash
from app.debrid.realdebrid import RealDebridClient, RealDebridProvider

get_debrid_provider = import_module("app.debrid").get_debrid_provider

__all__ = [
    "BaseDebridProvider",
    "RealDebridClient",
    "RealDebridProvider",
    "classify_url",
    "get_debrid_provider",
    "is_info_hash",
]
