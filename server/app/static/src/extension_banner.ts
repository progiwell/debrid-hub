/** Browser-aware, dismissible extension install & version-mismatch banner. */

import {
  CHROME_WEB_STORE_URL,
  FIREFOX_ADDONS_URL,
  buildVersionMismatchNotice,
} from "../../../../extension/src/version_compat";

export { CHROME_WEB_STORE_URL, FIREFOX_ADDONS_URL };
export const DISMISS_STORAGE_KEY = "debrid_hub_ext_banner_dismissed";

export interface ExtensionStoreTarget {
  browser: "firefox" | "chromium";
  url: string;
  cta: string;
  message: string;
}

/** Return the matching desktop browser extension store target, or null on mobile / Safari. */
export function detectExtensionStoreTarget(userAgent: string): ExtensionStoreTarget | null {
  if (!userAgent || /Android|iPhone|iPad|iPod|Mobile|Tablet/i.test(userAgent)) {
    return null;
  }
  if (/Firefox\//i.test(userAgent) && !/Seamonkey\//i.test(userAgent)) {
    return {
      browser: "firefox",
      url: FIREFOX_ADDONS_URL,
      cta: "Install for Firefox",
      message: "Send magnets, torrents & hoster links in 1 click with the Debrid Hub Firefox extension.",
    };
  }
  if (/Edg\//i.test(userAgent)) {
    return {
      browser: "chromium",
      url: CHROME_WEB_STORE_URL,
      cta: "Install Extension",
      message: "Send magnets, torrents & hoster links in 1 click — works in Edge via the Chrome Web Store.",
    };
  }
  if (/(OPR|Opera)\//i.test(userAgent)) {
    return {
      browser: "chromium",
      url: CHROME_WEB_STORE_URL,
      cta: "Install Extension",
      message: "Send magnets, torrents & hoster links in 1 click — works in Opera via the Chrome Web Store.",
    };
  }
  if (/(Chrome|Chromium|Vivaldi)\//i.test(userAgent)) {
    return {
      browser: "chromium",
      url: CHROME_WEB_STORE_URL,
      cta: "Install for Chrome",
      message: "Send magnets, torrents & hoster links in 1 click with the Debrid Hub Chrome extension.",
    };
  }
  return null;
}

function isStandaloneMode(): boolean {
  const nav = window.navigator as (Navigator & { standalone?: boolean }) | undefined;
  const standaloneMedia =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(display-mode: standalone)").matches;
  return standaloneMedia || nav?.standalone === true;
}

function readDismissedState(storageKey: string): boolean {
  try {
    return window.localStorage.getItem(storageKey) === "1";
  } catch {
    return false;
  }
}

function persistDismissedState(storageKey: string): void {
  try {
    window.localStorage.setItem(storageKey, "1");
  } catch {
    // Ignore storage quota or private browsing errors
  }
}

/** Initialize the dismissible extension install & version-mismatch banner. */
export function setupExtensionBanner(delayMs = 400): void {
  const banner = document.getElementById("ext-install-banner");
  const textEl = document.getElementById("ext-install-text");
  const linkEl = document.getElementById("ext-install-link") as HTMLAnchorElement | null;
  const dismissBtn = document.getElementById("btn-dismiss-ext-banner");
  if (!banner || !textEl || !linkEl || !dismissBtn) return;

  const ua = window.navigator?.userAgent || "";
  const target = detectExtensionStoreTarget(ua);
  const serverVersion = banner.dataset.serverVersion || "";
  const browser: "firefox" | "chromium" =
    target?.browser === "firefox" || /Firefox\//i.test(ua) ? "firefox" : "chromium";

  let dismissed = false;
  let activeDismissKey = DISMISS_STORAGE_KEY;
  const getDetectedVersion = (): string => document.documentElement?.dataset?.debridHubExtension || "";
  const hideBanner = (): void => {
    banner.classList.add("hidden");
  };

  const showMismatchIfNeeded = (extVersion: string): boolean => {
    const notice = buildVersionMismatchNotice(extVersion, serverVersion, browser);
    if (!notice || readDismissedState(notice.dismissKey)) {
      hideBanner();
      return false;
    }
    activeDismissKey = notice.dismissKey;
    textEl.textContent = notice.message;
    linkEl.href = notice.url;
    linkEl.textContent = notice.cta;
    banner.classList.remove("hidden");
    return true;
  };

  dismissBtn.addEventListener("click", () => {
    dismissed = true;
    persistDismissedState(activeDismissKey);
    hideBanner();
  });

  const initialExtVersion = getDetectedVersion();
  if (initialExtVersion) {
    showMismatchIfNeeded(initialExtVersion);
    return;
  }

  if (typeof document.addEventListener === "function") {
    document.addEventListener(
      "debrid-hub-extension-ready",
      (evt) => {
        const detailVersion = (evt as CustomEvent<{ version?: string }>).detail?.version || getDetectedVersion();
        showMismatchIfNeeded(detailVersion);
      },
      { once: true }
    );
  }

  if (isStandaloneMode() || readDismissedState(DISMISS_STORAGE_KEY) || !target) return;

  textEl.textContent = target.message;
  linkEl.href = target.url;
  linkEl.textContent = target.cta;

  window.setTimeout(() => {
    if (!dismissed && !getDetectedVersion()) {
      banner.classList.remove("hidden");
    }
  }, delayMs);
}
