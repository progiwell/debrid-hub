import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const EXTENSION_DIR = path.join(REPO_ROOT, "extension");
const HARNESS_PATH = path.join(__dirname, "e2e_harness.py");

function resolveHarnessArgs() {
  const argv = process.argv.slice(2);
  const dockerIdx = argv.indexOf("--docker-image");
  if (dockerIdx !== -1 && argv[dockerIdx + 1]) {
    return ["--docker-image", argv[dockerIdx + 1]];
  }
  if (argv.includes("--local")) return ["--local"];
  if (process.env.DEBRID_HUB_TEST_IMAGE) {
    return ["--docker-image", process.env.DEBRID_HUB_TEST_IMAGE];
  }
  return ["--local"];
}

async function stopHarness(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  await new Promise((resolve) => {
    const forceTimer = setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null) {
        child.kill("SIGKILL");
      }
      resolve();
    }, 5000);
    child.once("exit", () => {
      clearTimeout(forceTimer);
      resolve();
    });
    child.kill("SIGTERM");
  });
}

async function startHarness(modeArgs, authToken) {
  const pythonBin = process.env.PYTHON_BIN || "python3";
  const child = spawn(pythonBin, [HARNESS_PATH, ...modeArgs], {
    cwd: REPO_ROOT,
    env: { ...process.env, E2E_AUTH_TOKEN: authToken },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderr = "";
  child.stderr.on("data", (chunk) => {
    stderr += chunk.toString();
  });

  try {
    const cfg = await new Promise((resolve, reject) => {
      const rl = readline.createInterface({ input: child.stdout });
      const timer = setTimeout(() => {
        rl.close();
        reject(new Error(`Harness timed out starting.\n${stderr}`));
      }, 30000);
      rl.once("line", (line) => {
        clearTimeout(timer);
        rl.close();
        try {
          resolve(JSON.parse(line));
        } catch (err) {
          reject(new Error(`Invalid harness JSON (${err.message}): ${line}\n${stderr}`));
        }
      });
      child.once("exit", (code) => {
        clearTimeout(timer);
        rl.close();
        reject(new Error(`Harness exited prematurely (${code}).\n${stderr}`));
      });
    });
    return { child, cfg, getStderr: () => stderr };
  } catch (err) {
    await stopHarness(child);
    throw err;
  }
}

async function waitForCounterAtLeast(page, selector, minCount) {
  await page.waitForFunction(
    ([sel, min]) => {
      const el = document.querySelector(sel);
      return el && Number.parseInt(el.textContent || "0", 10) >= min;
    },
    [selector, minCount],
    { timeout: 25000 }
  );
}

async function main() {
  const modeArgs = resolveHarnessArgs();
  const authToken = crypto.randomUUID();
  let userDataDir = null;
  let harness = null;
  let getStderr = () => "";
  let context = null;

  try {
    userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "debrid-chrome-e2e-"));
    const started = await startHarness(modeArgs, authToken);
    harness = started.child;
    const { cfg } = started;
    getStderr = started.getStderr;

    context = await chromium.launchPersistentContext(userDataDir, {
      channel: "chromium",
      headless: true,
      args: [
        `--disable-extensions-except=${EXTENSION_DIR}`,
        `--load-extension=${EXTENSION_DIR}`,
        "--no-sandbox",
      ],
    });

    let [sw] = context.serviceWorkers();
    if (!sw) {
      sw = await context.waitForEvent("serviceworker", { timeout: 15000 });
    }
    const extensionId = new URL(sw.url()).host;
    assert.ok(extensionId, "Extension service worker ID should be resolved");

    const popupPage = await context.newPage();
    const pageErrors = [];
    popupPage.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Popup render check
    await popupPage.goto(`chrome-extension://${extensionId}/popup.html`, { waitUntil: "load" });
    for (const tabSel of ["#tabJobsBtn", "#tabAddBtn", "#tabSettingsBtn"]) {
      const locator = popupPage.locator(tabSel);
      await locator.waitFor({ state: "visible", timeout: 10000 });
      const box = await locator.boundingBox();
      assert.ok(box && box.width > 0 && box.height > 0, `${tabSel} must render with layout box`);
    }

    // 2. Settings Save + Test Connection
    await popupPage.locator("#tabSettingsBtn").click();
    const editBtn = popupPage.locator("#editServerBtn");
    if (await editBtn.isVisible()) {
      await editBtn.click();
    }
    await popupPage.locator("#serverEndpoint").fill(cfg.hub_url);
    await popupPage.locator("#apiKey").fill(authToken);
    await popupPage.locator("#saveBtn").click();

    await popupPage.waitForFunction(
      () => {
        const status = document.querySelector("#statusBox")?.textContent || "";
        const badge = document.querySelector("#endpointStatus")?.textContent || "";
        return status.includes("Settings saved") && badge.includes("Online");
      },
      null,
      { timeout: 15000 }
    );

    await popupPage.locator("#testBtn").click();
    await popupPage.waitForFunction(
      () => (document.querySelector("#statusBox")?.textContent || "").includes("Online — Daemon v"),
      null,
      { timeout: 15000 }
    );

    // 3. Add tab (Magnet .zip + multi-part .rar when available) + live SSE completion
    const hasRar = Boolean(cfg.rar_magnet_uri);
    const magnetPayload = hasRar ? `${cfg.magnet_uri}\n${cfg.rar_magnet_uri}` : cfg.magnet_uri;
    const expectedAfterMagnets = hasRar ? 2 : 1;
    const expectedAfterTorrent = expectedAfterMagnets + 1;

    await popupPage.locator("#tabAddBtn").click();
    await popupPage.locator("#pasteUrls").fill(magnetPayload);
    await popupPage.locator("#submitUrlsBtn").click();
    await popupPage.locator("#jobsPane.active").waitFor({ state: "visible", timeout: 10000 });
    await waitForCounterAtLeast(popupPage, "#countCompleted", expectedAfterMagnets);
    assert.equal(await popupPage.locator("#queueList .empty-queue").count(), 0);

    // 4. Add tab (.torrent upload) + live SSE completion
    await popupPage.locator("#tabAddBtn").click();
    await popupPage.setInputFiles("#torrentFileInput", cfg.torrent_path);
    await popupPage.waitForFunction(
      () => (document.querySelector("#statusBox")?.textContent || "").includes("Successfully queued"),
      null,
      { timeout: 15000 }
    );
    await popupPage.locator("#jobsPane.active").waitFor({ state: "visible", timeout: 10000 });
    await waitForCounterAtLeast(popupPage, "#countCompleted", expectedAfterTorrent);

    // 5. All 3 Click'n'Load triggers
    const cnlPage = await context.newPage();
    cnlPage.on("pageerror", (err) => pageErrors.push(err.message));
    await cnlPage.goto(cfg.cnl_url, { waitUntil: "load" });

    for (const triggerSel of ["#cnl-v2-submit", "#cnl-plain-submit", "#cnl-flashgot-text"]) {
      await cnlPage.evaluate(() => document.getElementById("debrid-hub-toast")?.remove());
      await cnlPage.locator(triggerSel).click();
      await cnlPage.waitForFunction(
        () => (document.getElementById("debrid-hub-toast")?.textContent || "").includes("Successfully queued"),
        null,
        { timeout: 15000 }
      );
    }

    const statusResp = await fetch(`${cfg.hub_url}/api/status`, {
      headers: { "X-API-Key": authToken },
    });
    assert.equal(statusResp.status, 200);
    const jobs = await statusResp.json();
    const cnlUrls = new Set(jobs.filter((j) => j.source === "click_n_load").map((j) => j.source_url));
    for (const expectedUrl of [cfg.cnl_v2_url, cfg.cnl_plain_url, cfg.cnl_flashgot_url]) {
      assert.ok(cnlUrls.has(expectedUrl), `Missing click_n_load job for ${expectedUrl}`);
    }
    const allExtracted = new Set(jobs.flatMap((j) => j.extracted_files || []));
    if (modeArgs[0] === "--docker-image") {
      assert.ok(allExtracted.has("hello_zip.txt"), "Expected extracted hello_zip.txt from .zip payload");
    }
    if (hasRar) {
      assert.ok(allExtracted.has("hello_rar.txt"), "Expected extracted hello_rar.txt from multi-part .rar payload");
    }

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    console.log("✅ Chromium Playwright Extension E2E passed (popup, settings, magnet/RAR SSE, .torrent upload, 3x CNL).");
  } catch (err) {
    console.error(`❌ Chromium E2E failed: ${err.stack || err}\nHarness stderr:\n${getStderr()}`);
    process.exitCode = 1;
  } finally {
    if (context) await context.close().catch(() => {});
    await stopHarness(harness);
    if (userDataDir) fs.rmSync(userDataDir, { recursive: true, force: true });
  }
}

await main();
