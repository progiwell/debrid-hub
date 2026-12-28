# Chrome Web Store Listing — Debrid Hub

> Last Updated: 2026-12-28

## Store Listing

**Extension Name** [REQUIRED]
<!-- Must match manifest.json "name". Max 75 characters. -->
Debrid Hub

**Short Description** [REQUIRED]
<!-- Max 132 characters. Shown in search results and tiles. Be specific about function. -->
Send file links and torrents from your browser to your self-hosted home server—track progress and auto-extract archives.

**Detailed Description** [REQUIRED]
<!-- Plain text with line breaks for copy-paste directly into Chrome Web Store & Firefox Add-ons. -->
```text
Fast, automated downloads straight to your home server or NAS.

Debrid Hub sends file links and torrents from your browser to your own home server, fetches them through a cloud download ("debrid") service at full speed, and automatically unpacks archives when they finish—without bulky desktop download managers.

WHAT IS A DEBRID SERVICE?
A debrid service (such as Real-Debrid, AllDebrid, TorBox, Premiumize, or Debrid-Link) is a paid cloud service that downloads files from slow file-hosting sites or torrents on fast servers for you, giving you direct high-speed download links with no wait timers or browser clutter. Debrid Hub connects your browser directly to your own server so files save straight to your folders.

BEFORE YOU INSTALL (WHAT YOU NEED)
1. An account with a supported debrid provider (Real-Debrid, AllDebrid, TorBox, Premiumize, or Debrid-Link).
2. The free, open-source Debrid Hub server running in Docker (<50 MB RAM) on your NAS, home server, Raspberry Pi, or local computer:
   • Docker Hub: https://hub.docker.com/r/progiwell/debrid-hub
   • Unraid Community Applications
   • GitHub: https://github.com/progiwell/debrid-hub

If you don't have a debrid account or self-hosted server yet, this extension won't download files on its own.

WHY DEBRID HUB
• One Tiny Container — Replaces separate desktop downloaders and torrent apps with one lightweight Docker container built for Synology NAS, Unraid, Raspberry Pi, and home servers (with built-in API support for Sonarr/Radarr automation).
• Fewer Clicks — Right-click a link in your browser instead of copying URLs into web dashboards.
• Fully Automated — Resolves links through your debrid account, saves files straight to your server folders, and automatically extracts .rar, .zip, and .7z archives.

FEATURES
• Right-Click Capture — Send file hoster links, magnet links, selected text, or info-hashes from any page's context menu.
• One-Click Page Detection — Spots supported file-hoster pages you visit and shows a quick-send button in the popup.
• Click'n'Load Support — Captures Click'n'Load download buttons directly in the browser with no desktop helper app needed.
• Batch Links & .Torrent Upload — Paste multiple URLs at once, pick a destination subfolder, or drag and drop local .torrent files.
• Live Queue & Alerts — Watch resolving, cloud-caching, downloading, and extraction progress in real time, retry failed jobs in one click, and get optional desktop notifications when files finish.
• Multi-Server Profiles — Save and switch between servers (LAN, Tailscale, or reverse proxy) with optional API key protection.

HOW TO USE
1. Run the Debrid Hub Docker container on your NAS, home server, or computer (setup guide & FAQ: https://progiwell.com/tools/debrid-hub/#faq).
2. Click the Debrid Hub toolbar icon → Settings → enter your server URL (and optional API key).
3. Right-click any supported link, click a Click'n'Load button, or open the Add tab to paste links or drop a .torrent file.

PRIVACY
Debrid Hub never collects personal data, browsing history, or usage analytics. Your server address, optional API key, browser label, and preferences stay local in your browser and are sent only to the Debrid Hub server you configure.

PERMISSIONS
• Access data on websites you visit — Used only to capture Click'n'Load buttons you click and connect to the server URL you configure.
• Context menus — Adds "Download with Debrid Hub" when right-clicking links, selections, or supported file pages.
• Notifications — Shows optional desktop alerts when downloads queue or finish.
• Storage — Saves your server profiles, browser ID, and preferences locally.
• Alarms — Periodically updates the toolbar badge count and checks for completed downloads.

SUPPORT
Need setup help or found a bug? Visit https://progiwell.com/tools/debrid-hub/#support, open an issue at https://github.com/progiwell/debrid-hub/issues, or email support@progiwell.com.

Disclaimer: Debrid Hub is an independent, open-source project and is not affiliated with, endorsed by, or sponsored by Real-Debrid, AllDebrid, TorBox, Premiumize, or Debrid-Link. All trademarks belong to their respective owners.

Version 0.3.0 — Added AllDebrid, TorBox, Debrid-Link, and Premiumize support, live cloud-caching progress, failed-job retry, non-blocking version-mismatch notices, and server setup links.
```

**Category** [REQUIRED]
Productivity

**Single Purpose** [REQUIRED]
Send file links, magnet links, and .torrent files from your browser to your self-hosted Debrid Hub server and monitor download progress.

**Primary Language** [REQUIRED]
English

## Graphics & Assets

| Asset | Dimensions | Status | Filename |
|-------|-----------|--------|----------|
| Store Icon [REQUIRED] | 128×128 PNG | ✅ Ready | `extension/icons/icon-128.png` (`dist/store-assets/icon-128.png`) |
| Screenshot 1 [REQUIRED] | 1280×800 PNG | ✅ Ready | `dist/store-assets/screenshot-1-jobs-1280x800.png` |
| Screenshot 2 [RECOMMENDED] | 1280×800 PNG | ✅ Ready | `dist/store-assets/screenshot-2-add-1280x800.png` |
| Screenshot 3 [RECOMMENDED] | 1280×800 PNG | ✅ Ready | `dist/store-assets/screenshot-3-settings-1280x800.png` |
| Screenshot 4 | 1280×800 or 640×400 | ⬜ Optional | |
| Screenshot 5 | 1280×800 or 640×400 | ⬜ Optional | |
| Small Promo Tile [RECOMMENDED] | 440×280 PNG | ✅ Ready | `dist/store-assets/promo-small-440x280.png` |
| Marquee Promo Tile | 1400×560 PNG | ✅ Ready | `dist/store-assets/promo-marquee-1400x560.png` |

### Screenshot Notes
- **Screenshot 1 (`screenshot-1-jobs-1280x800.png`):** Shows *"Simplify your Debrid downloads"* alongside the **Jobs** tab with live active resolving/downloading progress, completed downloads, and browser vs. global queue filtering.
- **Screenshot 2 (`screenshot-2-add-1280x800.png`):** Shows the **Add** tab with multi-link paste input, optional subfolder routing, and `.torrent` drag-and-drop upload.
- **Screenshot 3 (`screenshot-3-settings-1280x800.png`):** Shows the **Settings** tab with saved server profile configuration (`:38415`), connection health check, browser device label, and desktop completion notification toggle.

## Permissions Justification

| Permission | Type | Justification |
|------------|------|---------------|
| `contextMenus` | permissions | Registers the "Download with Debrid Hub" right-click menu item so users can send links, selected text/info-hashes, or supported file pages straight to their Debrid Hub server. |
| `storage` | permissions | Stores user-configured Debrid Hub server profiles (endpoint URL and optional API secret), notification preferences, local client UUID/label, and notified job IDs strictly on the local device. |
| `notifications` | permissions | Displays desktop alerts when a download is queued, fails to queue, or completes extraction on the user's server (can be toggled off in Settings). |
| `alarms` | permissions | Schedules lightweight periodic background status checks to update the active job count badge on the toolbar icon and fire completion notifications when the popup is closed. |
| `activeTab` | permissions | Reads the active tab's URL only when the user opens the popup so Debrid Hub can highlight a one-click download banner if the current page is a supported file hoster URL. |
| `<all_urls>` | host_permissions | Debrid Hub is a self-hosted tool where users run their own backend on arbitrary LAN IPs (e.g., `192.168.x.x`), Tailscale MagicDNS/IPs, or custom reverse-proxy domains; broad host permission is required so the browser extension can connect to whichever endpoint the user configures. (Firefox uses runtime optional host permission prompts instead where applicable.) |
| `<all_urls>` (content script) | content_scripts | Detects and intercepts Click'n'Load (`127.0.0.1:9666` / `localhost:9666`) form submissions and links on arbitrary user-visited download pages when the user clicks them, forwarding decrypted links to the extension instead of opening a dead local port. It does not scrape, log, or transmit general page content. |

## Privacy & Data Use

### Data Collection

**Does the extension collect user data?** Yes — strictly local or sent only to the user's own self-hosted server (Authentication information, Website content)

| Data Type | Collected? | Transmitted Off-Device? | Purpose | Shared with Third Parties? |
|-----------|-----------|------------------------|---------|---------------------------|
| Personally identifiable info | No | No | — | No |
| Health info | No | No | — | No |
| Financial info | No | No | — | No |
| Authentication info | Yes (optional local `X-API-Key`) | Sent only to the user's self-hosted server URL | Optional auth with user's server | No |
| Personal communications | No | No | — | No |
| Location | No | No | — | No |
| Web history | No | No | — | No |
| User activity | No | No | — | No |
| Website content | Yes (user-selected links / Click'n'Load payloads only) | Sent only to the user's self-hosted server URL | Queue requested downloads | No |

### Data Use Certification
- [x] Data is NOT sold to third parties
- [x] Data is NOT used for purposes unrelated to the extension's core functionality
- [x] Data is NOT used for creditworthiness or lending purposes

## Privacy Policy

**Privacy Policy URL** [REQUIRED]
https://progiwell.com/privacy/#debrid-hub

## Distribution

- **Visibility:** Public
- **Regions:** All regions
- **DSA Status:** Non-Trader (100% free GPL-3.0 open-source utility; passive optional donation link only)

## Developer Info

- **Publisher Name:** Progiwell
- **Contact Email:** `support@progiwell.com`
- **Support URL:** `https://github.com/progiwell/debrid-hub/issues`
- **Homepage URL:** `https://progiwell.com/tools/`

## Version History

| Version | Date | Changes | Status |
|---------|------|---------|--------|
| 0.2.0 | 2026-12-04 | Initial Chrome Web Store & Firefox Add-ons submission package with 16/48/128 icons, promo tile, and screenshots | Published |
| 0.3.0 | 2026-12-15 | Added AllDebrid, TorBox, Debrid-Link, and Premiumize support, live cloud-caching progress, version-mismatch notices, and updated plain-English store listing | Draft (CWS) / Live (AMO) |

## Review Notes

### Known Issues / Limitations
- Requires a self-hosted Debrid Hub server container (`ghcr.io/progiwell/debrid-hub`); screenshots and `README.md` provide setup steps, and the Settings tab shows clear connection status feedback if no endpoint is configured yet.
- For reviewers testing the UI: the popup works standalone for configuring profiles and exploring tabs without a server; queuing live downloads requires pointing to a running `debrid-hub` Docker container.

### Rejection History
None.
