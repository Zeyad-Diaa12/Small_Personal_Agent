// The chat transcript, built from the core's events (ADR-0013). The same function handles
// live events and the stored events of a past chat, so a reopened chat looks exactly as it did.

import { explain } from "./errors";
import type { ChatItem } from "./types";

/** Apply one event to the transcript, in place. Events that show nothing are ignored. */
export function applyEvent(chat: ChatItem[], method: string, p: any, time = Date.now()): void {
  const add = (item: Omit<ChatItem, "time">) => chat.push({ ...item, time });
  switch (method) {
    case "instruction.received":
      add({ kind: "user", text: p.text });
      break;
    case "agent.message":
      add({ kind: "agent", text: p.text });
      break;
    case "tool.started":
      add({ kind: "tool", text: p.tool, detail: summarize(p.arguments), status: "running" });
      break;
    case "tool.finished":
      finishTool(chat, p.tool, "ok", p.preview);
      break;
    case "tool.failed":
      if (!finishTool(chat, p.tool, "failed", p.preview)) add({ kind: "tool", text: p.tool, detail: p.preview, status: "failed" });
      break;
    case "tool.blocked":
      add({ kind: "error", text: `Blocked ${p.tool}`, detail: p.reason });
      break;
    case "approval.resolved":
      if (p.answer === "reject") add({ kind: "info", text: "You rejected the action." });
      break;
    case "task.completed":
      add({ kind: "agent", text: p.answer });
      break;
    case "task.failed": {
      const why = explain(p.error);
      add({ kind: "error", text: "That didn't work", detail: why.text, raw: why.raw });
      break;
    }
    case "task.cancelled":
      add({ kind: "info", text: "Cancelled." });
      break;
    case "agent.stopped":
      add({ kind: "info", text: "SPA is stopped (kill switch). Resume to continue." });
      break;
    case "mcp.error":
      add({ kind: "error", text: p.server === "computer" ? "Computer use could not start" : `MCP server ${p.server} failed`, detail: p.detail });
      break;
  }
}

/** A stored chat's transcript: its events replayed in order. A tool still "running" in a
 * stored chat never finished (SPA stopped mid-task), so it shows as failed. */
export function replay(events: { method: string; params: any; time: number }[]): ChatItem[] {
  const chat: ChatItem[] = [];
  for (const e of events) applyEvent(chat, e.method, e.params, e.time);
  for (const c of chat) if (c.status === "running") c.status = "failed";
  return chat;
}

function finishTool(chat: ChatItem[], tool: string, status: "ok" | "failed", preview: string): boolean {
  for (let i = chat.length - 1; i >= 0; i--) {
    const c = chat[i];
    if (c.kind === "tool" && c.text === tool && c.status === "running") {
      c.status = status;
      if (status === "failed") c.detail = preview;
      return true;
    }
  }
  return false;
}

function summarize(args: Record<string, unknown>): string {
  const v = Object.values(args ?? {}).filter((x) => typeof x === "string") as string[];
  const s = v[0] ?? JSON.stringify(args);
  return s.length > 80 ? `${s.slice(0, 77)}…` : s;
}
