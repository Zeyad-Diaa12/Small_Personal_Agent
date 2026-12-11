// Pure, deterministic presence state reducer for the companion character (ADR-0021).
// Implements the fixed priority order: approval > error > notice > work > idle.

export const ALL_ANIMS = [
  "idle",
  "listening",
  "thinking",
  "planning",
  "tool_use",
  "waiting",
  "requesting_approval",
  "error_recovery",
  "success",
  "sleeping",
  "walk",
  "bed",
  "unsure",
  "warming",
  "notice",
  "bed_notice",
  "summoned",
] as const;

export type PresenceAnim = (typeof ALL_ANIMS)[number];

export const ALL_PROPS = [
  "searching",
  "computer_use",
  "file_management",
  "mcp_connection",
  "browser",
  "cloud",
  "watch_bell",
  "effort_spark",
  "memory",
  "hourglass",
] as const;

export type PresenceProp = (typeof ALL_PROPS)[number] | null;

export type BadgeTone = "ok" | "work" | "ask" | "notice" | "error" | "off";
export type PresencePriority = "approval" | "error" | "notice" | "work" | "idle";

export type WorkPhase =
  | "summoned"
  | "listening"
  | "thinking"
  | "planning"
  | "tool_use"
  | "waiting"
  | "warming"
  | "effort";

export interface PresenceInput {
  connected: boolean;
  stopped?: boolean;
  /** Local/cloud model lifecycle state: "ready" | "starting" | "warming" | "standby" | "missing" | "unknown". */
  modelState?: string;
  /** True when a cloud model is active (ADR-0043). */
  isCloud?: boolean;
  /** Human-readable model label, if available. */
  modelLabel?: string | null;

  /** Sleep controller state. */
  sleeping?: boolean;
  sleepPhase?: "walk" | "bed" | null;

  /** Priority 1 — Approval / user-only step. */
  pendingApprovals?: number;
  waitingForUser?: string | null;

  /** Priority 2 — Error / recovery. */
  errorActive?: boolean;
  errorLabel?: string | null;

  /** Priority 3 — Proactive notice that passed the gate. */
  noticeActive?: boolean;
  noticeLabel?: string | null;

  /** Priority 4 — Active work / task lifecycle. */
  busy?: boolean;
  paused?: boolean;
  workPhase?: WorkPhase | null;
  /** Real tool companion_state from tool.started (e.g. "browsing", "memory", "effort"). */
  toolState?: string | null;
  toolName?: string | null;
  /** True during ADR-0056 deep-thinking / high-effort steps. */
  effortActive?: boolean;
  /** Transient outcome after a task finishes (before returning to idle). */
  outcome?: "success" | "unsure" | "failed" | null;
  /** Optional explicit status string from the core. */
  statusLabel?: string | null;
}

export interface PresenceState {
  anim: PresenceAnim;
  prop: PresenceProp;
  badgeTone: BadgeTone;
  label: string;
  priority: PresencePriority;
}

const TOOL_PROP_MAP: Record<string, Exclude<PresenceProp, null>> = {
  searching: "searching",
  search: "searching",
  computer_use: "computer_use",
  cua: "computer_use",
  file_management: "file_management",
  files: "file_management",
  mcp_connection: "mcp_connection",
  mcp: "mcp_connection",
  browsing: "browser",
  browser: "browser",
  cloud: "cloud",
  watch_bell: "watch_bell",
  notice: "watch_bell",
  effort: "effort_spark",
  effort_spark: "effort_spark",
  memory: "memory",
  remember: "memory",
  recall: "memory",
  read_more: "memory",
  hourglass: "hourglass",
  waiting: "hourglass",
  wait: "hourglass",
};

/** Map a tool's companion_state or hint string onto a 24x24 prop id. */
export function resolveToolProp(toolState: string | null | undefined): PresenceProp {
  if (!toolState) return null;
  return TOOL_PROP_MAP[toolState.trim().toLowerCase()] ?? null;
}

/** Lay a window's overrides over the core's signals. A key given as undefined keeps the real
 * signal: a plain spread would copy it and erase, say, the running tool's phase. */
export function withOverrides(base: PresenceInput, overrides: Partial<PresenceInput>): PresenceInput {
  const given = Object.fromEntries(Object.entries(overrides).filter(([, v]) => v !== undefined));
  return { ...base, ...given };
}

/** Resolve the companion's honest visual state from real core/UI inputs.
 *
 * Fixed priority: approval > error > notice > work > idle.
 */
export function resolvePresence(input: PresenceInput): PresenceState {
  const cloudProp: PresenceProp = input.isCloud ? "cloud" : null;

  // 1. APPROVAL (highest priority)
  if ((input.pendingApprovals ?? 0) > 0 || Boolean(input.waitingForUser)) {
    const label =
      (input.pendingApprovals ?? 0) > 0
        ? "Waiting for your approval"
        : input.waitingForUser || "Waiting for you";
    return {
      anim: "requesting_approval",
      prop: cloudProp,
      badgeTone: "ask",
      label,
      priority: "approval",
    };
  }

  // 2. ERROR
  if (input.errorActive || input.outcome === "failed") {
    return {
      anim: "error_recovery",
      prop: cloudProp,
      badgeTone: "error",
      label: input.errorLabel || input.statusLabel || "Recovering from error",
      priority: "error",
    };
  }

  // 3. NOTICE (respects sleep — stays in bed with bed_notice instead of waking!)
  if (input.noticeActive) {
    const asleep = Boolean(input.sleeping || input.sleepPhase === "bed");
    return {
      anim: asleep ? "bed_notice" : "notice",
      prop: asleep ? null : "watch_bell",
      badgeTone: "notice",
      label: input.noticeLabel || "Proactive update",
      priority: "notice",
    };
  }

  // 4. WORK. "summoned" is the HUD's pose; it never hides loading, an outcome, a stopped
  // agent or a lost core, which then show as if the HUD were closed.
  // The pose means "ask me": only when a model can answer (ready, parked in standby, or cloud).
  const canAnswer = input.isCloud || input.modelState === "ready" || input.modelState === "standby";
  const summoned =
    input.workPhase === "summoned" && input.connected && !input.stopped && !input.outcome && canAnswer;
  if (summoned) {
    return {
      anim: "summoned",
      prop: cloudProp,
      badgeTone: "work",
      label: input.statusLabel || "Listening",
      priority: "work",
    };
  }
  const workPhase = input.workPhase === "summoned" ? null : input.workPhase;

  if (
    workPhase === "warming" ||
    (input.connected && !input.stopped && (input.modelState === "warming" || input.modelState === "starting"))
  ) {
    return {
      anim: "warming",
      prop: null,
      badgeTone: "work",
      label:
        input.statusLabel ||
        (input.modelState === "warming" ? "Waking model" : "Loading the model"),
      priority: "work",
    };
  }

  if (input.paused) {
    return {
      anim: "waiting",
      prop: "hourglass",
      badgeTone: "work",
      label: input.statusLabel || "Paused",
      priority: "work",
    };
  }

  if (input.busy || workPhase) {
    const phase = workPhase ?? "thinking";
    const toolProp = resolveToolProp(input.toolState);
    const effortProp: PresenceProp = input.effortActive ? "effort_spark" : null;

    switch (phase) {
      case "listening":
        return {
          anim: "listening",
          prop: cloudProp,
          badgeTone: "work",
          label: input.statusLabel || "Listening",
          priority: "work",
        };
      case "planning":
        return {
          anim: "planning",
          prop: effortProp ?? cloudProp,
          badgeTone: "work",
          label: input.statusLabel || "Planning",
          priority: "work",
        };
      case "tool_use":
        return {
          anim: "tool_use",
          prop: toolProp ?? effortProp ?? cloudProp,
          badgeTone: "work",
          label: input.statusLabel || (input.toolName ? `Using ${input.toolName}` : "Working"),
          priority: "work",
        };
      case "waiting":
        return {
          anim: "waiting",
          prop: toolProp ?? "hourglass",
          badgeTone: "work",
          label: input.statusLabel || "Waiting",
          priority: "work",
        };
      case "effort":
        return {
          anim: "thinking",
          prop: "effort_spark",
          badgeTone: "work",
          label: input.statusLabel || "Thinking deeply",
          priority: "work",
        };
      case "thinking":
      default:
        return {
          anim: "thinking",
          prop: effortProp ?? toolProp ?? cloudProp,
          badgeTone: "work",
          label: input.statusLabel || "Thinking",
          priority: "work",
        };
    }
  }

  if (input.outcome === "success") {
    return {
      anim: "success",
      prop: null,
      badgeTone: "ok",
      label: input.statusLabel || "Done",
      priority: "work",
    };
  }

  if (input.outcome === "unsure") {
    return {
      anim: "unsure",
      prop: null,
      badgeTone: "ok",
      label: input.statusLabel || "Not sure — please check",
      priority: "work",
    };
  }

  // 5. IDLE (lowest priority)
  if (!input.connected) {
    return {
      anim: "sleeping",
      prop: null,
      badgeTone: "off",
      label: "Waking up",
      priority: "idle",
    };
  }

  if (input.stopped) {
    return {
      anim: "sleeping",
      prop: null,
      badgeTone: "off",
      label: "Stopped",
      priority: "idle",
    };
  }

  if (input.sleepPhase === "walk") {
    return {
      anim: "walk",
      prop: null,
      badgeTone: "off",
      label: "Going to sleep",
      priority: "idle",
    };
  }

  if (input.sleepPhase === "bed") {
    return {
      anim: "bed",
      prop: null,
      badgeTone: "off",
      label: "Asleep",
      priority: "idle",
    };
  }

  if (input.sleeping) {
    return {
      anim: "sleeping",
      prop: null,
      badgeTone: "off",
      label: "Asleep",
      priority: "idle",
    };
  }

  if (input.modelState === "standby") {
    return {
      anim: "sleeping",
      prop: null,
      badgeTone: "off",
      label: "Standby (RAM freed)",
      priority: "idle",
    };
  }

  if (input.modelState && input.modelState !== "ready") {
    return {
      anim: "sleeping",
      prop: null,
      badgeTone: "off",
      label: "No model running",
      priority: "idle",
    };
  }

  return {
    anim: "idle",
    prop: cloudProp,
    badgeTone: "ok",
    label: input.statusLabel || "Ready",
    priority: "idle",
  };
}
