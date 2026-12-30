# Debrid Hub

A lightweight, self-hosted download manager (**< 50 MB RAM**) for **debrid** (cloud download) services—built on Alpine Linux with FastAPI, `aria2c` multi-connection downloads, automatic archive extraction (`.rar`, `.zip`, `.7z`), persistent SQLite queue recovery, and a built-in Web Dashboard + Chrome/Firefox browser extension.

**What is a debrid service?** A paid cloud service (such as **Real-Debrid**, **AllDebrid**, **TorBox**, **Premiumize**, or **Debrid-Link**) that fetches files from slow file-hosting sites or torrents on fast servers for you, giving you direct high-speed download links. Debrid Hub requires your own account with a supported provider and saves files straight to your NAS or home server.

**Latest Release (`v0.3.0`):** Added support for AllDebrid, TorBox, Debrid-Link, and Premiumize, live cloud-caching progress, and non-blocking extension/server version-mismatch notices.

- **Website & Guide:** https://progiwell.com/tools/debrid-hub/
- **Release Status:** https://progiwell.com/status/
- **Chrome Extension:** https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb
- **Firefox Extension:** https://addons.mozilla.org/en-US/firefox/addon/debrid-hub/
- **Source Code & Docs:** https://github.com/progiwell/debrid-hub
- **Unraid Template:** https://github.com/progiwell/unraid-templates
- **Issues & Support:** https://github.com/progiwell/debrid-hub/issues

## Supported Architectures

`linux/amd64` and `linux/arm64` (Synology NAS, Unraid, TrueNAS SCALE, Proxmox, Raspberry Pi, Linux).

## Image Tags

- `latest` — Stable production releases (`prod` branch and `v*.*.*` releases)
- `edge` — Latest development builds (`main` branch)
- `vX.Y.Z` — Pinned semantic versions (`vX.Y.Z`, `X.Y.Z`, and `X.Y`)

## Quick Start (`docker-compose.yml`)

```yaml
services:
  debrid-hub:
    image: progiwell/debrid-hub:latest
    container_name: debrid-hub
    restart: unless-stopped
    ports:
      - "38415:8080"
    environment:
      - RD_API_KEY=your_real_debrid_api_token
      - PUID=1000
      - PGID=1000
      - UMASK=002
      - ARIA2C_MAX_CONNECTIONS=16
      - ARIA2C_SPLIT=16
      - AUTO_EXTRACT=true
      - CLEANUP_AFTER_EXTRACT=true
    volumes:
      - /path/to/downloads:/downloads
      - /path/to/config:/config
    mem_limit: 256m
```

Open `http://<your-nas-ip>:38415` to access the Web Dashboard and configure settings persistently without editing `.env` files.

## Legal & License

Open-source under **GPL-3.0** ([LICENSE](https://github.com/progiwell/debrid-hub/blob/main/LICENSE)). Debrid Hub is an independent, open-source project and is **not** affiliated with, endorsed by, or sponsored by Real-Debrid, AllDebrid, TorBox, Premiumize, or Debrid-Link. All trademarks belong to their respective owners.

Debrid Hub is a general-purpose, client-side API interface and self-hosted download manager for lawful personal and self-hosted file transfers; users are solely responsible for all URLs, credentials, and files processed.
