// Shapes shared by the core client and the UI (ADR-0013 event payloads, companion settings).

export type Anim =
  | "idle" | "listening" | "thinking" | "planning" | "tool_use" | "waiting"
  | "requesting_approval" | "error_recovery" | "success" | "sleeping"
  // the companion's own sleep scene (real idleness, ADR-0021 note), never agent work:
  | "walk" | "bed";
// Reactions answer the user's own mouse input (and waking from sleep), never agent work.
export type Reaction =
  | "poked" | "giggle" | "petted" | "dizzy" | "wave" | "held" | "land" | "yawn"
  // added 2026-12-06, picked at random for a click or a drag
  | "surprised" | "laugh" | "love" | "cheer" | "carried"
  // added 2026-12-07, richer click, drag, and landing variety
  | "dance" | "shy" | "proud" | "zoom" | "flop";
export type Prop = "searching" | "computer_use" | "file_management" | "mcp_connection" | null;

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
}

/** The result of Undo task: how many changes were reversed, and which were left, and why. */
export interface UndoResult {
  undo_key: string;
  undone: number;
  skipped: (FileChange & { why: string })[];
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
  /** What the user attached to their message (ADR-0049): names only, never image bytes. */
  attachments?: AttachmentInfo[];
  time: number;
}

export interface AttachmentInfo {
  kind: "image" | "file" | "folder";
  name: string;
  path?: string;
}

/** One attachment as sent with ``instruction.submit`` (ADR-0049). */
export type AttachmentWire =
  | { kind: "image"; mime: "image/jpeg" | "image/png"; data: string; name: string }
  | { kind: "file"; path: string };

export interface CompanionPrefs {
  sleep_after_minutes: number;
  sleep_corner: "bottom-right" | "bottom-left" | "top-right" | "top-left" | "stay";
  scale: 2 | 3;
  /** How solid the character is, 30-100 percent; solid while the mouse is on it. */
  opacity: number;
  /** How often it says something of its own; never about work it is not doing. */
  chatter: "off" | "sometimes" | "often";
}
