/** Home Screen / PWA install trigger and cross-browser instruction dialog. */

interface BeforeInstallPromptEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform?: string }>;
}

function isStandaloneMode(): boolean {
  const nav = window.navigator as (Navigator & { standalone?: boolean }) | undefined;
  const standaloneMedia =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(display-mode: standalone)").matches;
  return standaloneMedia || nav?.standalone === true;
}

function setInstallTriggerVisible(visible: boolean): void {
  const btn = document.getElementById("btn-install-app");
  const sep = document.getElementById("install-app-sep");
  btn?.classList.toggle("hidden", !visible);
  sep?.classList.toggle("hidden", !visible);
}

function isPointerOutsideDialog(event: PointerEvent, dialog: HTMLDialogElement): boolean {
  const rect = dialog.getBoundingClientRect();
  return (
    event.clientX < rect.left ||
    event.clientX > rect.right ||
    event.clientY < rect.top ||
    event.clientY > rect.bottom
  );
}

function attachLightDismissFallback(dialog: HTMLDialogElement): void {
  if (typeof HTMLDialogElement === "undefined" || "closedBy" in HTMLDialogElement.prototype) return;
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = isPointerOutsideDialog(event, dialog);
  });
  dialog.addEventListener("pointerup", (event) => {
    if (pressedOutside && isPointerOutsideDialog(event, dialog)) {
      dialog.close();
    }
    pressedOutside = false;
  });
}

/** Initialize Add-to-Home-Screen footer trigger and install dialog behavior. */
export function setupHomeScreenInstall(): void {
  const installBtn = document.getElementById("btn-install-app");
  const installDialog = document.getElementById("install-help-dialog") as HTMLDialogElement | null;
  if (!installBtn) return;

  if (isStandaloneMode()) {
    setInstallTriggerVisible(false);
    return;
  }

  let deferredPrompt: BeforeInstallPromptEvent | null = null;

  if (installDialog) {
    attachLightDismissFallback(installDialog);
    installDialog.addEventListener("close", () => {
      installDialog.returnValue = "";
    });
  }

  window.addEventListener?.("beforeinstallprompt", (event: Event) => {
    event.preventDefault();
    deferredPrompt = event as BeforeInstallPromptEvent;
    installBtn.textContent = "📲 Install App";
    setInstallTriggerVisible(true);
  });

  window.addEventListener?.("appinstalled", () => {
    deferredPrompt = null;
    setInstallTriggerVisible(false);
  });

  installBtn.addEventListener("click", async () => {
    if (deferredPrompt) {
      const promptEvent = deferredPrompt;
      deferredPrompt = null;
      try {
        await promptEvent.prompt();
        const choice = await promptEvent.userChoice;
        if (choice.outcome === "accepted") {
          setInstallTriggerVisible(false);
        }
        return;
      } catch {
        // Fall through to manual Home Screen instructions if the browser rejects prompt()
      }
    }
    installDialog?.showModal();
  });
}
