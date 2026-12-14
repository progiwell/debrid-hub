const assert = require("assert");
const path = require("path");
const esbuild = require("esbuild");

const REPO_ROOT = path.resolve(__dirname, "..", "..");
const BANNER_TS = path.join(REPO_ROOT, "server", "app", "static", "src", "extension_banner.ts");

const built = esbuild.buildSync({
  entryPoints: [BANNER_TS],
  bundle: true,
  write: false,
  format: "cjs",
  platform: "node",
});

const moduleObj = { exports: {} };
const fn = new Function("exports", "module", built.outputFiles[0].text);
fn(moduleObj.exports, moduleObj);

const {
  CHROME_WEB_STORE_URL,
  FIREFOX_ADDONS_URL,
  detectExtensionStoreTarget,
} = moduleObj.exports;

console.log("Running extension_banner tests...");

// Chrome desktop
{
  const target = detectExtensionStoreTarget(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
  );
  assert.strictEqual(target.browser, "chromium");
  assert.strictEqual(target.url, CHROME_WEB_STORE_URL);
  assert.strictEqual(target.cta, "Install for Chrome");
}

// Edge desktop
{
  const target = detectExtensionStoreTarget(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
  );
  assert.strictEqual(target.browser, "chromium");
  assert.strictEqual(target.url, CHROME_WEB_STORE_URL);
  assert.ok(target.message.includes("Edge"));
}

// Opera desktop
{
  const target = detectExtensionStoreTarget(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36 OPR/114.0.0.0"
  );
  assert.strictEqual(target.browser, "chromium");
  assert.strictEqual(target.url, CHROME_WEB_STORE_URL);
  assert.ok(target.message.includes("Opera"));
}

// Firefox desktop
{
  const target = detectExtensionStoreTarget(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0"
  );
  assert.strictEqual(target.browser, "firefox");
  assert.strictEqual(target.url, FIREFOX_ADDONS_URL);
  assert.strictEqual(target.cta, "Install for Firefox");
}

// Safari desktop & mobile browsers should return null
for (const ua of [
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1",
  "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36",
  "",
]) {
  assert.strictEqual(detectExtensionStoreTarget(ua), null, `Expected null for UA: ${ua}`);
}

// Shared version_compat checks
const compatBuilt = esbuild.buildSync({
  entryPoints: [path.join(REPO_ROOT, "extension", "src", "version_compat.ts")],
  bundle: true,
  write: false,
  format: "cjs",
  platform: "node",
});
const compatMod = { exports: {} };
new Function("exports", "module", compatBuilt.outputFiles[0].text)(compatMod.exports, compatMod);
const {
  DOCKER_HUB_URL,
  parseMajorMinor,
  compareMajorMinor,
  mismatchDismissKey,
  buildVersionMismatchNotice,
} = compatMod.exports;

assert.deepStrictEqual(parseMajorMinor("0.2.0"), [0, 2]);
assert.deepStrictEqual(parseMajorMinor("v0.3.1-beta"), [0, 3]);
assert.strictEqual(parseMajorMinor("installed"), null);
assert.strictEqual(parseMajorMinor(""), null);

assert.strictEqual(compareMajorMinor("0.2.0", "0.2.5"), "match");
assert.strictEqual(compareMajorMinor("0.2.0", "0.3.0"), "extension_older");
assert.strictEqual(compareMajorMinor("0.3.1", "0.2.9"), "server_older");
assert.strictEqual(compareMajorMinor("installed", "0.3.0"), null);

assert.strictEqual(buildVersionMismatchNotice("0.2.0", "0.2.4", "chromium"), null);
const olderExtFirefox = buildVersionMismatchNotice("0.2.0", "0.3.0", "firefox");
assert.strictEqual(olderExtFirefox.direction, "extension_older");
assert.strictEqual(olderExtFirefox.url, FIREFOX_ADDONS_URL);
assert.strictEqual(olderExtFirefox.cta, "Update for Firefox");
assert.strictEqual(olderExtFirefox.dismissKey, mismatchDismissKey("0.2.0", "0.3.0"));

const olderSrv = buildVersionMismatchNotice("0.3.0", "0.2.0", "chromium");
assert.strictEqual(olderSrv.direction, "server_older");
assert.strictEqual(olderSrv.url, DOCKER_HUB_URL);
assert.strictEqual(olderSrv.cta, "Docker Hub");
assert.strictEqual(olderSrv.dismissKey, mismatchDismissKey("0.3.0", "0.2.0"));

console.log("✅ All extension_banner tests passed!");
