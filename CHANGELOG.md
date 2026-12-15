# Changelog

All notable changes to **Debrid Hub** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-15

### Added
- **More Debrid Providers**: Added support for **AllDebrid**, **TorBox**, **Debrid-Link**, and **Premiumize** alongside Real-Debrid.
- **Extension & Queue Improvements**: Added one-click **Retry** for failed jobs, live cloud-caching progress, direct Debrid status links, adaptive timeouts for larger torrents, and non-blocking extension/server version-mismatch notices.
- **Easier Setup & Mobile Install**: Added PWA Add-to-Home-Screen support, direct server setup links in Extension Settings, and a browser-aware dismissible extension banner in the Web Dashboard.

### Fixed & Changed
- **Download & Extraction**: Weighted multi-file download progress by byte size and hardened `.zip` / `.7z` temporary file cleanup.
- **Container Permissions**: Added non-root privilege dropping via `su-exec` (`PUID` / `PGID` / `UMASK`) while maintaining full backwards compatibility with `v0.2.0` extensions and `/config` files.
- **CI, Security & Packaging**: Added automated security scanning, Tier 1A/Tier 2/Playwright/Marionette E2E suites, Docker Hub mirroring, and reproducible Firefox AMO source packaging.

## [0.2.0] - 2026-11-24

### Added
- **Server (`server/`)**: Lightweight FastAPI + `aria2c` + `unrar`/`7z` Alpine daemon with SQLite job persistence (`jobs.db`), real-time SSE updates (`/api/status/stream`), qBittorrent Web API v2 emulation (`/api/v2/*`) for Sonarr/Radarr/Prowlarr, and Vanilla TypeScript + Tailwind CSS Web Dashboard.
- **Browser Extension (`extension/`)**: Unified Manifest V3 Chrome & Firefox extension with context-menu queuing, multi-profile server settings, active-tab file-page detection, Click'n'Load (`127.0.0.1:9666`) interception, and live SSE queue monitoring.
- **Legal & Licensing**: GNU GPLv3 (`GPL-3.0-or-later`) license and dual-use disclaimer.
