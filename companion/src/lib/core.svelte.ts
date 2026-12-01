// Connection to the SPA core (ADR-0013): JSON-RPC 2.0 over the local WebSocket.
// The companion only displays what the core reports and sends the user's commands; the
// character's state is derived from real events only (honest companion, ADR-0021).

import { invoke } from "@tauri-apps/api/core";

export type Anim =
  | "idle" | "listening" | "thinking" | "planning" | "tool_use" | "waiting"
  | "requesting_approval" | "error_recovery" | "success" | "sleeping"
  // the companion's own sleep scene (real idleness, ADR-0021 note), never agent work:
  | "walk" | "bed";
// Reactions answer the user's own mouse input (and waking from sleep), never agent work.
export type Reaction = "poked" | "giggle" | "petted" | "dizzy" | "wave" | "held" | "land" | "yawn";
export type Prop = "searching" | "computer_use" | "file_management" | "mcp_connection" | null;

export interface Approval {
  approval_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  risk: string;
  reason: string;
  scopes: string[];
  data_egress?: string | null;
  description?: string;
}

export interface ChatItem {
  kind: "user" | "agent" | "tool" | "error" | "info";
  text: string;
  detail?: string;
  raw?: string; // technical text behind a "Details" fold
  status?: "running" | "ok" | "failed";
  time: number;
}

export interface CompanionPrefs {
  sleep_after_minutes: number;
  sleep_corner: "bottom-right" | "bottom-left" | "top-right" | "top-left" | "stay";
  scale: 2 | 3;
}

/** A plain sentence for an error, and the raw text when it differs. */
export function explain(error: string): { text: string; raw?: string } {
  const e = String(error ?? "");
  if (/exceed_context_size|context size|context \(/i.test(e) && /HTTP|"error"/.test(e))
    return { text: "That was more text than the model can hold at once. Try a smaller file, or start a new chat.", raw: e };
  if (/Cannot reach model server|Connection refused|timed out/i.test(e))
    return { text: "The model is not answering. It may still be loading, or it stopped.", raw: e };
  if (/^HTTP \d+ from model server/.test(e)) return { text: "The model returned an error.", raw: e };
  return { text: e };
}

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
  model = $state<{ state: string; alias: string | null; detail: string }>({
    state: "unknown", alias: null, detail: "",
  });
  chat = $state<ChatItem[]>([]);
  approvals = $state<Approval[]>([]);
  status = $state("");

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
      const conn = await invoke<{ port: number; token: string }>("core_connection");
      await this.#open(conn.port, conn.token);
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

  #open(port: number, token: string): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}`);
      let authed = false;
      ws.onopen = () =>
        ws.send(JSON.stringify({ jsonrpc: "2.0", id: 0, method: "auth", params: { token } }));
      ws.onmessage = async (msg) => {
        const data = JSON.parse(String(msg.data));
        if (!authed) {
          if (data.id === 0 && data.result) {
            authed = true;
            this.#ws = ws;
            this.connected = true;
            this.error = "";
            await this.#sync();
            resolve();
          } else reject(new Error("authentication failed"));
          return;
        }
        if (data.method) this.#onEvent(data.method, data.params ?? {});
        else this.#onReply(data);
      };
      ws.onclose = () => {
        const was = this.#ws === ws;
        this.#ws = null;
        this.connected = false;
        for (const p of this.#pending.values()) p.reject(new Error("disconnected"));
        this.#pending.clear();
        if (!authed) reject(new Error("could not connect to the SPA core"));
        else if (was) {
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
    ws.send(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
    return new Promise((resolve, reject) => this.#pending.set(id, { resolve, reject }));
  }

  onEvent(fn: (method: string, params: any) => void): () => void {
    this.#listeners.add(fn);
    return () => this.#listeners.delete(fn);
  }

  // On (re)connect: snapshot, then follow events (ADR-0013 §3).
  async #sync(): Promise<void> {
    const s = await this.request("state.get");
    this.model = s.model;
    this.stopped = s.agent.stopped;
    this.busy = s.agent.task !== null;
    this.approvals = s.agent.pending_approvals;
    this.#idleAnim();
    if (this.approvals.length) this.anim = "requesting_approval";
    else if (this.busy) this.anim = "thinking";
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

  #onEvent(method: string, p: any): void {
    for (const fn of this.#listeners) fn(method, p);
    switch (method) {
      case "model.status":
        this.model = { state: p.state, alias: p.alias, detail: p.detail };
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
      case "agent.message":
        this.add({ kind: "agent", text: p.text });
        break;
      case "tool.started":
        this.anim = "tool_use";
        this.prop = PROPS.has(p.companion_state) ? p.companion_state : null;
        this.status = `Using ${p.tool}`;
        this.add({ kind: "tool", text: p.tool, detail: summarize(p.arguments), status: "running" });
        break;
      case "tool.finished":
        this.#finishTool(p.tool, "ok", p.preview);
        break;
      case "tool.failed":
        this.anim = "error_recovery";
        this.status = `${p.tool} failed, recovering`;
        if (!this.#finishTool(p.tool, "failed", p.preview))
          this.add({ kind: "tool", text: p.tool, detail: p.preview, status: "failed" });
        break;
      case "tool.blocked":
        this.add({ kind: "error", text: `Blocked ${p.tool}`, detail: p.reason });
        break;
      case "approval.requested":
        this.approvals.push(p as Approval);
        this.anim = "requesting_approval";
        this.status = "Waiting for your approval";
        break;
      case "approval.resolved":
        this.approvals = this.approvals.filter((a) => a.approval_id !== p.approval_id);
        if (p.answer === "reject") this.add({ kind: "info", text: "You rejected the action." });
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
        this.anim = "success";
        this.prop = null;
        this.status = "";
        this.add({ kind: "agent", text: p.answer });
        this.#after(2400);
        break;
      case "task.failed":
        this.busy = false;
        this.anim = "error_recovery";
        this.prop = null;
        this.status = "";
        {
          const why = explain(p.error);
          this.add({ kind: "error", text: "That didn't work", detail: why.text, raw: why.raw });
        }
        this.#after(2400);
        break;
      case "task.cancelled":
        this.busy = false;
        this.status = "";
        this.approvals = [];
        this.add({ kind: "info", text: "Cancelled." });
        this.#idleAnim();
        break;
      case "agent.stopped":
        this.stopped = true;
        this.anim = "sleeping";
        this.prop = null;
        this.add({ kind: "info", text: "SPA is stopped (kill switch). Resume to continue." });
        break;
      case "agent.resumed":
        this.stopped = false;
        this.#idleAnim();
        break;
      case "session.idle":
        this.busy = false;
        if (!this.#settle) this.#idleAnim();
        break;
      case "mcp.error":
        this.add({ kind: "error", text: `MCP server ${p.server} failed`, detail: p.detail });
        break;
    }
  }

  add(item: Omit<ChatItem, "time">): void {
    this.chat.push({ ...item, time: Date.now() });
  }

  #finishTool(tool: string, status: "ok" | "failed", preview: string): boolean {
    for (let i = this.chat.length - 1; i >= 0; i--) {
      const c = this.chat[i];
      if (c.kind === "tool" && c.text === tool && c.status === "running") {
        c.status = status;
        if (status === "failed") c.detail = preview;
        return true;
      }
    }
    return false;
  }

  async submit(text: string): Promise<void> {
    this.add({ kind: "user", text });
    try {
      await this.request("instruction.submit", { text });
    } catch (e) {
      this.add({ kind: "error", text: "Could not send that", detail: explain(String((e as Error).message ?? e)).text });
    }
  }

  respond(a: Approval, answer: "approve" | "reject", scope = "once"): Promise<unknown> {
    return this.request("approval.respond", { approval_id: a.approval_id, answer, scope });
  }
}

export const core = new CoreClient();

function summarize(args: Record<string, unknown>): string {
  const v = Object.values(args ?? {}).filter((x) => typeof x === "string") as string[];
  const s = v[0] ?? JSON.stringify(args);
  return s.length > 80 ? `${s.slice(0, 77)}…` : s;
}
