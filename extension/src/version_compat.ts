/** Shared major/minor version comparison and non-blocking mismatch notice helpers. */

export const CHROME_WEB_STORE_URL =
  "https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb";
export const FIREFOX_ADDONS_URL = "https://addons.mozilla.org/en-US/firefox/addon/debrid-hub/";
export const DOCKER_HUB_URL = "https://hub.docker.com/r/progiwell/debrid-hub";

export type VersionComparison = "match" | "extension_older" | "server_older";

export interface VersionMismatchNotice {
  direction: Exclude<VersionComparison, "match">;
  dismissKey: string;
  url: string;
  cta: string;
  message: string;
}

/** Parse major and minor integers from a semver-like string (ignoring patch/prerelease). */
export function parseMajorMinor(version: string | undefined | null): [number, number] | null {
  if (!version || typeof version !== "string") return null;
  const cleaned = version.trim().replace(/^v/i, "");
  const match = cleaned.match(/^(\d+)\.(\d+)(?:\.\d+)?(?:[-+].*)?$/);
  if (!match) return null;
  return [Number.parseInt(match[1], 10), Number.parseInt(match[2], 10)];
}

/** Compare extension and server feature versions (major.minor only; patch differences match). */
export function compareMajorMinor(
  extVersion: string | undefined | null,
  serverVersion: string | undefined | null
): VersionComparison | null {
  const ext = parseMajorMinor(extVersion);
  const srv = parseMajorMinor(serverVersion);
  if (!ext || !srv) return null;

  if (ext[0] !== srv[0]) {
    return ext[0] < srv[0] ? "extension_older" : "server_older";
  }
  if (ext[1] !== srv[1]) {
    return ext[1] < srv[1] ? "extension_older" : "server_older";
  }
  return "match";
}

/** Build a per-version-pair storage key so dismissals do not carry across new releases. */
export function mismatchDismissKey(extVersion: string, serverVersion: string): string {
  return `debrid_hub_version_mismatch_dismissed:${extVersion.trim()}:${serverVersion.trim()}`;
}

/** Build a non-blocking update notice when extension and server major.minor versions differ. */
export function buildVersionMismatchNotice(
  extVersion: string | undefined | null,
  serverVersion: string | undefined | null,
  browser: "firefox" | "chromium" = "chromium"
): VersionMismatchNotice | null {
  const comparison = compareMajorMinor(extVersion, serverVersion);
  if (!comparison || comparison === "match") return null;

  const extClean = (extVersion || "").trim().replace(/^v/i, "");
  const srvClean = (serverVersion || "").trim().replace(/^v/i, "");
  const dismissKey = mismatchDismissKey(extClean, srvClean);

  if (comparison === "extension_older") {
    return {
      direction: "extension_older",
      dismissKey,
      url: browser === "firefox" ? FIREFOX_ADDONS_URL : CHROME_WEB_STORE_URL,
      cta: browser === "firefox" ? "Update for Firefox" : "Update Extension",
      message: `Extension v${extClean} is behind server v${srvClean}. Core downloads still work — update when ready.`,
    };
  }

  return {
    direction: "server_older",
    dismissKey,
    url: DOCKER_HUB_URL,
    cta: "Docker Hub",
    message: `Server v${srvClean} is behind extension v${extClean}. Core downloads still work — update your server when ready.`,
  };
}
