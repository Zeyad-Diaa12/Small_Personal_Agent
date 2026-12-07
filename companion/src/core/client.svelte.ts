// Reactive projection of the SPA core's state (ADR-0013, ADR-0021).
// Delegates WebSocket/JSON-RPC transport to `transport.ts` and transcript building to
// `transcript.ts`.

import { explain } from "./errors";
import { applyEvent, replay } from "./transcript";
import { RpcTransport, type QueuedEvent } from "./transport";
import type { Anim, Approval, AttachmentInfo, AttachmentWire, ChatItem, Prop } from "./types";

export type * from "./types";
export { explain } from "./errors";

const PROPS = new Set(["searching", "computer_use", "file_management", "mcp_connection"]);

class CoreClient {
  connected = $state(false);
  error = $state("");
  anim = $state<Anim>("sleeping");
  prop = $state<Prop>(null);
  busy = $state(false);
  paused = $state(false);
  stopped = $state(false);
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
        this.anim = "sleeping";
        if (err !== undefined) this.error = err;
      },
    });
  }

  start(): Promise<void> {
    return this.#transport.start();
  }

  request<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    return this.#transport.request<T>(method, params);
  }

  onEvent(fn: (method: string, params: any) => void): () => void {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  // On (re)connect: snapshot, then follow events (ADR-0013 §3).
  #sync(s: any, chat: any, queued: QueuedEvent[]): void {
    this.model = s.model;
    this.stopped = s.agent.stopped;
    this.paused = s.agent.state === "paused";
    this.busy = s.agent.task !== null;
    this.context = s.agent.context ?? null;
    this.approvals = s.agent.pending_approvals;
    this.waiting = s.agent.waiting ?? null;
    this.waitingAction = s.agent.waiting_action ?? "";
    this.chatId = chat.id;
    this.chatTitle = chat.title;
    this.chat = replay(chat.events, this.busy);
    this.#idleAnim();
    if (this.approvals.length || this.waiting) this.anim = "requesting_approval";
    else if (this.paused) this.anim = "waiting";
    else if (this.busy) this.anim = "thinking";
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

  #idleAnim(): void {
    this.prop = null;
    this.anim = this.stopped || this.model.state !== "ready" ? "sleeping" : "idle";
  }

  #after(ms: number): void {
    if (this.#settle) clearTimeout(this.#settle);
    this.#settle = setTimeout(() => {
      this.#settle = null;
      if (!this.busy) this.#idleAnim();
    }, ms);
  }

  #onEvent(method: string, p: any, record = true): void {
    for (const fn of this.#listeners) fn(method, p);
    if (record) applyEvent(this.chat, method, p);
    switch (method) {
      case "context.usage":
        this.context = { tokens: p.tokens, window: p.window, point: p.point, estimated: p.estimated };
        break;
      case "model.status":
        this.model = { state: p.state, alias: p.alias, detail: p.detail, cloud: p.cloud, label: p.label };
        if (!this.busy) this.#idleAnim();
        break;
      case "instruction.received":
        this.busy = true;
        this.paused = false;
        this.anim = "listening";
        this.status = "Listening";
        break;
      case "agent.thinking":
        this.anim = "thinking";
        this.prop = null;
        this.status = p.step > 1 ? `Thinking (step ${p.step})` : "Thinking";
        break;
      case "tool.started":
        this.anim = "tool_use";
        this.prop = p.companion_state === "browsing" ? "searching" : PROPS.has(p.companion_state) ? p.companion_state : null;
        this.status = `Using ${p.tool}`;
        break;
      case "tool.failed":
        this.anim = "error_recovery";
        this.status = `${p.tool} failed, recovering`;
        break;
      case "approval.requested":
        this.approvals.push(p as Approval);
        this.anim = "requesting_approval";
        this.status = "Waiting for your approval";
        break;
      case "approval.resolved":
        this.approvals = this.approvals.filter((a) => a.approval_id !== p.approval_id);
        break;
      case "task.waiting":
        this.waiting = String(p.reason ?? "");
        this.waitingAction = String(p.action ?? "");
        this.anim = "requesting_approval";
        this.prop = null;
        this.status = "Waiting for you";
        break;
      case "task.continued":
        this.waiting = null;
        this.waitingAction = "";
        this.anim = "thinking";
        this.status = "Thinking";
        break;
      case "task.paused":
        this.paused = true;
        this.anim = "waiting";
        this.status = "Paused";
        break;
      case "task.resumed":
        this.paused = false;
        this.anim = "thinking";
        break;
      case "task.completed":
        this.busy = false;
        this.waiting = null;
        this.waitingAction = "";
        this.anim = "success";
        this.prop = null;
        this.status = "";
        this.#after(2400);
        break;
      case "task.failed":
        this.busy = false;
        this.waiting = null;
        this.waitingAction = "";
        this.anim = "error_recovery";
        this.prop = null;
        this.status = "";
        this.#after(2400);
        break;
      case "task.cancelled":
        this.busy = false;
        this.status = "";
        this.approvals = [];
        this.waiting = null;
        this.waitingAction = "";
        this.#idleAnim();
        break;
      case "agent.stopped":
        this.stopped = true;
        this.waiting = null;
        this.waitingAction = "";
        this.anim = "sleeping";
        this.prop = null;
        break;
      case "agent.resumed":
        this.stopped = false;
        this.#idleAnim();
        break;
      case "session.idle":
        this.busy = false;
        if (!this.#settle) this.#idleAnim();
        break;
      case "chats.changed":
        this.chatId = p.active;
        this.chatTitle = p.title;
        if (p.reload) this.#loadChat().catch(() => {});
        break;
    }
  }

  add(item: Omit<ChatItem, "time">): void {
    this.chat.push({ ...item, time: Date.now() });
  }

  async setApprovalMode(mode: "manual" | "auto"): Promise<void> {
    await this.request("approvals.set_mode", { mode });
    this.approvalMode = mode;
  }

  /** Start a task. ``attachments`` are images and files from the chat box (ADR-0049). */
  async submit(text: string, attachments: AttachmentWire[] = []): Promise<void> {
    try {
      await this.request("instruction.submit", attachments.length ? { text, attachments } : { text });
    } catch (e) {
      const info: AttachmentInfo[] = attachments.map((a) =>
        a.kind === "image" ? { kind: "image", name: a.name } : { kind: "file", name: a.path.split(/[\\/]/).pop() ?? a.path, path: a.path },
      );
      this.add({ kind: "user", text, ...(info.length ? { attachments: info } : {}) });
      this.add({ kind: "error", text: "Could not send that", detail: explain(String((e as Error).message ?? e)).text });
    }
  }

  respond(a: Approval, answer: "approve" | "reject", scope = "once"): Promise<unknown> {
    return this.request("approval.respond", { approval_id: a.approval_id, answer, scope });
  }
}

export const core = new CoreClient();
