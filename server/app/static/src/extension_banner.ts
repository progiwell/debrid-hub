/** Browser-aware, dismissible extension prompt shown when extension presence marker is absent. */

export const CHROME_WEB_STORE_URL =
  "https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb";
export const FIREFOX_ADDONS_URL = "https://addons.mozilla.org/en-US/firefox/addon/debrid-hub/";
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

function readDismissedState(): boolean {
  try {
    return window.localStorage.getItem(DISMISS_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function persistDismissedState(): void {
  try {
    window.localStorage.setItem(DISMISS_STORAGE_KEY, "1");
  } catch {
    // Ignore storage quota or private browsing errors
  }
}

/** Initialize the dismissible extension banner after allowing content script handshake to run. */
export function setupExtensionBanner(delayMs = 400): void {
  const banner = document.getElementById("ext-install-banner");
  const textEl = document.getElementById("ext-install-text");
  const linkEl = document.getElementById("ext-install-link") as HTMLAnchorElement | null;
  const dismissBtn = document.getElementById("btn-dismiss-ext-banner");
  if (!banner || !textEl || !linkEl || !dismissBtn) return;

  if (isStandaloneMode() || readDismissedState()) return;

  const target = detectExtensionStoreTarget(window.navigator?.userAgent || "");
  if (!target) return;

  textEl.textContent = target.message;
  linkEl.href = target.url;
  linkEl.textContent = target.cta;

  let dismissed = false;
  const isDetected = (): boolean => Boolean(document.documentElement?.dataset?.debridHubExtension);
  const hideBanner = (): void => {
    banner.classList.add("hidden");
  };

  dismissBtn.addEventListener("click", () => {
    dismissed = true;
    persistDismissedState();
    hideBanner();
  });

  if (isDetected()) {
    hideBanner();
    return;
  }

  document.addEventListener("debrid-hub-extension-ready", hideBanner, { once: true });
  window.setTimeout(() => {
    if (!dismissed && !isDetected()) {
      banner.classList.remove("hidden");
    }
  }, delayMs);
}
