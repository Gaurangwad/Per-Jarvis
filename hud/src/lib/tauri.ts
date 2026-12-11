// Thin wrappers so the HUD also runs in a plain browser during development.

const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export async function showWindow() {
  if (!inTauri()) return;
  const { getCurrentWindow } = await import("@tauri-apps/api/window");
  const w = getCurrentWindow();
  await w.show();
  await w.setFocus();
}

/** Hidden, never closed, so the next summon is instant. */
export async function hideWindow() {
  if (!inTauri()) return;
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
