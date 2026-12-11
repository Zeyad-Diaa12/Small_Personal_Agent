// Shapes shared by the core client and the UI (ADR-0013 event payloads, companion settings).

import type { PresenceAnim, PresenceProp } from "./presence";

export type Anim = PresenceAnim;
// Reactions answer the user's own mouse input (and waking from sleep), never agent work.
export type Reaction =
  | "poked" | "giggle" | "petted" | "dizzy" | "wave" | "held" | "land" | "yawn"
  // added 2026-12-06, picked at random for a click or a drag
  | "surprised" | "laugh" | "love" | "cheer" | "carried"
  // added 2026-12-07, richer click, drag, and landing variety
  | "dance" | "shy" | "proud" | "zoom" | "flop";
export type Prop = PresenceProp;

export interface ApprovalPreviewDiff {
  summary?: string;
  files?: { path: string; kind?: string; detail?: string }[];
  lines?: string[];
}

export interface Approval {
  approval_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  risk: string;
  reason: string;
  scopes: string[];
  /** The one app a "task" answer covers (typing into it, ADR-0027 note). */
  for_app?: string;
  for_site?: string;
  data_egress?: string | null;
  description?: string;
  model_label?: string | null;
  is_cloud?: boolean;
  cloud?: boolean | string | null;
  preview?: string | string[] | ApprovalPreviewDiff | null;
}

/** An earlier message of the chat that SPA looked back at (ADR-0034). */
export interface Excerpt {
  speaker: string; // "user", "assistant" or "tool:<name>"
  time: number;
  text: string;
  untrusted?: boolean; // a tool result: may hold text written by others
}

/** One file change of a task (ADR-0045). "permanent": deleted or replaced on a drive without a
 * Recycle Bin, so it cannot be undone. */
export interface FileChange {
  kind: "created" | "moved" | "deleted" | "overwritten" | "permanent";
  path: string;
  to?: string;
  folder?: boolean;
}

/** What a task changed, written by the core from its records, never by the model. */
export interface TaskReport {
  undo_key: string;
  changes: FileChange[];
  more: number; // changes beyond the listed ones
  undoable: boolean;
  untracked: { tool: string; source: string; count: number }[];
  /** Count of steps where adaptive effort escalated (ADR-0056). */
  escalated_steps?: number;
  escalated?: { count: number; steps?: unknown[] };
  /** Optional allowed folder touched by this task, offered for quick watch creation. */
  watchable_folder?: string;
}

/** The result of Undo task: how many changes were reversed, and which were left, and why. */
export interface UndoResult {
  undo_key: string;
  undone: number;
  skipped: (FileChange & { why: string })[];
}

/** One undoable task entry returned by `tasks.undoable` (ADR-0045, ADR-0059). */
export interface UndoableTask {
  chat_id: string;
  chat_title: string;
  undo_key: string;
  change_count: number;
}

/** Live step summary tracked for HUD / task progress views. */
export interface StepSummary {
  step: number;
  tool: string;
  detail?: string;
  status: "running" | "ok" | "failed";
  effort_rung?: number;
  started_at?: number;
  finished_at?: number;
}

/** Adaptive effort state pushed by `agent.effort` (ADR-0056). */
export interface EffortState {
  task_id?: string | null;
  step: number;
  rung: number;
  reason?: string;
  model_label?: string | null;
}

/** Live memory and model residency snapshot from `runtime.resources` (ADR-0058). */
export interface ResourceSnapshot {
  core_mb: number;
  llama_mb: number;
  total_mb: number;
  vram_used_mb: number | null;
  vram_total_mb: number | null;
  model_state: string;
  standby_reason?: string | null;
}

/** `settings.patch`: the new snapshot and the revision the patch was applied to. */
export interface SettingsPatchResult {
  settings: any;
  revision: string;
  previous_revision: string;
}

/** Global proactivity ceiling and per-watch mode (ADR-0060). */
export type ProactivityLevel = "off" | "notice" | "suggest" | "act";

/** One configured proactive watch (ADR-0060). */
export interface WatchItem {
  id: string;
  name: string;
  kind: "folder" | "page" | "time" | "mcp" | "spa" | string;
  target: string | Record<string, unknown>;
  predicate?: Record<string, unknown>;
  instruction?: string;
  condition?: string;
  action?: string;
  level: ProactivityLevel;
  interval_s?: number;
  interval_seconds?: number;
  enabled: boolean;
  paused?: boolean;
  status?: string;
  paused_reason?: string | null;
  last_checked_at?: string | null;
  last_checked?: string | null;
  last_matched_at?: string | null;
  last_triggered?: string | null;
  proposed?: boolean;
  source_task_id?: string | null;
}

/** One proactive inbox notice or quarantined watch proposal (ADR-0060, ADR-0061). */
export interface ProactiveItem {
  id: string;
  kind?: "notice" | "proposal" | string;
  title?: string;
  text: string;
  summary?: string;
  source_kind?: "local" | "online" | "mcp";
  source_domain?: string | null;
  source_label?: string | null;
  watch_id?: string | null;
  watch_name?: string | null;
  watch?: Partial<WatchItem> | null;
  chat_id?: string | null;
  read?: boolean;
  snoozed_until?: string | null;
  created_at?: string | number;
  level?: ProactivityLevel;
}

/** Egress summary returned by `egress.summary` for "What leaves this PC". */
export interface EgressChannel {
  enabled?: boolean;
  active?: boolean;
  summary?: string;
  label?: string;
  destinations?: string[];
  details?: string[];
  count?: number;
  provider?: string | null;
  images?: boolean;
  [key: string]: unknown;
}

export interface EgressSummary {
  cloud: EgressChannel;
  page_watches: EgressChannel;
  remote_mcp: EgressChannel;
  browser: EgressChannel;
  updates: EgressChannel;
}

/** Proven skill reflex entry returned by `reflex.list` (ADR-0061). */
export interface ReflexItem {
  skill: string;
  id?: string;
  skill_name?: string;
  template?: string;
  trigger?: string;
  runs?: number;
  fallbacks?: number;
  success_rate?: number;
  enabled?: boolean;
  skill_enabled?: boolean;
}

/** Sanitized payload emitted by Rust `summon-activated` (ADR-0059). */
export interface SummonEventPayload {
  cursor: [number, number] | null;
  app: string | null;
  title: string | null;
  selection: string | null;
  blocked_reason: string | null;
}

/** A staged memory patch or error-fix waiting for user approval (ADR-0047). */
export interface LearningSuggestion {
  id: string;
  kind: "error_fix" | "memory_patch";
  summary: string;
  payload: Record<string, unknown>;
  tainted: boolean;
  created: string;
}

/** A quarantined skill draft or targeted skill patch in skills/_drafts/ (ADR-0048). */
export interface SkillDraft {
  id: string;
  kind: "new" | "patch";
  name: string;
  description: string;
  reason: string;
  text: string;
  diff?: string;
  tainted: boolean;
  warnings?: string[];
  created: string;
  source_task_id?: string;
}

export interface ChatItem {
  kind:
    | "user"
    | "agent"
    | "tool"
    | "error"
    | "info"
    | "summary"
    | "recall"
    | "memory"
    | "report"
    | "suggestion"
    | "draft";
  text: string;
  detail?: string;
  raw?: string; // technical text behind a "Details" fold
  status?: "running" | "ok" | "failed";
  /** Adaptive effort rung active on this step (ADR-0056). */
  effort_rung?: number;
  /** Outcome reported by `task.completed` (ADR-0054). */
  outcome?: "done" | "unsure";
  excerpts?: Excerpt[];
  /** A memory change SPA made (ADR-0036): what Undo reverts, and whether it was undone. */
  change_id?: string;
  undone?: boolean;
  /** A task's report (ADR-0045), and what Undo task did once it ran. */
  report?: TaskReport;
  undo?: UndoResult;
  /** Multi-step task id eligible for one-click "Save as skill" (ADR-0048). */
  task_id?: string;
  saveable?: boolean;
  /** Staged learning suggestion or quarantined skill draft (ADR-0047, ADR-0048). */
  suggestion?: LearningSuggestion;
  draft?: SkillDraft;
  resolved?: "approved" | "dismissed";
  /** What the user attached to their message (ADR-0049, ADR-0059): names only, never image bytes. */
  attachments?: AttachmentInfo[];
  time: number;
}

export interface AttachmentInfo {
  kind: "image" | "file" | "folder" | "selection";
  name: string;
  path?: string;
  app?: string;
  title?: string;
}

/** Ephemeral selected text captured via opt-in Summon hotkey (ADR-0059). Never persisted. */
export interface SelectionAttachment {
  kind: "selection";
  text: string;
  app?: string;
  title?: string;
}

/** One attachment as sent with ``instruction.submit`` (ADR-0049, ADR-0059). */
export type AttachmentWire =
  | { kind: "image"; mime: "image/jpeg" | "image/png"; data: string; name: string }
  | { kind: "file"; path: string }
  | SelectionAttachment;

export type EffortMode = "off" | "auto" | "always";

/** `companion.shortcuts` in the core config (ADR-0062). Keys use the one grammar of
 * `platform/shortcuts.svelte.ts`: `Ctrl+Alt+Shift+K`, `Ctrl+K`, `Esc`. */
export interface ShortcutSettings {
  summon: string;
  stop_all: string;
  search_settings: string;
  close_panel: string;
  complete_command: string;
  send_with: "enter" | "ctrl_enter";
}

export interface CompanionPrefs {
  sleep_after_minutes: number;
  sleep_corner: "bottom-right" | "bottom-left" | "top-right" | "top-left" | "stay";
  scale: 2 | 3;
  /** How solid the character is, 30-100 percent; solid while the mouse is on it. */
  opacity: number;
  /** How often it says something of its own; never about work it is not doing. */
  chatter: "off" | "sometimes" | "often";
  /** The keys for SPA's actions (ADR-0062). "" means not set, never for `stop_all`. */
  shortcuts?: Partial<ShortcutSettings>;
  /** Opt-in: read focused text selection via UIA on summon (ADR-0059). */
  summon_read_selection?: boolean;
  /** Executables where summon never reads selection text. */
  summon_excluded_apps?: string[];
  /** Whether incoming approvals force-expand full chat instead of showing in the compact HUD. */
  open_chat_on_approval?: boolean;
}

/** Partial typed view of newer top-level settings fields (ADR-0056, ADR-0058, ADR-0059, ADR-0060). */
export interface ControlSettingsFields {
  effort_mode?: EffortMode;
  idle_unload_minutes?: number;
  proactivity_level?: ProactivityLevel;
  quiet_hours_enabled?: boolean;
  quiet_hours_start?: string;
  quiet_hours_end?: string;
  companion?: CompanionPrefs;
}
