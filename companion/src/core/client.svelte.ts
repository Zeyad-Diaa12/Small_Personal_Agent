// Reactive projection of the SPA core's state (ADR-0013, ADR-0021, ADR-0058, ADR-0059, ADR-0060).
// Delegates WebSocket/JSON-RPC transport to `transport.ts`, transcript building to `transcript.ts`,
// and visual presence resolution to the pure reducer in `presence.ts`.

import { explain } from "./errors";
import {
  resolvePresence,
  withOverrides,
  type BadgeTone,
  type PresenceInput,
  type PresenceState,
  type WorkPhase,
} from "./presence";
import { ending } from "../features/chat/format";
import { applyEvent, replay, summarizeArgs } from "./transcript";
import { RpcTransport, type QueuedEvent } from "./transport";
import type {
  Anim,
  Approval,
  AskLaterItem,
  AttachmentInfo,
  AttachmentWire,
  AutomationsSnapshot,
  ChatItem,
  EffortState,
  EgressSummary,
  McpReadGrant,
  McpWatchTool,
  ProactiveItem,
  ProactivityLevel,
  Prop,
  ReflexItem,
  RehearsalResult,
  ResourceSnapshot,
  RoutineStep,
  SelectionAttachment,
  SettingsPatchResult,
  StepSummary,
  TaskEnd,
  UndoableTask,
  UndoResult,
  WatchItem,
} from "./types";

export type * from "./types";
export { explain } from "./errors";

const SUMMARIZING = "Summarizing earlier messages…";

export type TaskControl = "task.cancel" | "task.pause" | "task.resume" | "agent.stop" | "agent.resume";
const CONTROL_NAMES: Record<TaskControl, string> = {
  "task.cancel": "Cancel",
  "task.pause": "Pause",
  "task.resume": "Resume",
  "agent.stop": "Stop all",
  "agent.resume": "Resume",
};

function normalizeStep(raw: any, fallbackStep: number): StepSummary {
  const status =
    raw?.status === "ok" || raw?.status === "failed"
      ? raw.status
      : typeof raw?.ok === "boolean"
        ? raw.ok
          ? "ok"
          : "failed"
        : "running";
  return {
    step: Number(raw?.step ?? fallbackStep),
    tool: String(raw?.tool ?? raw?.name ?? "step"),
    detail: raw?.detail ? String(raw.detail) : raw?.arguments ? summarizeArgs(raw.arguments) : undefined,
    status,
    effort_rung: typeof raw?.effort_rung === "number" ? raw.effort_rung : typeof raw?.rung === "number" ? raw.rung : undefined,
    started_at: typeof raw?.started_at === "number" ? raw.started_at : undefined,
    finished_at: typeof raw?.finished_at === "number" ? raw.finished_at : undefined,
  };
}

class CoreClient {
  connected = $state(false);
  error = $state("");
  busy = $state(false);
  paused = $state(false);
  stopped = $state(false);
  /** Stop was pressed and the core has not said the task ended yet: the buttons show it. */
  stopping = $state(false);
  /** Manual or Auto approvals (ADR-0027), as saved in the settings. */
  approvalMode = $state<"manual" | "auto">("manual");
  /** ``cloud`` and ``label`` are set while a cloud model is in use (ADR-0043). */
  model = $state<{ state: string; alias: string | null; detail: string; cloud?: string; label?: string }>({
    state: "unknown", alias: null, detail: "",
  });
  chat = $state<ChatItem[]>([]);
  /** The open chat (null until its first message creates it). */
  chatId = $state<string | null>(null);
  chatTitle = $state<string | null>(null);
  approvals = $state<Approval[]>([]);
  /** A step only the user can do (a password, a CAPTCHA); the task waits for Continue. */
  waiting = $state<string | null>(null);
  /** "sign_in_window" when the waiting step is a sign-in the user can do in a normal window. */
  waitingAction = $state("");
  status = $state("");
  /** How full the model's memory is (ADR-0037): last prompt size, window, summary point. */
  context = $state<{ tokens: number; window: number; point: number; estimated: boolean } | null>(null);

  /** Live running/recent tool steps for the HUD and progress cards. */
  steps = $state<StepSummary[]>([]);
  /** Current adaptive effort state (ADR-0056). */
  effort = $state<EffortState | null>(null);
  /** Honest outcome of the most recent completed task (ADR-0054). */
  lastOutcome = $state<"done" | "unsure" | "asked" | null>(null);
  /** How the most recent task ended (ADR-0075). */
  lastEnd = $state<TaskEnd | null>(null);
  /** Count of unread proactive inbox notices (ADR-0060). */
  unreadNotices = $state(0);
  pendingActions = $state(0);
  #attentionRunning = false;
  #attentionDirty = false;
  async refreshAttention(): Promise<void> {
    // Pausing all automations can emit many events at once. Keep one request in flight.
    this.#attentionDirty = true;
    if (this.#attentionRunning) return;
    this.#attentionRunning = true;
    try {
      while (this.#attentionDirty) {
        this.#attentionDirty = false;
        const result = await this.request<{
          pending_actions: number; active: boolean; paused: boolean; proactivity_level: ProactivityLevel;
        }>("proactive.attention", {}).catch(() => null);
        if (!result || this.#attentionDirty) continue;
        this.pendingActions = result.pending_actions;
        this.watchesPaused = result.paused;
        this.watchesActive = result.active && result.proactivity_level !== "off";
        if (result.paused || result.proactivity_level === "off" || result.proactivity_level === "notice") {
          this.#waitingNotices = [];
          this.activeNotice = null;
        }
      }
    } finally {
      this.#attentionRunning = false;
    }
  }
  /** Currently interrupting Suggest-level notice shown in NoticeBubble. */
  activeNotice = $state<ProactiveItem | null>(null);
  #waitingNotices: ProactiveItem[] = [];
  /** Whether at least one proactive watch is enabled. */
  watchesActive = $state(false);
  /** Whether proactive watches are globally paused. */
  watchesPaused = $state(false);
  /** True while the local model is unloaded in RAM-saving standby (ADR-0058). */
  standby = $derived(this.model.state === "standby");

  // Internal signals fed into `resolvePresence(...)` (ADR-0021, ADR-0059).
  #workPhase = $state<WorkPhase | null>(null);
  #toolState = $state<string | null>(null);
  #toolName = $state<string | null>(null);
  #errorActive = $state(false);
  #errorLabel = $state<string | null>(null);
  #transientOutcome = $state<"success" | "unsure" | "failed" | null>(null);
  #stepCounter = 0;

  #basePresence = $derived(this.presence());
  anim = $derived<Anim>(this.#basePresence.anim);
  prop = $derived<Prop>(this.#basePresence.prop);
  badgeTone = $derived<BadgeTone>(this.#basePresence.badgeTone);

  #listeners = new Set<(method: string, params: any) => void>();
  #settle: ReturnType<typeof setTimeout> | null = null;
  #transport: RpcTransport;

  constructor() {
    this.#transport = new RpcTransport({
      onSynced: (state, chat, queued) => {
        this.#sync(state, chat, queued);
        this.connected = true;
        this.error = "";
      },
      onEvent: (method, params) => this.#onEvent(method, params),
      onDisconnected: (err) => {
        this.connected = false;
        this.stopping = false;
        // Nobody can answer a card while the core is gone; the snapshot restores them.
        this.approvals = [];
        this.waiting = null;
        this.waitingAction = "";
        this.#resetLiveSignals();
        if (err !== undefined) this.error = err;
      },
    });
  }

  /** Compute the honest companion visual state via the pure reducer (ADR-0021, ADR-0059). */
  presence(overrides: Partial<PresenceInput> = {}): PresenceState {
    const noticeLabel = this.activeNotice
      ? this.activeNotice.title || this.activeNotice.text || "Proactive update"
      : null;
    const base: PresenceInput = {
      connected: this.connected,
      stopped: this.stopped,
      modelState: this.model.state,
      isCloud: Boolean(this.model.cloud),
      modelLabel: this.model.label ?? this.model.alias,
      pendingApprovals: this.approvals.length,
      waitingForUser: this.waiting,
      errorActive: this.#errorActive,
      errorLabel: this.#errorLabel,
      noticeActive: this.activeNotice !== null,
      noticeLabel,
      busy: this.busy,
      paused: this.paused,
      workPhase: this.#workPhase,
      toolState: this.#toolState,
      toolName: this.#toolName,
      effortActive: (this.effort?.rung ?? 0) > 0,
      outcome: this.#transientOutcome,
      statusLabel: this.status || null,
    };
    return resolvePresence(withOverrides(base, overrides));
  }

  start(): Promise<void> {
    return this.#transport.start();
  }

  request<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    return this.#transport.request<T>(method, params);
  }

  /** Stop, Pause and Resume. A stop shows at once ("Stopping…") until the core says the task
   * ended; a request that fails says so in the chat instead of doing nothing. */
  async control(method: TaskControl): Promise<void> {
    const stop = method === "task.cancel" || method === "agent.stop";
    if (stop) this.stopping = true;
    try {
      await this.request(method);
    } catch (e) {
      if (stop) this.stopping = false;
      this.add({ kind: "error", text: `${CONTROL_NAMES[method]} did not reach SPA`, detail: String((e as Error)?.message ?? e) });
    }
  }

  onEvent(fn: (method: string, params: any) => void): () => void {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  // On (re)connect: snapshot, then follow events (ADR-0013 §3).
  #sync(s: any, chat: any, queued: QueuedEvent[]): void {
    this.model = s.model ?? { state: "unknown", alias: null, detail: "" };
    this.stopped = Boolean(s.agent?.stopped);
    this.paused = s.agent?.state === "paused";
    this.busy = s.agent?.task !== null && s.agent?.task !== undefined;
    this.context = s.agent?.context ?? null;
    this.approvals = s.agent?.pending_approvals ?? [];
    this.waiting = s.agent?.waiting ?? null;
    this.waitingAction = s.agent?.waiting_action ?? "";
    this.steps = Array.isArray(s.agent?.steps)
      ? s.agent.steps.map((st: any, idx: number) => normalizeStep(st, idx + 1))
      : [];
    this.#stepCounter = this.steps.reduce((m, st) => Math.max(m, st.step), 0);
    this.effort = s.agent?.effort ?? null;
    if (typeof s.proactive?.unread_count === "number") {
      this.unreadNotices = s.proactive.unread_count;
    } else if (typeof s.unread_notices === "number") {
      this.unreadNotices = s.unread_notices;
    }
    if (typeof s.watches?.paused === "boolean") this.watchesPaused = s.watches.paused;
    if (typeof s.watches?.active === "boolean") this.watchesActive = s.watches.active;

    this.chatId = chat.id;
    this.chatTitle = chat.title;
    this.chat = replay(chat.events, this.busy);

    this.#errorActive = false;
    this.#errorLabel = null;
    this.#transientOutcome = null;
    this.#toolState = null;
    this.#toolName = null;
    this.#workPhase = this.busy ? (this.paused ? "waiting" : (this.effort?.rung ?? 0) > 0 ? "effort" : "thinking") : null;

    const replayed = new Set(chat.events.map((event: any) => event.params.event_id).filter(Boolean));
    for (const event of queued) {
      const recorded = replayed.has(event.params.event_id);
      if (event.params.seq > s.seq) this.#onEvent(event.method, event.params, !recorded);
      else if (!recorded && event.params.event_id) applyEvent(this.chat, event.method, event.params);
    }
  }

  async #loadChat(): Promise<void> {
    const c = await this.request("chats.current");
    this.chatId = c.id;
    this.chatTitle = c.title;
    this.chat = replay(c.events, this.busy);
  }

  #resetLiveSignals(): void {
    this.#clearSettle();
    this.#workPhase = null;
    this.#toolState = null;
    this.#toolName = null;
    this.#errorActive = false;
    this.#errorLabel = null;
    this.#transientOutcome = null;
    this.effort = null;
  }

  #clearSettle(): void {
    if (this.#settle) {
      clearTimeout(this.#settle);
      this.#settle = null;
    }
  }

  #after(ms: number): void {
    this.#clearSettle();
    this.#settle = setTimeout(() => {
      this.#settle = null;
      if (!this.busy) {
        this.#transientOutcome = null;
        this.#errorActive = false;
        this.#errorLabel = null;
      }
    }, ms);
  }

  #onEvent(method: string, p: any, record = true): void {
    for (const fn of this.#listeners) fn(method, p);
    const enriched =
      method === "tool.started" && this.effort && this.effort.rung > 0 && p?.effort_rung === undefined
        ? { ...p, effort_rung: this.effort.rung }
        : p;
    if (record) applyEvent(this.chat, method, enriched);

    switch (method) {
      case "context.usage":
        this.context = { tokens: p.tokens, window: p.window, point: p.point, estimated: p.estimated };
        break;
      case "model.status":
        this.model = { state: p.state, alias: p.alias, detail: p.detail, cloud: p.cloud, label: p.label };
        if (p.state === "warming" && this.busy) {
          this.#workPhase = "warming";
          this.status = "Warming local model…";
        } else if (this.#workPhase === "warming") {
          // The wait is over (ready, or failed): the step goes on with the model's reply.
          this.#workPhase = this.busy ? "thinking" : null;
          this.status = this.busy ? "Thinking" : "";
        }
        break;
      case "instruction.received":
        this.#clearSettle();
        this.busy = true;
        this.paused = false;
        this.stopping = false;
        this.steps = [];
        this.#stepCounter = 0;
        this.effort = null;
        this.lastOutcome = null;
        this.lastEnd = null;
        this.#transientOutcome = null;
        this.#errorActive = false;
        this.#errorLabel = null;
        this.#toolState = null;
        this.#toolName = null;
        this.#workPhase = "listening";
        this.status = "Listening";
        break;
      case "agent.compacting":
        this.#workPhase = "thinking";
        this.status = SUMMARIZING;
        break;
      case "agent.compacted":
      case "agent.folded":
        if (this.busy && this.status === SUMMARIZING) this.status = "Thinking";
        break;
      case "agent.effort": {
        const rung = Number(p.rung ?? 1);
        const step = Number(p.step ?? Math.max(1, this.#stepCounter));
        this.effort = {
          task_id: p.task_id ?? null,
          step,
          rung,
          reason: p.reason ? String(p.reason) : undefined,
          model_label: p.model_label ?? null,
        };
        if (rung > 0) {
          this.#workPhase = "effort";
          this.status = `Step ${step} · Deep thinking`;
          const active = [...this.steps].reverse().find((st) => st.status === "running");
          if (active) active.effort_rung = Math.max(active.effort_rung ?? 0, rung);
        }
        break;
      }
      case "agent.effort_dropped":
        this.effort = null;
        if (this.busy && this.#workPhase === "effort") {
          this.#workPhase = "thinking";
          this.status = p.step ? `Thinking (step ${p.step})` : "Thinking";
        }
        break;
      case "agent.thinking": {
        this.#errorActive = false;
        this.#errorLabel = null;
        this.#toolState = null;
        this.#toolName = null;
        this.effort = null;
        const step = Number(p.step ?? 1);
        this.#workPhase = "thinking";
        this.status = step > 1 ? `Thinking (step ${step})` : "Thinking";
        break;
      }
      case "tool.started": {
        this.#errorActive = false;
        this.#errorLabel = null;
        this.#workPhase = "tool_use";
        this.#toolState = p.companion_state ?? null;
        this.#toolName = p.tool ?? null;
        this.status = `Using ${p.tool}`;
        const stepNum = typeof p.step === "number" ? p.step : ++this.#stepCounter;
        this.#stepCounter = Math.max(this.#stepCounter, stepNum);
        this.steps = [
          ...this.steps,
          {
            step: stepNum,
            tool: String(p.tool ?? "tool"),
            detail: summarizeArgs(p.arguments),
            status: "running",
            effort_rung:
              typeof p.effort_rung === "number"
                ? p.effort_rung
                : (this.effort?.rung ?? 0) > 0
                  ? this.effort?.rung
                  : undefined,
            started_at: Date.now(),
          },
        ];
        break;
      }
      case "tool.finished":
        this.#finishStep(String(p.tool ?? ""), "ok");
        break;
      case "tool.failed":
        this.#errorActive = true;
        this.#errorLabel = `${p.tool} failed, recovering`;
        this.status = `${p.tool} failed, recovering`;
        this.#finishStep(String(p.tool ?? ""), "failed", p.preview ? String(p.preview) : undefined);
        break;
      case "approval.requested":
        this.approvals = [...this.approvals, p as Approval];
        this.status = "Waiting for your approval";
        break;
      case "approval.resolved":
        this.approvals = this.approvals.filter((a) => a.approval_id !== p.approval_id);
        break;
      case "task.waiting":
        this.waiting = String(p.reason ?? "");
        this.waitingAction = String(p.action ?? "");
        this.#toolState = null;
        this.#toolName = null;
        this.status = "Waiting for you";
        break;
      case "task.continued":
        this.waiting = null;
        this.waitingAction = "";
        this.#workPhase = "thinking";
        this.status = "Thinking";
        break;
      case "task.paused":
        if (!this.busy || this.stopping) break; // late news of a task that ended or is ending
        this.paused = true;
        this.#workPhase = "waiting";
        this.status = "Paused";
        break;
      case "task.resumed":
        if (!this.busy) break;
        this.paused = false;
        this.#workPhase = "thinking";
        this.status = "Thinking";
        break;
      case "task.completed": {
        const outcome = p.outcome === "unsure" || p.outcome === "asked" ? p.outcome : "done";
        this.busy = false;
        this.paused = false;
        this.stopping = false;
        this.waiting = null;
        this.waitingAction = "";
        this.effort = null;
        this.lastOutcome = outcome;
        this.lastEnd = ending(p).end ?? null;
        this.#workPhase = null;
        this.#toolState = null;
        this.#toolName = null;
        this.#errorActive = false;
        this.#errorLabel = null;
        // A question is not a finished task: nothing to celebrate yet (ADR-0066).
        this.#transientOutcome = outcome === "unsure" ? "unsure" : outcome === "asked" ? null : "success";
        this.status = "";
        this.#after(2400);
        break;
      }
      case "task.failed":
        this.busy = false;
        this.paused = false;
        this.stopping = false;
        this.waiting = null;
        this.waitingAction = "";
        this.effort = null;
        this.#workPhase = null;
        this.#toolState = null;
        this.#toolName = null;
        this.lastEnd = ending(p).end ?? null;
        this.#errorActive = true;
        this.#errorLabel = this.lastEnd?.kind === "auth_expired" ? "Sign-in needed" : "That didn't work";
        this.#transientOutcome = "failed";
        this.status = "";
        this.#after(2400);
        break;
      case "task.cancelled":
        this.busy = false;
        this.paused = false;
        this.stopping = false;
        this.status = "";
        this.approvals = [];
        this.waiting = null;
        this.waitingAction = "";
        this.#resetLiveSignals();
        break;
      case "agent.stopped":
        this.stopped = true;
        this.busy = false;
        this.paused = false;
        this.stopping = false;
        this.waiting = null;
        this.waitingAction = "";
        this.#resetLiveSignals();
        break;
      case "agent.resumed":
        this.stopped = false;
        this.#errorActive = false;
        this.#errorLabel = null;
        break;
      case "session.idle":
        this.busy = false;
        this.#workPhase = null;
        this.#toolState = null;
        this.#toolName = null;
        break;
      case "chats.changed":
        this.chatId = p.active;
        this.chatTitle = p.title;
        if (p.reload) this.#loadChat().catch(() => {});
        break;
      case "notice.created":
        if (typeof p.unread_count === "number") this.unreadNotices = p.unread_count;
        else this.unreadNotices += 1;
        if (p.interrupt && p.item && (p.item as { level?: string }).level !== "notice") {
          const item = p.item as ProactiveItem;
          // Keep the most recent occurrence while the panel hides bubbles.
          // Earlier occurrences remain in Inbox and do not flood the desktop on return.
          const sameSource = (n: ProactiveItem) => n.id === item.id ||
            Boolean(item.watch_id && n.watch_id === item.watch_id);
          if (!this.activeNotice || sameSource(this.activeNotice)) {
            if (this.activeNotice?.id !== item.id) this.activeNotice = item;
          } else {
            const slot = this.#waitingNotices.findIndex(sameSource);
            if (slot < 0) this.#waitingNotices.push(item);
            else this.#waitingNotices[slot] = item;
          }
        }
        break;
      case "inbox.changed":
        void this.refreshAttention();
        if (typeof p.unread_count === "number") this.unreadNotices = p.unread_count;
        break;
      case "settings.changed":
      case "watch.proposed":
        void this.refreshAttention();
        break;
      case "watch.status":
        void this.refreshAttention();
        if (p.paused === true || p.paused_reason === "kill_switch") {
          this.#waitingNotices = [];
          this.activeNotice = null;
        } else if (p.watch_id && p.paused_reason !== "completed") {
          const stale = (n: ProactiveItem) => n.watch_id === p.watch_id &&
            (p.status !== "active" || (p.revision !== undefined && n.watch_revision !== p.revision));
          this.#waitingNotices = this.#waitingNotices.filter(n => !stale(n));
          if (this.activeNotice && stale(this.activeNotice)) this.clearActiveNotice();
        }
        if (typeof p.paused === "boolean") this.watchesPaused = p.paused;
        else if (p.paused_reason === "kill_switch") this.watchesPaused = true;
        else if (p.status === "active" || p.status === "running") {
          this.watchesActive = true;
        }
        break;
    }
  }

  #finishStep(tool: string, status: "ok" | "failed", detail?: string): void {
    for (let i = this.steps.length - 1; i >= 0; i--) {
      const st = this.steps[i];
      if (st.tool === tool && st.status === "running") {
        st.status = status;
        st.finished_at = Date.now();
        if (detail && status === "failed") st.detail = detail;
        this.steps = [...this.steps];
        return;
      }
    }
  }

  add(item: Omit<ChatItem, "time">): void {
    this.chat.push({ ...item, time: Date.now() });
  }

  clearActiveNotice(itemId?: string): void {
    if (itemId) this.#waitingNotices = this.#waitingNotices.filter(n => n.id !== itemId);
    if (!itemId || this.activeNotice?.id === itemId) {
      this.activeNotice = this.#waitingNotices.shift() ?? null;
    }
  }

  async setApprovalMode(mode: "manual" | "auto"): Promise<void> {
    await this.request("approvals.set_mode", { mode });
    this.approvalMode = mode;
  }

  /** Start a task. ``attachments`` are images and files; ``selection`` is ephemeral summon text. */
  async submit(
    text: string,
    attachments: AttachmentWire[] = [],
    selection: SelectionAttachment | null = null,
  ): Promise<void> {
    const all: AttachmentWire[] =
      selection && selection.text.trim() ? [...attachments, selection] : attachments;
    try {
      const res = await this.request<any>(
        "instruction.submit",
        all.length ? { text, attachments: all } : { text },
      );
      if (res?.fast_path === "slash") {
        this.add({ kind: "user", text });
        if (res.error) {
          this.add({ kind: "error", text: String(res.error) });
        } else {
          const msg =
            typeof res.result === "string"
              ? res.result
              : res.result?.message || res.result?.status || "Done.";
          this.add({ kind: "info", text: String(msg) });
        }
      }
    } catch (e) {
      const info: AttachmentInfo[] = all.map((a) =>
        a.kind === "image"
          ? { kind: "image", name: a.name }
          : a.kind === "selection"
            ? {
                kind: "selection",
                name: a.app ? `Selected text · ${a.app}` : "Selected text",
                app: a.app,
                title: a.title,
              }
            : { kind: "file", name: a.path.split(/[\\/]/).pop() ?? a.path, path: a.path },
      );
      this.add({ kind: "user", text, ...(info.length ? { attachments: info } : {}) });
      this.add({ kind: "error", text: "Could not send that", detail: explain(String((e as Error).message ?? e)).text });
    }
  }

  respond(a: Approval, answer: "approve" | "reject", scope = "once"): Promise<unknown> {
    return this.request("approval.respond", { approval_id: a.approval_id, answer, scope });
  }

  // ---- Wave 2A / 2B frozen RPC helpers --------------------------------------------------

  patchSettings(patch: Record<string, unknown>): Promise<SettingsPatchResult> {
    return this.request<SettingsPatchResult>("settings.patch", { patch });
  }

  getResources(): Promise<ResourceSnapshot> {
    return this.request<ResourceSnapshot>("runtime.resources");
  }

  warmModel(): Promise<{ state: string }> {
    return this.request<{ state: string }>("model.warm");
  }

  listUndoableTasks(chatId?: string | null, limit?: number): Promise<{ tasks: UndoableTask[] }> {
    const params: Record<string, unknown> = {};
    if (chatId !== undefined) params.chat_id = chatId;
    if (limit !== undefined) params.limit = limit;
    return this.request<{ tasks: UndoableTask[] }>("tasks.undoable", params);
  }

  undoTask(undoKey: string, chatId?: string | null): Promise<UndoResult> {
    const params: Record<string, unknown> = { undo_key: undoKey };
    if (chatId !== undefined && chatId !== null) params.chat_id = chatId;
    return this.request<UndoResult>("task.undo", params);
  }

  async listWatches(): Promise<{ watches: WatchItem[]; proactivity_level: ProactivityLevel; paused: boolean }> {
    const res = await this.request<{
      watches: WatchItem[];
      proactivity_level: ProactivityLevel;
      paused: boolean;
    }>("watches.list");
    this.watchesPaused = Boolean(res.paused);
    this.watchesActive = res.proactivity_level !== "off" &&
      (res.watches ?? []).some((w) => w.enabled && !w.proposed);
    return res;
  }

  async createWatch(params: Record<string, unknown>): Promise<any> {
    const preview = await this.request<{ok: boolean; hint?: string}>("watches.preview", params);
    if (!preview.ok) throw new Error(preview.hint || "Review this automation before saving.");
    return this.request("watches.create", params);
  }

  listMcpWatchTools(): Promise<{ tools: McpWatchTool[] }> {
    return this.request<{ tools: McpWatchTool[] }>("watches.mcp_tools");
  }

  listMcpReadGrants(): Promise<{ grants: McpReadGrant[] }> {
    return this.request<{ grants: McpReadGrant[] }>("watches.mcp_grants");
  }

  grantMcpRead(params: {
    tool: string;
    arguments?: Record<string, unknown>;
    watch_id?: string;
  }): Promise<{ grant: McpReadGrant }> {
    return this.request<{ grant: McpReadGrant }>("watches.grant_mcp_read", params);
  }

  revokeMcpReadGrant(grantId: string): Promise<{ revoked: boolean }> {
    return this.request<{ revoked: boolean }>("watches.revoke_mcp_grant", { grant_id: grantId });
  }

  summarizeNotice(itemId: string): Promise<{ summarized: boolean; summary: string; why?: string }> {
    return this.request<{ summarized: boolean; summary: string; why?: string }>(
      "proactive.summarize",
      { item_id: itemId },
    );
  }

  listAutomations(): Promise<AutomationsSnapshot> {
    return this.request<AutomationsSnapshot>("automations.list");
  }

  saveWatchRoutine(
    watchId: string,
    steps: RoutineStep[],
    version?: number,
  ): Promise<{ watch: WatchItem; rehearsal: RehearsalResult }> {
    return this.request<{ watch: WatchItem; rehearsal: RehearsalResult }>("watches.save_routine", {
      watch_id: watchId,
      expected_version: version,
      steps,
    });
  }

  saveSkillAsRoutine(params: {
    skill: string;
    name?: string;
    kind?: "folder" | "time";
    target: Record<string, unknown>;
    steps: RoutineStep[];
  }): Promise<{ watch: WatchItem; rehearsal: RehearsalResult }> {
    return this.request<{ watch: WatchItem; rehearsal: RehearsalResult }>(
      "skills.save_as_routine",
      params,
    );
  }

  listAskLater(): Promise<{ items: AskLaterItem[] }> {
    return this.request<{ items: AskLaterItem[] }>("proactive.ask_later_list");
  }

  runAskLater(askLaterId: string): Promise<{
    ran: boolean;
    chat_id?: string;
    undo_key?: string | null;
    ok?: boolean;
    why?: string;
    result?: string;
  }> {
    return this.request("proactive.ask_later_run", {
      ask_later_id: askLaterId,
      confirm: true,
    });
  }

  dismissAskLater(askLaterId: string): Promise<{ dismissed: boolean }> {
    return this.request<{ dismissed: boolean }>("proactive.ask_later_dismiss", {
      ask_later_id: askLaterId,
    });
  }

  updateWatch(params: Record<string, unknown>): Promise<any> {
    return this.request("watches.update", params);
  }

  deleteWatch(watchId: string, version?: number): Promise<any> {
    return this.request("watches.delete", { watch_id: watchId, expected_version: version });
  }

  testWatch(params: Record<string, unknown>): Promise<any> {
    return this.request("watches.test", params);
  }

  async setWatchesPaused(paused: boolean): Promise<any> {
    const res = await this.request("watches.set_paused", { paused });
    this.watchesPaused = paused;
    return res;
  }

  async getInbox(opts: { include_read?: boolean; limit?: number; before?: string } = {}): Promise<{
    next_before?: string | null;
    items: ProactiveItem[];
    proposals?: WatchItem[];
    unread_count: number;
  }> {
    const res = await this.request<{
      items: ProactiveItem[];
      proposals?: WatchItem[];
      next_before?: string | null;
      unread_count: number;
    }>("proactive.inbox", opts);
    if (typeof res.unread_count === "number") this.unreadNotices = res.unread_count;
    return res;
  }

  async openNotice(itemId: string): Promise<{ chat_id: string; opened: boolean }> {
    const res = await this.request<{ chat_id: string; opened: boolean }>("proactive.open", { item_id: itemId });
    if (!res.opened) throw new Error("SPA is busy. This update will stay unread until you open it.");
    this.clearActiveNotice(itemId);
    return res;
  }

  async snoozeNotice(itemId: string, minutes = 60): Promise<any> {
    const res = await this.request<{snoozed: boolean}>("proactive.snooze", { item_id: itemId, minutes });
    if (!res.snoozed) throw new Error("This notice can no longer be snoozed. Refresh the Inbox.");
    this.clearActiveNotice(itemId);
    return res;
  }

  async dismissNotice(itemId: string): Promise<any> {
    const res = await this.request("proactive.dismiss", { item_id: itemId });
    this.clearActiveNotice(itemId);
    return res;
  }

  approveWatchProposal(watch: WatchItem, level: "notice" | "suggest"): Promise<{watch: WatchItem}> {
    return this.request("proactive.approve_proposal", {
      watch_id: watch.id, level, review_token: watch.review_token,
      expected_version: watch.version, mcp_binding: watch.mcp_approval?.binding,
      allow_local_task: Boolean(watch.analysis),
    });
  }

  declineWatchProposal(watch: WatchItem): Promise<{declined: boolean}> {
    return this.request("proactive.decline_proposal", {
      watch_id: watch.id, review_token: watch.review_token,
    });
  }

  rehearseWatch(watchId: string): Promise<any> {
    return this.request("proactive.approve_proposal", {
      watch_id: watchId,
      level: "act",
      confirm: false,
    });
  }

  approveWatchAct(
    watchId: string,
    opts: { revision?: number; dry_run_hash?: string } = {},
  ): Promise<any> {
    return this.request("proactive.approve_proposal", {
      watch_id: watchId,
      level: "act",
      confirm: true,
      ...(typeof opts.revision === "number" ? { revision: opts.revision } : {}),
      ...(opts.dry_run_hash ? { dry_run_hash: opts.dry_run_hash } : {}),
    });
  }

  getEgressSummary(): Promise<EgressSummary> {
    return this.request<EgressSummary>("egress.summary");
  }

  listReflexes(): Promise<{ reflexes: ReflexItem[] }> {
    return this.request<{ reflexes: ReflexItem[] }>("reflex.list");
  }

  setReflexEnabled(skill: string, on: boolean): Promise<{ reflex: ReflexItem }> {
    return this.request<{ reflex: ReflexItem }>("reflex.set_enabled", { skill, on });
  }
}

export const core = new CoreClient();
