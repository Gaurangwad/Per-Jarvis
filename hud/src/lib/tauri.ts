// Thin wrappers so the HUD also runs in a plain browser during development.

export const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

// Outside Tauri the HUD runs in an Edge app window that the core shows and hides
// (core/jarvis/shell.py). It has no transparency, so it gets a themed backdrop.
if (typeof document !== "undefined" && !inTauri()) document.documentElement.classList.add("shell");

let shellHide: ((refocus: boolean) => void) | null = null;
/** How to hide the window when not in Tauri: App passes "ask the core". */
export function onShellHide(fn: (refocus: boolean) => void) {
  shellHide = fn;
}

export async function showWindow() {
  if (!inTauri()) return;
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  const w = getCurrentWindow();
  await w.show();
  await w.setFocus();
}

/** Hidden, never closed, so the next summon is instant. `refocus`: hand the keyboard
 *  back to the app you were in (not when you already clicked into another one). */
export async function hideWindow(refocus = true) {
  if (!inTauri()) {
    shellHide?.(refocus);
    return;
  }
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  await getCurrentWindow().hide();
}

export async function openExternal(url: string) {
  if (inTauri()) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}
