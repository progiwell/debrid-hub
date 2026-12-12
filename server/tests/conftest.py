"""Shared pytest configuration and custom marker registration."""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Register integration and live-test markers regardless of working directory."""
    config.addinivalue_line(
        "markers",
        "container_e2e: Deterministic Docker container end-to-end tests (requires RUN_CONTAINER_E2E=1 and Docker)",
    )
    config.addinivalue_line(
        "markers",
        "live: IP-safe live Real-Debrid smoke tests (requires RUN_LIVE_TESTS=1 and RD_API_KEY)",
    )
