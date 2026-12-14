// The keys for SPA's actions (ADR-0062): one table of actions, one key grammar, typed wrappers
// for the Rust shortcut commands, and one live store every window reads its key labels from.
// The core config (`companion.shortcuts`) is the source of truth; Rust reports which global keys
// really work (`shortcut-status`). The full rule set lives in Rust `shortcuts::check`; this file
// only names keys and reads the result.

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { ShortcutSettings } from "../core/types";

export type ActionId = "summon" | "stop_all" | "search_settings" | "close_panel" | "complete_command";
export type GlobalAction = "summon" | "stop_all";
export type SendWith = ShortcutSettings["send_with"];

export interface ActionDef {
  id: ActionId;
  label: string;
  help: string;
  default: string;
  /** "global" works anywhere on the PC (registered by Rust); "app" only inside SPA. */
  scope: "global" | "app";
  canTurnOff: boolean;
}

/** Every rebindable action. Adding one later is one row here plus a handler branch. */
export const ACTIONS: readonly ActionDef[] = [
  { id: "summon", label: "Summon SPA", help: "Brings the character to your cursor.", default: "Ctrl+Alt+Space", scope: "global", canTurnOff: true },
  { id: "stop_all", label: "Stop everything", help: "Stops all of SPA's work at once.", default: "Ctrl+Alt+Shift+K", scope: "global", canTurnOff: false },
  { id: "search_settings", label: "Search settings", help: "Jumps to the search box in Settings.", default: "Ctrl+K", scope: "app", canTurnOff: true },
  { id: "close_panel", label: "Close a panel or menu", help: "Closes the HUD, the chat, a menu or the quit prompt.", default: "Esc", scope: "app", canTurnOff: true },
  { id: "complete_command", label: "Complete a / command", help: "Picks the first suggested skill in the chat box.", default: "Tab", scope: "app", canTurnOff: true },
];
export const ACTION_MAP = Object.fromEntries(ACTIONS.map((a) => [a.id, a])) as Record<ActionId, ActionDef>;
export const GLOBAL_ACTIONS: readonly GlobalAction[] = ["summon", "stop_all"];

export const DEFAULT_SHORTCUTS: ShortcutSettings = {
  summon: "Ctrl+Alt+Space",
  stop_all: "Ctrl+Alt+Shift+K",
  search_settings: "Ctrl+K",
  close_panel: "Esc",
  complete_command: "Tab",
  send_with: "enter",
};

// ---- The key grammar (spec §4.3) --------------------------------------------------------

const MODIFIERS = ["Ctrl", "Alt", "Shift"] as const;
const NAMED_CODES: Record<string, string> = {
  Space: "Space", Enter: "Enter", Escape: "Esc", Tab: "Tab", Backspace: "Backspace", Delete: "Delete",
  Insert: "Insert", Home: "Home", End: "End", PageUp: "PageUp", PageDown: "PageDown",
  ArrowUp: "Up", ArrowDown: "Down", ArrowLeft: "Left", ArrowRight: "Right",
};
const PUNCTUATION = ["Backquote", "Minus", "Equal", "BracketLeft", "BracketRight", "Backslash", "Semicolon", "Quote", "Comma", "Period", "Slash"];
/** How punctuation keys read on a US layout, used until a key press tells the real one. */
const US_CHAR: Record<string, [string, string]> = {
  Backquote: ["`", "~"], Minus: ["-", "_"], Equal: ["=", "+"], BracketLeft: ["[", "{"], BracketRight: ["]", "}"],
  Backslash: ["\\", "|"], Semicolon: [";", ":"], Quote: ["'", '"'], Comma: [",", "<"], Period: [".", ">"], Slash: ["/", "?"],
};
const US_SHIFT_DIGIT = [")", "!", "@", "#", "$", "%", "^", "&", "*", "("];
const MODIFIER_CODES = new Set(["ControlLeft", "ControlRight", "AltLeft", "AltRight", "ShiftLeft", "ShiftRight", "MetaLeft", "MetaRight", "OSLeft", "OSRight"]);

/** The stored name of a physical key (`KeyboardEvent.code`), or null when it can't be used. */
export function keyName(code: string): string | null {
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (/^Digit[0-9]$/.test(code)) return code.slice(5);
  if (/^F([1-9]|1[0-9]|2[0-4])$/.test(code)) return code;
  if (code in NAMED_CODES) return NAMED_CODES[code];
  if (PUNCTUATION.includes(code)) return code;
  return null;
}

export function isModifierCode(code: string): boolean {
  return MODIFIER_CODES.has(code);
}

export interface Mods {
  ctrl: boolean;
  alt: boolean;
  shift: boolean;
}

/** One formatter: modifiers in the order Ctrl, Alt, Shift, joined with "+", no spaces. */
export function formatCombo(mods: Mods, key: string | null): string {
  const parts: string[] = [];
  if (mods.ctrl) parts.push("Ctrl");
  if (mods.alt) parts.push("Alt");
  if (mods.shift) parts.push("Shift");
  if (key) parts.push(key);
  return parts.join("+");
}

export function parseCombo(combo: string): { mods: Mods; key: string } | null {
  const parts = combo.split("+").map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return null;
  const key = parts[parts.length - 1];
  const mods: Mods = { ctrl: false, alt: false, shift: false };
  for (const p of parts.slice(0, -1)) {
    if (p === "Ctrl") mods.ctrl = true;
    else if (p === "Alt") mods.alt = true;
    else if (p === "Shift") mods.shift = true;
    else return null;
  }
  if ((MODIFIERS as readonly string[]).includes(key)) return null;
  return { mods, key };
}

/** Characters a punctuation key really types on this keyboard, learned from key presses. */
const layoutChars = new Map<string, string>();

/** How a stored combo reads on screen: punctuation shows its character, the rest as stored. */
export function displayCombo(combo: string): string {
  const parsed = parseCombo(combo);
  if (!parsed || !PUNCTUATION.includes(parsed.key)) return combo;
  const ch = layoutChars.get(parsed.key) ?? US_CHAR[parsed.key][0];
  return formatCombo(parsed.mods, ch);
}

/** Whether a key press is this combo. "" (not set) never matches; the Windows key never does. */
export function matchesCombo(e: KeyboardEvent, combo: string | null | undefined): boolean {
  if (!combo) return false;
  const parsed = parseCombo(combo);
  if (!parsed || e.metaKey) return false;
  return (
    keyName(e.code) === parsed.key &&
    e.ctrlKey === parsed.mods.ctrl &&
    e.altKey === parsed.mods.alt &&
    e.shiftKey === parsed.mods.shift
  );
}

/** What a finished key press records as: the combo, or a refusal only the key press can tell. */
export type Recorded =
  | { kind: "combo"; combo: string }
  | { kind: "refused"; rule: "R1" | "R8" | "R9"; combo: string; char?: string };

export function recordFromEvent(e: KeyboardEvent): Recorded {
  const mods: Mods = { ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey };
  const name = keyName(e.code);
  if (e.metaKey) return { kind: "refused", rule: "R1", combo: formatCombo(mods, name) };
  if (!name) return { kind: "refused", rule: "R9", combo: formatCombo(mods, null) };
  const combo = formatCombo(mods, name);
  if (PUNCTUATION.includes(name) && e.key.length === 1 && !e.shiftKey && !(e.ctrlKey && e.altKey)) {
    layoutChars.set(name, e.key);
  }
  // R8: Ctrl+Alt is AltGr on many keyboards; when the press types a character other than the
  // key's own, taking it would stop the user typing that character.
  if (e.ctrlKey && e.altKey && e.key.length === 1) {
    const own = ownChars(name, e.shiftKey);
    if (own && !own.includes(e.key.toLowerCase())) return { kind: "refused", rule: "R8", combo, char: e.key };
  }
  return { kind: "combo", combo };
}

function ownChars(name: string, shift: boolean): string[] | null {
  if (/^[A-Z]$/.test(name)) return [name.toLowerCase()];
  if (/^[0-9]$/.test(name)) return shift ? [name, US_SHIFT_DIGIT[Number(name)]] : [name];
  if (PUNCTUATION.includes(name)) {
    const known = layoutChars.get(name);
    return [...US_CHAR[name], ...(known ? [known] : [])];
  }
  return null;
}

/** The modifiers held right now, as the live preview while recording: "Ctrl+Alt+…". */
export function previewMods(e: KeyboardEvent): string {
  const held = formatCombo({ ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey }, null);
  return held ? `${held}+…` : "";
}

// ---- Refusal wording (spec §4.5, §8) -----------------------------------------------------

export type Rule = "R1" | "R2" | "R3" | "R4" | "R5" | "R6" | "R7" | "R8" | "R9" | "R10";

const WINDOWS_PURPOSE: Record<string, string> = {
  "Alt+Tab": "switch windows",
  "Alt+Esc": "switch windows",
  "Alt+F4": "close a window",
  "Alt+Space": "open a window's menu",
  "Ctrl+Esc": "open Start",
  "Ctrl+Shift+Esc": "open Task Manager",
  "Ctrl+Alt+Delete": "open the security screen",
};
const EDITING_PURPOSE: Record<string, string> = {
  "Ctrl+C": "copies",
  "Ctrl+V": "pastes",
  "Ctrl+X": "cuts",
  "Ctrl+Z": "undoes",
  "Ctrl+Y": "redoes",
  "Ctrl+A": "selects everything",
  "Ctrl+Backspace": "deletes a word",
  "Ctrl+Delete": "deletes a word",
};

export function refusalText(rule: Rule, combo: string, extra: { char?: string; current?: string } = {}): string {
  const keys = displayCombo(combo);
  switch (rule) {
    case "R1": return "Windows keeps Windows-key shortcuts for itself. Use Ctrl, Alt and Shift instead.";
    case "R2": return `Windows uses ${keys} to ${WINDOWS_PURPOSE[combo] ?? "do something else"}. Pick different keys.`;
    case "R3": return "Add Ctrl or Alt. A key on its own is needed for typing.";
    case "R4": return "Shift with a key types a capital or a symbol. Add Ctrl or Alt.";
    case "R5": return "Keys that work in every app need two of Ctrl, Alt and Shift, so they don't take keys other apps use.";
    case "R6": return "Windows doesn't let apps use F12 everywhere. Pick a different key.";
    case "R7": return `${keys} already ${EDITING_PURPOSE[combo] ?? "edits text"} in text boxes. Pick different keys.`;
    case "R8": return `On your keyboard, ${keys} types "${extra.char ?? "?"}". Pick different keys.`;
    case "R9": return "That key can't be used in a shortcut. Pick a letter, number, F-key or Space.";
    case "R10": return `Stop everything always needs keys. Press new keys, or Esc to keep ${displayCombo(extra.current ?? "")}.`;
  }
}

// ---- Rust commands (companion/src-tauri/src/shortcuts.rs) ---------------------------------

export type ShortcutErrorCode = "taken" | "refused" | "invalid" | "in_use_by_spa";
export interface ShortcutError {
  code: ShortcutErrorCode;
  combo: string;
  /** For `invalid`: which §4.5 rule refused the combo, and the words to show under the row. */
  rule?: Rule;
  message?: string;
}
export type KeyState = "working" | "not_working" | "temporary" | "none" | "not_set";
export interface StatusEntry {
  action: GlobalAction;
  /** The key that state is about: the live fallback for `temporary`, else the saved key. */
  combo: string;
  state: KeyState;
  code?: ShortcutErrorCode;
  /** The user's saved key, when it differs from `combo` (a temporary fallback). */
  saved?: string;
}
export interface PressedPayload {
  action: GlobalAction;
  combo: string;
}

const CODES = new Set<ShortcutErrorCode>(["taken", "refused", "invalid", "in_use_by_spa"]);

/** A failed command rejects with the serialized ShortcutError; anything else is "refused".
 * The library's own error text is never shown. */
export function toShortcutError(e: unknown, combo: string): ShortcutError {
  let v: unknown = e;
  if (typeof v === "string") {
    try {
      v = JSON.parse(v);
    } catch {
      return { code: "refused", combo };
    }
  }
  if (v && typeof v === "object" && CODES.has((v as ShortcutError).code)) {
    const err = v as ShortcutError;
    return {
      code: err.code,
      combo: err.combo || combo,
      ...(err.rule ? { rule: err.rule } : {}),
      ...(typeof err.message === "string" && err.message ? { message: err.message } : {}),
    };
  }
  return { code: "refused", combo };
}

/** Rule check for any action; resolves with the normalized combo. */
export async function shortcutCheck(action: ActionId, combo: string): Promise<string> {
  try {
    return await invoke<string>("shortcut_check", { action, combo });
  } catch (e) {
    throw toShortcutError(e, combo);
  }
}
/** Register a new global key next to the old one; it does nothing until commit. null = not set. */
export async function shortcutStage(action: GlobalAction, combo: string | null): Promise<void> {
  try {
    await invoke<void>("shortcut_stage", { action, combo });
  } catch (e) {
    throw toShortcutError(e, combo ?? "");
  }
}
/** Stage several global keys at once ("" = not set). Results per action. */
export async function shortcutStageAll(
  map: Partial<Record<GlobalAction, string>>,
): Promise<Partial<Record<GlobalAction, ShortcutError | null>>> {
  const raw = await invoke<unknown>("shortcut_stage_all", { map });
  return readStageAll(raw, map);
}
export const shortcutCommit = (actions: GlobalAction[]) => invoke<void>("shortcut_commit", { actions });
export const shortcutAbort = (actions: GlobalAction[]) => invoke<void>("shortcut_abort", { actions });
/** Up to 3 free keys near `combo` for `action`, tested on this PC. */
export async function shortcutProbe(action: GlobalAction, combo: string): Promise<string[]> {
  try {
    const out = await invoke<string[]>("shortcut_probe", { action, combo });
    return Array.isArray(out) ? out.slice(0, 3) : [];
  } catch {
    return [];
  }
}
/** While on, Rust reports presses of SPA's global keys (`shortcut-pressed`) instead of acting
 * on them; Stop everything still stops. */
export const shortcutRecording = (on: boolean) => invoke<void>("shortcut_recording", { on }).catch(() => {});
export const shortcutApplySaved = (map: Record<GlobalAction, string>) =>
  invoke<StatusEntry[]>("shortcut_apply_saved", { map });
export const shortcutStatus = () => invoke<StatusEntry[]>("shortcut_status");

/** `shortcut_stage_all` returns `Vec<(String, Result<(), ShortcutError>)>`; serde writes that as
 * `[["summon", {"Ok": null}], ["stop_all", {"Err": {...}}]]`. A flat `{action, error}` list or a
 * map is accepted too. */
function readStageAll(
  raw: unknown,
  map: Partial<Record<GlobalAction, string>>,
): Partial<Record<GlobalAction, ShortcutError | null>> {
  const out: Partial<Record<GlobalAction, ShortcutError | null>> = {};
  const put = (action: unknown, result: unknown) => {
    if (action !== "summon" && action !== "stop_all") return;
    const combo = map[action] ?? "";
    if (result && typeof result === "object" && "Err" in result) out[action] = toShortcutError((result as { Err: unknown }).Err, combo);
    else if (result && typeof result === "object" && "error" in result && (result as { error: unknown }).error) out[action] = toShortcutError((result as { error: unknown }).error, combo);
    else if (result && typeof result === "object" && "code" in result) out[action] = toShortcutError(result, combo);
    else out[action] = null;
  };
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (Array.isArray(item)) put(item[0], item[1]);
      else if (item && typeof item === "object") put((item as { action: unknown }).action, item);
    }
  } else if (raw && typeof raw === "object") {
    for (const [action, result] of Object.entries(raw)) put(action, result);
  }
  return out;
}

// ---- The live store ---------------------------------------------------------------------

class ShortcutStore {
  /** The saved keys, as the core has them. */
  map = $state<ShortcutSettings>({ ...DEFAULT_SHORTCUTS });
  /** What Rust says about each global key; empty outside the app or before it answers. */
  status = $state<Partial<Record<GlobalAction, StatusEntry>>>({});
  /** The Reset all confirm row (Settings › Shortcuts header and page share it). */
  confirmResetAll = $state(false);
  /** A line under the Shortcuts header, after Reset all. */
  pageMessage = $state("");

  /** Read `companion.shortcuts` from a settings object (also the legacy `summon_shortcut`). */
  setFromSettings(companion: unknown): void {
    const c = (companion ?? {}) as { shortcuts?: Partial<ShortcutSettings>; summon_shortcut?: string | null };
    const next: ShortcutSettings = { ...DEFAULT_SHORTCUTS };
    if (typeof c.summon_shortcut === "string") next.summon = c.summon_shortcut;
    const saved = c.shortcuts ?? {};
    for (const a of ACTIONS) {
      const v = saved[a.id];
      if (typeof v === "string") next[a.id] = v;
    }
    if (saved.send_with === "enter" || saved.send_with === "ctrl_enter") next.send_with = saved.send_with;
    if (!next.stop_all) next.stop_all = DEFAULT_SHORTCUTS.stop_all;
    if (JSON.stringify(next) !== JSON.stringify(this.map)) this.map = next;
  }

  setStatus(entries: StatusEntry[] | null | undefined): void {
    if (!Array.isArray(entries)) return;
    const next = { ...this.status };
    for (const e of entries) {
      if (e && (e.action === "summon" || e.action === "stop_all")) next[e.action] = e;
    }
    this.status = next;
  }

  /** The saved keys for an action ("" = not set). */
  value(id: ActionId): string {
    return this.map[id] ?? "";
  }

  /** The keys that work right now, for labels like "Stop the agent (…)". "" when none do. */
  label(id: ActionId): string {
    if (id === "summon" || id === "stop_all") {
      const st = this.status[id];
      if (st) {
        if (st.state === "working" || st.state === "temporary") return displayCombo(st.combo || this.map[id]);
        return "";
      }
    }
    const v = this.map[id];
    return v ? displayCombo(v) : "";
  }

  isDefault(id: ActionId): boolean {
    return this.map[id] === DEFAULT_SHORTCUTS[id];
  }

  get allDefault(): boolean {
    return ACTIONS.every((a) => this.isDefault(a.id)) && this.map.send_with === DEFAULT_SHORTCUTS.send_with;
  }

  /** Global actions whose keys don't work (not counting ones the user turned off). */
  get broken(): StatusEntry[] {
    return GLOBAL_ACTIONS.map((a) => this.status[a]).filter(
      (s): s is StatusEntry => !!s && s.state !== "working" && s.state !== "not_set",
    );
  }

  /** The action that already uses `combo`, other than `except`. */
  owner(combo: string, except: ActionId): ActionId | null {
    if (!combo) return null;
    for (const a of ACTIONS) {
      if (a.id !== except && this.map[a.id] === combo) return a.id;
    }
    return null;
  }
}

export const shortcuts = new ShortcutStore();
export const shortcutLabel = (id: ActionId) => shortcuts.label(id);

/** Keep the store's key states current from Rust's `shortcut-status` event. */
export function watchShortcutStatus(): () => void {
  let off: (() => void) | null = null;
  let gone = false;
  try {
    void listen<StatusEntry[]>("shortcut-status", (ev) => shortcuts.setStatus(ev.payload))
      .then((f) => (gone ? f() : (off = f)))
      .catch(() => {});
  } catch {
    /* outside Tauri */
  }
  return () => {
    gone = true;
    off?.();
  };
}
