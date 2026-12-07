// Typed wrappers for the shell's update commands (ADR-0052). The web view has no updater
// permission: the Rust shell checks, downloads, verifies and installs.

import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

/** What the last check found. `version` is set only when a newer, signed version exists. */
export interface UpdateStatus {
  current: string;
  version: string | null;
  notes: string;
  date: string | null;
  error: string | null;
}

/** Download and install progress, sent while the user's chosen update runs. */
export interface UpdateProgress {
  state: "downloading" | "installing" | "failed";
  done: number;
  total: number | null;
  error?: string;
}

/** Ask the update feed for a newer version. */
export const updateCheck = () => invoke<UpdateStatus>("update_check");
/** The result of this run's last check, if any. */
export const updateStatus = () => invoke<UpdateStatus | null>("update_status");
/** Download, verify and install the version the last check found, then restart SPA. */
export const updateInstall = () => invoke<void>("update_install");

export const onUpdateStatus = (f: (s: UpdateStatus) => void): Promise<UnlistenFn> =>
  listen<UpdateStatus>("update-status", (e) => f(e.payload));
export const onUpdateProgress = (f: (p: UpdateProgress) => void): Promise<UnlistenFn> =>
  listen<UpdateProgress>("update-progress", (e) => f(e.payload));
