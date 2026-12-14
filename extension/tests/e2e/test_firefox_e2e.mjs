import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import { FirefoxMarionetteClient } from "./firefox_marionette.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const FIREFOX_EXT_DIR = path.join(REPO_ROOT, "extension/firefox");
const HARNESS_PATH = path.join(__dirname, "e2e_harness.py");
const GECKO_ADDON_ID = "debrid-hub@progiwell.com";

function resolveHarnessArgs() {
  const argv = process.argv.slice(2);
  const idx = argv.indexOf("--docker-image");
  if (idx !== -1 && argv[idx + 1]) return ["--docker-image", argv[idx + 1]];
  if (argv.includes("--local")) return ["--local"];
  if (process.env.DEBRID_HUB_TEST_IMAGE) return ["--docker-image", process.env.DEBRID_HUB_TEST_IMAGE];
  return ["--local"];
}

function resolveFirefoxBin() {
  if (process.env.FIREFOX_BIN) return process.env.FIREFOX_BIN;
  const macApp = "/Applications/Firefox.app/Contents/MacOS/firefox";
  if (process.platform === "darwin" && fs.existsSync(macApp)) return macApp;
  const which = spawnSync("which", ["firefox"], { encoding: "utf8" });
  if (which.status === 0 && which.stdout.trim()) return which.stdout.trim();
  throw new Error("Firefox binary not found. Set FIREFOX_BIN or install firefox.");
}

async function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function stopChild(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  await new Promise((resolve) => {
    const t = setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null) child.kill("SIGKILL");
      resolve();
    }, 5000);
    child.once("exit", () => { clearTimeout(t); resolve(); });
    child.kill("SIGTERM");
  });
}

async function startHarness(modeArgs, authToken) {
  const child = spawn(process.env.PYTHON_BIN || "python3", [HARNESS_PATH, ...modeArgs], {
    cwd: REPO_ROOT,
    env: { ...process.env, E2E_AUTH_TOKEN: authToken },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderr = "";
  child.stderr.on("data", (c) => { stderr += c.toString(); });
  try {
    const cfg = await new Promise((resolve, reject) => {
      const rl = readline.createInterface({ input: child.stdout });
      const t = setTimeout(() => { rl.close(); reject(new Error(`Harness timeout\n${stderr}`)); }, 30000);
      rl.once("line", (line) => {
        clearTimeout(t); rl.close();
        try { resolve(JSON.parse(line)); } catch (e) { reject(new Error(`${e.message}: ${line}\n${stderr}`)); }
      });
      child.once("exit", (code) => { clearTimeout(t); rl.close(); reject(new Error(`Harness exited (${code})\n${stderr}`)); });
    });
    return { child, cfg, getStderr: () => stderr };
  } catch (err) {
    await stopChild(child);
    throw err;
  }
}

async function waitForTrue(client, script, args = [], label = "condition", timeoutMs = 25000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const val = await client.executeScript(script, args);
    if (val) return val;
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`Timed out after ${timeoutMs}ms waiting for ${label}`);
}

function launchFirefox(profileDir, port) {
  const prefs = [
    `user_pref("marionette.port", ${port});`,
    `user_pref("browser.shell.checkDefaultBrowser", false);`,
    `user_pref("browser.startup.homepage", "about:blank");`,
    `user_pref("startup.homepage_welcome_url", "about:blank");`,
    `user_pref("startup.homepage_welcome_url.additional", "");`,
    `user_pref("browser.tabs.warnOnClose", false);`,
    `user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);`,
  ].join("\n");
  fs.writeFileSync(path.join(profileDir, "user.js"), prefs, "utf8");
  const proc = spawn(resolveFirefoxBin(), ["-no-remote", "-headless", "-marionette", "-profile", profileDir], {
    env: { ...process.env, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS: "1", MOZ_HEADLESS: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let ffStderr = "";
  proc.stderr.on("data", (c) => { ffStderr += c.toString(); });
  return { proc, getFfStderr: () => ffStderr };
}

async function main() {
  const modeArgs = resolveHarnessArgs();
  const authToken = crypto.randomUUID();
  let profileDir = null, harness = null, firefoxProc = null, client = null;
  let getStderr = () => "", getFfStderr = () => "";

  try {
    profileDir = fs.mkdtempSync(path.join(os.tmpdir(), "debrid-firefox-e2e-"));
    const started = await startHarness(modeArgs, authToken);
    harness = started.child;
    const { cfg } = started;
    getStderr = started.getStderr;

    const port = await getFreePort();
    const launched = launchFirefox(profileDir, port);
    firefoxProc = launched.proc;
    getFfStderr = launched.getFfStderr;

    client = await new FirefoxMarionetteClient(port).connect(20000);
    await client.newSession({});
    await client.setTimeouts({ script: 30000, pageLoad: 30000 });
    await client.installTemporaryAddon(FIREFOX_EXT_DIR);

    // 1. Clean extension load + popup CSS/layout
    const popupUrl = await client.getExtensionPopupUrl(GECKO_ADDON_ID, "popup.html");
    const popupHandle = await client.openTrustedTab(popupUrl);
    await waitForTrue(
      client,
      `return Boolean(document.styleSheets?.length) && ["#tabJobsBtn","#tabAddBtn","#tabSettingsBtn"].every((s) => {
         const r = document.querySelector(s)?.getBoundingClientRect();
         return r && r.width > 0 && r.height > 0;
       });`,
      [],
      "popup CSS and tab layout",
    );
    assert.deepEqual(await client.getExtensionConsoleErrors(), [], "Unexpected moz-extension:// console errors on load");

    // 2. Non-loopback plain-HTTP fetch() Settings Save + Test Connection
    await client.executeScript(
      `document.querySelector("#tabSettingsBtn").click();
       const editBtn = document.querySelector("#editServerBtn");
       if (editBtn && editBtn.offsetParent !== null) editBtn.click();
       for (const [sel, val] of [["#serverEndpoint", arguments[0]], ["#apiKey", arguments[1]]]) {
         const el = document.querySelector(sel);
         el.value = val;
         el.dispatchEvent(new Event("input", { bubbles: true }));
       }
       document.querySelector("#saveBtn").click();`,
      [cfg.hub_lan_url, authToken],
    );
    await waitForTrue(
      client,
      `return (document.querySelector("#statusBox")?.textContent || "").includes("Settings saved") &&
              (document.querySelector("#endpointStatus")?.textContent || "").includes("Online");`,
      [],
      "settings save & online badge over LAN HTTP",
    );
    await client.executeScript(`document.querySelector("#testBtn").click();`);
    await waitForTrue(
      client,
      `return (document.querySelector("#statusBox")?.textContent || "").includes("Online — Daemon v");`,
      [],
      "test connection banner",
    );

    // 3. Magnet (.zip + multi-part .rar when Docker) + live EventSource SSE completion
    const hasRar = Boolean(cfg.rar_magnet_uri);
    const magnetPayload = hasRar ? `${cfg.magnet_uri}\n${cfg.rar_magnet_uri}` : cfg.magnet_uri;
    const expectedAfterMagnets = hasRar ? 2 : 1;
    await client.executeScript(
      `document.querySelector("#tabAddBtn").click();
       const ta = document.querySelector("#pasteUrls");
       ta.value = arguments[0];
       ta.dispatchEvent(new Event("input", { bubbles: true }));
       document.querySelector("#submitUrlsBtn").click();`,
      [magnetPayload],
    );
    await waitForTrue(
      client,
      `return Boolean(document.querySelector("#jobsPane")?.classList.contains("active")) &&
              Number.parseInt(document.querySelector("#countCompleted")?.textContent || "0", 10) >= arguments[0];`,
      [expectedAfterMagnets],
      "magnet SSE completion",
    );

    // 4. .torrent upload via DataTransfer + live SSE completion
    const torrentB64 = fs.readFileSync(cfg.torrent_path).toString("base64");
    await client.executeScript(
      `document.querySelector("#tabAddBtn").click();
       const bytes = Uint8Array.from(atob(arguments[0]), (c) => c.charCodeAt(0));
       const dt = new DataTransfer();
       dt.items.add(new File([bytes], "e2e_test.torrent", { type: "application/x-bittorrent" }));
       const input = document.querySelector("#torrentFileInput");
       input.files = dt.files;
       input.dispatchEvent(new Event("change", { bubbles: true }));`,
      [torrentB64],
    );
    await waitForTrue(
      client,
      `return Boolean(document.querySelector("#jobsPane")?.classList.contains("active")) &&
              Number.parseInt(document.querySelector("#countCompleted")?.textContent || "0", 10) >= arguments[0];`,
      [expectedAfterMagnets + 1],
      "torrent upload SSE completion",
    );

    // 5. All 3 Click'n'Load triggers on cfg.cnl_url (secure loopback context), including Text-node click
    await client.openTrustedTab(cfg.cnl_url);
    await waitForTrue(client, `return document.readyState === "complete" && Boolean(document.querySelector("#cnl-v2-submit"));`, [], "CNL DOM ready");
    await new Promise((r) => setTimeout(r, 400));

    for (const [selector, useTextNode] of [["#cnl-v2-submit", false], ["#cnl-plain-submit", false], ["#cnl-flashgot-text", true]]) {
      await client.executeScript(
        `document.getElementById("debrid-hub-toast")?.remove();
         const el = document.querySelector(arguments[0]);
         if (arguments[1] && el.firstChild) {
           el.firstChild.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
         } else {
           el.click();
         }`,
        [selector, useTextNode],
      );
      await waitForTrue(client, `return (document.getElementById("debrid-hub-toast")?.textContent || "").includes("Successfully queued");`, [], `CNL toast for ${selector}`);
    }

    const statusResp = await fetch(`${cfg.hub_url}/api/status`, { headers: { "X-API-Key": authToken } });
    assert.equal(statusResp.status, 200);
    const jobs = await statusResp.json();
    const cnlUrls = new Set(jobs.filter((j) => j.source === "click_n_load").map((j) => j.source_url));
    for (const u of [cfg.cnl_v2_url, cfg.cnl_plain_url, cfg.cnl_flashgot_url]) {
      assert.ok(cnlUrls.has(u), `Missing click_n_load job for ${u}`);
    }
    const allExtracted = new Set(jobs.flatMap((j) => j.extracted_files || []));
    if (modeArgs[0] === "--docker-image") assert.ok(allExtracted.has("hello_zip.txt"), "Expected extracted hello_zip.txt");
    if (hasRar) assert.ok(allExtracted.has("hello_rar.txt"), "Expected extracted hello_rar.txt");
    assert.deepEqual(await client.getExtensionConsoleErrors(), [], "Unexpected moz-extension:// console errors after E2E flow");

    // 6. Revoked host permission UI prompt check in Firefox popup
    await client.switchToWindow(popupHandle);
    const permRes = await client.executeAsyncScript(
      `const done = arguments[arguments.length - 1];
       (async () => {
         const removed = await browser.permissions.remove({ origins: ["<all_urls>"] });
         document.querySelector("#tabSettingsBtn").click();
         const editBtn = document.querySelector("#editServerBtn");
         if (editBtn && editBtn.offsetParent !== null) editBtn.click();
         document.querySelector("#saveBtn").click();
         done(removed);
       })().catch((e) => done({ error: e.message }));`,
      [],
    );
    assert.equal(permRes, true, `Expected browser.permissions.remove to return true, got: ${JSON.stringify(permRes)}`);

    const permText = await waitForTrue(
      client,
      `const t = document.querySelector("#statusBox")?.textContent || ""; return t.includes("Allow Connection to") ? t : false;`,
      [],
      "Firefox revoked-permission Allow Connection button",
    );
    assert.ok(String(permText).includes("🔑 Allow Connection to"));

    console.log("✅ Firefox Marionette Extension E2E passed (popup, LAN HTTP/SSE, magnet/RAR, .torrent, 3x CNL, permission prompt).");
  } catch (err) {
    const domDiag = client
      ? await client.executeScript(
          `return JSON.stringify({
             url: location.href,
             toast: document.getElementById("debrid-hub-toast")?.textContent || "",
             status: document.querySelector("#statusBox")?.textContent || "",
             completed: document.querySelector("#countCompleted")?.textContent,
             failed: document.querySelector("#countFailed")?.textContent,
             queueText: document.querySelector("#queueList")?.textContent?.slice(0, 250) || "",
           });`,
        ).catch((e) => `domDiagErr: ${e.message}`)
      : "";
    console.error(`❌ Firefox E2E failed: ${err.stack || err}\nDOM: ${domDiag}\nHarness stderr:\n${getStderr()}\nFirefox stderr:\n${getFfStderr()}`);
    process.exitCode = 1;
  } finally {
    client?.close();
    await stopChild(firefoxProc);
    await stopChild(harness);
    if (profileDir) fs.rmSync(profileDir, { recursive: true, force: true });
  }
}

await main();
