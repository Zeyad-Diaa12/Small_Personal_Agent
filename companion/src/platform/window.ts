// Typed wrappers for the Rust shell's commands (companion/src-tauri). The UI calls these, never
// `invoke` directly, so the command names and argument shapes live in one place.

import { invoke } from "@tauri-apps/api/core";
import { emitTo } from "@tauri-apps/api/event";
import { getCurrentWindow, Window } from "@tauri-apps/api/window";

export interface Placement {
  chat: boolean;
  stageW: number;
  stageH: number;
  chatW: number;
  chatH: number;
}

/** Size and place the window; returns true when the chat sits on the character's left. */
export const placeWindow = (p: Placement) => invoke<boolean>("place_window", { ...p });
/** Walk to a corner to sleep (or stay, for "stay"). */
export const sleepMove = (corner: string, animate: boolean) => invoke<void>("sleep_move", { corner, animate });
/** Walk back from the sleeping corner. */
export const wakeMove = (animate: boolean) => invoke<void>("wake_move", { animate });
/** Whether the left mouse button is held (the web view gets no events during an OS drag). */
export const primaryButtonDown = () => invoke<boolean>("primary_button_down");
/** Move the window with the cursor until the left button is released (the user's drag). */
export const followDrag = () => invoke<void>("follow_drag");
/** The Windows Open dialog over the companion; full paths, none if cancelled (ADR-0049). */
export const pickAttachments = () => invoke<string[]>("pick_attachments");
/** The bytes of an image file the user picked or dropped, to shrink before sending. */
export const readImage = (path: string) => invoke<ArrayBuffer>("read_image", { path });
export const openSettings = () => invoke<void>("open_settings");
export async function openFirstChat() {
  const main = await Window.getByLabel("main");
  if (!main) throw new Error("The SPA companion is unavailable.");
  await main.show();
  await main.setFocus();
  await emitTo({ kind: "WebviewWindow", label: "main" }, "show-first-chat");
  await getCurrentWindow().close();
}

export const quitApp = () => invoke<void>("quit_app");
/** Port and token of the running core (starting it if needed). */
export const coreConnection = () => invoke<{ port: number; token: string; session_id: string }>("core_connection");
