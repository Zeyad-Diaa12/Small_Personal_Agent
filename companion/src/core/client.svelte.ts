// Connection to the SPA core (ADR-0013): JSON-RPC 2.0 over the local WebSocket.
// The companion only displays what the core reports and sends the user's commands; the
// character's state is derived from real events only (honest companion, ADR-0021).

import { coreConnection } from "../platform/window";
import { explain } from "./errors";
import { applyEvent, replay } from "./transcript";
import type { Anim, Approval, ChatItem, Prop } from "./types";

export type * from "./types";
export { explain } from "./errors";

interface Pending {
  resolve: (v: any) => void;
  reject: (e: Error) => void;
}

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
  status = $state("");
  /** How full the model's memory is (ADR-0037): the last prompt's size, the window, the summary point. */
  context = $state<{ tokens: number; window: number; point: number; estimated: boolean } | null>(null);

  #ws: WebSocket | null = null;
  #id = 1;
  #pending = new Map<number, Pending>();
  #listeners = new Set<(method: string, params: any) => void>();
  #settle: ReturnType<typeof setTimeout> | null = null;
  #retry = 500;
  #starting = false;

  /** Connect once. Safe to call again (a remounted component, a reconnect timer): while a
   * connection is open or being set up, it does nothing, so events are never delivered twice. */
  async start(): Promise<void> {
    if (this.#ws || this.#starting) return;
    this.#starting = true;
    try {
      const conn = await coreConnection();
      await this.#open(conn.port, conn.token, conn.session_id);
      this.#retry = 500;
    } catch (e) {
      this.connected = false;
      this.anim = "sleeping";
      this.error = String(e);
      setTimeout(() => this.start(), this.#retry);
      this.#retry = Math.min(this.#retry * 2, 10_000);
    } finally {
      this.#starting = false;
    }
  }

  #open(port: number, token: string, expectedSession: string): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}`);
      let ready = false;
      let session: string | undefined;
      const queued: { method: string; params: any }[] = [];
      const timer = setTimeout(() => fail(new Error("The SPA core did not respond.")), 12_000);
      const fail = (error: Error) => {
        clearTimeout(timer);
        reject(error);
        ws.close();
      };
      ws.onopen = () =>
        ws.send(JSON.stringify({ jsonrpc: "2.0", id: 0, method: "auth", params: { token } }));
      ws.onmessage = async (msg) => {
        try {
          const data = JSON.parse(String(msg.data));
          if (!session) {
            if (data.id !== 0 || data.result?.schema !== "spa.events/1" || !data.result.session_id) {
              throw new Error("Could not authenticate to the SPA core.");
            }
            session = data.result.session_id;
            if (expectedSession && session !== expectedSession) {
              throw new Error("The SPA core session changed. Reconnecting…");
            }
            this.#ws = ws;
            const state = await this.request("state.get");
            const chat = await this.request("chats.current");
            if (this.#ws !== ws || ws.readyState !== WebSocket.OPEN) return;
            this.#sync(state, chat, queued);
            ready = this.connected = true;
            this.error = "";
            clearTimeout(timer);
            resolve();
          } else if (!data.method) {
            this.#onReply(data);
          } else if (data.params?.session_id === session) {
            if (ready) this.#onEvent(data.method, data.params);
            else queued.push({ method: data.method, params: data.params });
          }
        } catch (e) {
          fail(e instanceof Error ? e : new Error(String(e)));
        }
      };
      ws.onclose = () => {
        clearTimeout(timer);
        if (this.#ws === ws) {
          this.#ws = null;
          this.connected = false;
          for (const pending of this.#pending.values()) pending.reject(new Error("Disconnected."));
          this.#pending.clear();
        }
        if (!ready) reject(new Error("Could not connect to the SPA core."));
        else {
          this.anim = "sleeping";
          setTimeout(() => this.start(), 1000);
        }
      };
    });
  }

  #onReply(data: any): void {
    const p = this.#pending.get(data.id);
    if (!p) return;
    this.#pending.delete(data.id);
    if (data.error) p.reject(new Error(data.error.message));
    else p.resolve(data.result);
  }

  request<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    const ws = this.#ws;
    if (!ws) return Promise.reject(new Error("not connected to the SPA core"));
    const id = this.#id++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.#pending.delete(id);
        reject(new Error("The SPA core did not respond."));
      }, 30_000);
      this.#pending.set(id, {
        resolve: (value) => { clearTimeout(timer); resolve(value); },
        reject: (error) => { clearTimeout(timer); reject(error); },
      });
      try {
        ws.send(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
      } catch (error) {
        this.#pending.get(id)?.reject(new Error(String(error)));
        this.#pending.delete(id);
      }
    });
  }

  onEvent(fn: (method: string, params: any) => void): () => void {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  // On (re)connect: snapshot, then follow events (ADR-0013 §3).
  #sync(s: any, chat: any, queued: { method: string; params: any }[]): void {
    this.model = s.model;
    this.stopped = s.agent.stopped;
    this.paused = s.agent.state === "paused";
    this.busy = s.agent.task !== null;
    this.context = s.agent.context ?? null;
    this.approvals = s.agent.pending_approvals;
    this.waiting = s.agent.waiting ?? null;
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

  /** Show the open chat as the core has it (after connecting, or when another chat opens). */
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
        // SPA's browser (ADR-0040) is drawn with the searching prop: both are the web.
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
        this.anim = "requesting_approval";
        this.prop = null;
        this.status = "Waiting for you";
        break;
      case "task.continued":
        this.waiting = null;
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
        this.anim = "success";
        this.prop = null;
        this.status = "";
        this.#after(2400);
        break;
      case "task.failed":
        this.busy = false;
        this.waiting = null;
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
        this.#idleAnim();
        break;
      case "agent.stopped":
        this.stopped = true;
        this.waiting = null;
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

  /** Send an instruction. The core echoes it as `instruction.received`, which puts it in the
   * transcript (and in the chat's history); only a message that never arrived is added here. */
  /** The user picked an approval mode; the core saves it and reports settings.changed. */
  async setApprovalMode(mode: "manual" | "auto"): Promise<void> {
    await this.request("approvals.set_mode", { mode });
    this.approvalMode = mode;
  }

  async submit(text: string): Promise<void> {
    try {
      await this.request("instruction.submit", { text });
    } catch (e) {
      this.add({ kind: "user", text });
      this.add({ kind: "error", text: "Could not send that", detail: explain(String((e as Error).message ?? e)).text });
    }
  }

  respond(a: Approval, answer: "approve" | "reject", scope = "once"): Promise<unknown> {
    return this.request("approval.respond", { approval_id: a.approval_id, answer, scope });
  }
}

export const core = new CoreClient();
