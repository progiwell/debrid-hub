import net from "node:net";

/** Minimal dependency-free Firefox Marionette v3 TCP client (`<byteLength>:<json>`). */
export class FirefoxMarionetteClient {
  constructor(port, host = "127.0.0.1") {
    this.port = port;
    this.host = host;
    this.socket = null;
    this.buffer = Buffer.alloc(0);
    this.nextId = 1;
    this.pending = new Map();
    this.handshakeDone = false;
    this.handshakeResolver = null;
  }

  async connect(timeoutMs = 15000) {
    const deadline = Date.now() + timeoutMs;
    while (true) {
      try {
        await this._tryConnect(Math.max(1000, deadline - Date.now()));
        return this;
      } catch (err) {
        if (Date.now() >= deadline) {
          throw new Error(`Timed out connecting to Marionette on ${this.host}:${this.port}: ${err.message}`);
        }
        await new Promise((r) => setTimeout(r, 150));
      }
    }
  }

  _tryConnect(timeoutMs) {
    return new Promise((resolve, reject) => {
      const sock = net.createConnection({ host: this.host, port: this.port });
      let settled = false;
      const done = (fn, arg) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        fn(arg);
      };
      const timer = setTimeout(() => {
        sock.destroy();
        done(reject, new Error("Marionette handshake timed out"));
      }, timeoutMs);

      this.socket = sock;
      this.buffer = Buffer.alloc(0);
      this.handshakeDone = false;
      this.handshakeResolver = (greeting) => done(resolve, greeting);

      sock.on("data", (chunk) => this._onData(chunk));
      sock.on("error", (err) => (!settled ? done(reject, err) : this._rejectAll(err)));
      sock.on("close", () =>
        !settled
          ? done(reject, new Error("Marionette socket closed before handshake"))
          : this._rejectAll(new Error("Marionette connection closed")),
      );
    });
  }

  _rejectAll(err) {
    for (const { reject, timer } of this.pending.values()) {
      clearTimeout(timer);
      reject(err);
    }
    this.pending.clear();
  }

  _onData(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (true) {
      const colonIdx = this.buffer.indexOf(0x3a);
      if (colonIdx === -1) return;
      const lenStr = this.buffer.subarray(0, colonIdx).toString("ascii");
      if (!/^\d+$/.test(lenStr)) {
        throw new Error(`Invalid Marionette frame header: ${lenStr}`);
      }
      const byteLen = Number.parseInt(lenStr, 10);
      if (!Number.isFinite(byteLen) || byteLen < 0) {
        throw new Error(`Invalid Marionette frame length: ${lenStr}`);
      }
      const frameEnd = colonIdx + 1 + byteLen;
      if (this.buffer.length < frameEnd) return;
      const payload = this.buffer.subarray(colonIdx + 1, frameEnd).toString("utf8");
      this.buffer = this.buffer.subarray(frameEnd);
      this._handleMessage(JSON.parse(payload));
    }
  }

  _handleMessage(msg) {
    if (!this.handshakeDone) {
      this.handshakeDone = true;
      if (msg && msg.marionetteProtocol === 3) {
        this.handshakeResolver?.(msg);
        return;
      }
    }
    if (!Array.isArray(msg) || msg[0] !== 1) return;
    const [, msgId, error, result] = msg;
    const entry = this.pending.get(msgId);
    if (!entry) return;
    this.pending.delete(msgId);
    clearTimeout(entry.timer);
    if (error) {
      const detail = error.message || error.error || JSON.stringify(error);
      entry.reject(new Error(`Marionette ${entry.command} failed (${error.error || "error"}): ${detail}`));
    } else {
      entry.resolve(result);
    }
  }

  request(command, params = {}, timeoutMs = 30000) {
    if (!this.socket || this.socket.destroyed) {
      return Promise.reject(new Error("Marionette socket is not connected"));
    }
    const id = this.nextId++;
    const json = JSON.stringify([0, id, command, params]);
    const frame = `${Buffer.byteLength(json, "utf8")}:${json}`;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`Marionette ${command} timed out after ${timeoutMs}ms`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer, command });
      this.socket.write(frame, "utf8");
    });
  }

  async newSession(capabilities = {}) {
    return this.request("WebDriver:NewSession", { capabilities });
  }

  async setTimeouts(timeouts = { script: 30000, pageLoad: 30000 }) {
    return this.request("WebDriver:SetTimeouts", timeouts);
  }

  async installTemporaryAddon(addonPath) {
    return this.request("Addon:Install", { path: addonPath, temporary: true });
  }

  async setContext(context) {
    return this.request("Marionette:SetContext", { value: context });
  }

  async getWindowHandles() {
    return this.request("WebDriver:GetWindowHandles", {});
  }

  async switchToWindow(handle) {
    return this.request("WebDriver:SwitchToWindow", { handle });
  }

  async navigate(url) {
    return this.request("WebDriver:Navigate", { url });
  }

  async executeScript(script, args = []) {
    const res = await this.request("WebDriver:ExecuteScript", { script, args });
    return res && typeof res === "object" && "value" in res ? res.value : res;
  }

  async executeAsyncScript(script, args = []) {
    const res = await this.request("WebDriver:ExecuteAsyncScript", { script, args });
    return res && typeof res === "object" && "value" in res ? res.value : res;
  }

  async getExtensionPopupUrl(extensionId, pagePath = "popup.html") {
    await this.setContext("chrome");
    try {
      const url = await this.executeScript(
        `const [id, p] = arguments;
         const { WebExtensionPolicy } = Cu.getGlobalForObject(Services);
         const policy = WebExtensionPolicy.getByID(id);
         return policy ? policy.getURL(p) : null;`,
        [extensionId, pagePath],
      );
      if (!url) throw new Error(`Extension policy not found for ID: ${extensionId}`);
      return url;
    } finally {
      await this.setContext("content");
    }
  }

  async openTrustedTab(url) {
    const before = new Set(await this.getWindowHandles());
    await this.setContext("chrome");
    try {
      await this.executeScript(
        `const win = Services.wm.getMostRecentWindow("navigator:browser");
         const tab = win.gBrowser.addTrustedTab(arguments[0]);
         win.gBrowser.selectedTab = tab;
         return true;`,
        [url],
      );
    } finally {
      await this.setContext("content");
    }

    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      const added = (await this.getWindowHandles()).find((h) => !before.has(h));
      if (added) {
        await this.switchToWindow(added);
        return added;
      }
      await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error(`Timed out waiting for new window handle after opening ${url}`);
  }

  async getExtensionConsoleErrors() {
    await this.setContext("chrome");
    try {
      return (await this.executeScript(
        `const errors = [];
         for (const msg of Services.console.getMessageArray()) {
           if (msg instanceof Ci.nsIScriptError) {
             const flag = msg.flags || 0;
             const isWarnOrInfo = (flag & (Ci.nsIScriptError.warningFlag | Ci.nsIScriptError.infoFlag)) !== 0;
             if (!isWarnOrInfo && String(msg.sourceName || "").startsWith("moz-extension://")) {
               errors.push(msg.errorMessage || msg.message || String(msg));
             }
           }
         }
         return errors;`,
      )) || [];
    } finally {
      await this.setContext("content");
    }
  }

  close() {
    if (this.socket && !this.socket.destroyed) {
      this.socket.end();
      this.socket.destroy();
    }
    this.socket = null;
  }
}
