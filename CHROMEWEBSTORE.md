# Chrome Web Store Listing — Debrid Hub

> Last Updated: 2026-12-04

## Store Listing

**Extension Name** [REQUIRED]
<!-- Must match manifest.json "name". Max 75 characters. -->
Debrid Hub

**Short Description** [REQUIRED]
<!-- Max 132 characters. Shown in search results and tiles. Be specific about function. -->
Send magnet links, .torrent files, info-hashes, and file hoster URLs straight to your self-hosted Debrid Hub server.

**Detailed Description** [REQUIRED]
<!-- Plain text with line breaks for copy-paste directly into Chrome Web Store & Firefox Add-ons. -->
```text
Send magnet links, .torrent files, info-hashes, and supported file hoster URLs directly to your self-hosted Debrid Hub server from your browser.

Note: Requires a running self-hosted Debrid Hub server (free, open-source Docker container available at https://github.com/progiwell/debrid-hub).

FEATURES
• Right-Click Capture — Send magnet links, info-hashes, selected text, or hoster links to your server from any page's context menu.
• One-Click Page Detection — Automatically recognizes supported file hoster pages you open and displays a quick-send button in the popup.
• Click'n'Load Support — Intercepts Click'n'Load submissions so container links flow straight into your server queue instead of failing on dead local ports.
• Multi-Link & Torrent Upload — Paste multiple links at once, specify an optional download subfolder, or drag and drop local .torrent files.
• Live Queue & Completion Alerts — Monitor active resolving, downloading, and extraction progress in real time, retry failed jobs, and receive desktop notifications when files finish saving.
• Multi-Server Profiles — Save and switch between multiple self-hosted endpoints (local LAN, Tailscale, or reverse proxy) with optional API key authentication.

HOW TO USE
1. Deploy the free self-hosted Debrid Hub container on your NAS, home server, or VPS.
2. Click the Debrid Hub toolbar icon and open the Settings tab to enter your server URL (and optional API auth secret).
3. Right-click any supported link or open the Add tab to paste URLs or drop a .torrent file.

PRIVACY
Debrid Hub never collects personal data, browsing history, or usage analytics. Your server address, optional API key, browser label, and notification preferences stay stored locally in your browser and are sent only to the Debrid Hub server you configure.

PERMISSIONS
• Access data on websites you visit — Needed only to capture Click'n'Load form submissions on download pages you interact with and to send requests to the self-hosted server URL you configure.
• Context menus — Adds the "Download with Debrid Hub" option when you right-click links, selections, or supported file pages.
• Notifications — Displays optional desktop alerts when downloads queue or complete.
• Storage — Saves your server profiles, browser identifier, and notification preferences locally in your browser.
• Alarms — Periodically refreshes the toolbar badge count and checks for newly completed downloads.

SUPPORT
Found a bug or need setup help? Visit https://github.com/progiwell/debrid-hub/issues or email support@progiwell.com.

Version 0.2.0 — Initial public release with multi-server profiles, Click'n'Load capture, .torrent upload, live queue monitoring, failed-job retry, and Firefox/Chrome support.
```

**Category** [REQUIRED]
Productivity

**Single Purpose** [REQUIRED]
Send magnet links, .torrent files, and supported file hoster URLs to your self-hosted Debrid Hub server and monitor download progress.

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
| Marquee Promo Tile | 1400×560 | ⬜ Optional | |

### Screenshot Notes
- **Screenshot 1 (`screenshot-1-jobs-1280x800.png`):** Shows the **Jobs** tab with live active resolving/downloading progress, completed downloads, and browser vs. global queue filtering.
- **Screenshot 2 (`screenshot-2-add-1280x800.png`):** Shows the **Add** tab with multi-link paste input, optional subfolder routing, and `.torrent` drag-and-drop upload.
- **Screenshot 3 (`screenshot-3-settings-1280x800.png`):** Shows the **Settings** tab with saved server profile configuration, connection health check, browser device label, and desktop completion notification toggle.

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

**Does the extension collect user data?** No

| Data Type | Collected? | Transmitted Off-Device? | Purpose | Shared with Third Parties? |
|-----------|-----------|------------------------|---------|---------------------------|
| Personally identifiable info | No | No | — | No |
| Health info | No | No | — | No |
| Financial info | No | No | — | No |
| Authentication info | Stored locally only (`X-API-Key` for user's own server) | Sent only to the user's self-hosted server URL | Optional auth with user's server | No |
| Personal communications | No | No | — | No |
| Location | No | No | — | No |
| Web history | No | No | — | No |
| User activity | No | No | — | No |
| Website content | User-selected links / Click'n'Load payloads only | Sent only to the user's self-hosted server URL | Queue requested downloads | No |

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
| 0.2.0 | 2026-12-04 | Initial Chrome Web Store & Firefox Add-ons submission package with 16/48/128 icons, promo tile, and screenshots | Draft |

## Review Notes

### Known Issues / Limitations
- Requires a self-hosted Debrid Hub server container (`ghcr.io/progiwell/debrid-hub`); screenshots and `README.md` provide setup steps, and the Settings tab shows clear connection status feedback if no endpoint is configured yet.
- For reviewers testing the UI: the popup works standalone for configuring profiles and exploring tabs without a server; queuing live downloads requires pointing to a running `debrid-hub` Docker container.

### Rejection History
None.
