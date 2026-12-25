// The chat transcript, built from the core's events (ADR-0013). The same function handles
// live events and the stored events of a past chat, so a reopened chat looks exactly as it did.

import { explain } from "./errors";
import { ending, sanitizeToolArgs, summarizeToolCall } from "../features/chat/format";
import type { ChatItem, LearningSuggestion, SkillDraft, TaskReport, UndoResult } from "./types";

/** The reply before a failed or stopped end is the closing note (ADR-0075). Code writes it and
 * names things as the user typed them, so it is shown as typed, not as Markdown. */
function plainNote(chat: ChatItem[]): void {
  const last = chat.at(-1);
  if (last?.kind === "agent" && !last.noticeSource && !last.end) last.plain = true;
}

/** Apply one event to the transcript, in place. Events that show nothing are ignored. */
export function applyEvent(chat: ChatItem[], method: string, p: any, time = Date.now()): void {
  const add = (item: Omit<ChatItem, "time">) => chat.push({ ...item, time });
  switch (method) {
    case "instruction.received":
      add({ kind: "user", text: p.text ?? "", ...(p.attachments?.length ? { attachments: p.attachments } : {}) });
      break;
    case "agent.message":
      if (p.intermediate && !p.notice_source) {
        add({ kind: "thought", text: p.text ?? "" });
      } else {
        add({ kind: "agent", text: p.text, ...(p.notice_source ? { noticeSource: p.notice_source } : {}) });
      }
      break;
    case "tool.started":
      // recall_chat shows as its "Looked back" step (agent.recalled), with what it found; a
      // memory change as its own step with Undo (memory.changed), and a question as SPA's
      // message. A refusal still shows, as a failed step.
      if (p.tool === RECALL_TOOL || p.tool === ASK_TOOL || MEMORY_TOOLS.has(p.tool)) break;
      const safeArgs = sanitizeToolArgs(p.tool, p.arguments);
      add({
        kind: "tool",
        text: p.tool,
        detail: summarizeToolCall(p.tool, p.arguments),
        ...(safeArgs ? { args: safeArgs } : {}),
        ...(typeof p.risk === "string" ? { risk: p.risk } : {}),
        status: "running",
        ...(typeof p.effort_rung === "number" && p.effort_rung > 0 ? { effort_rung: p.effort_rung } : {}),
      });
      break;
    case "agent.effort": {
      const rung = Number(p.rung ?? 0);
      const reason = typeof p.reason === "string" ? p.reason : undefined;
      if (rung > 0) {
        let attached = false;
        for (let i = chat.length - 1; i >= 0; i--) {
          const c = chat[i];
          if (c.kind === "tool" && c.status === "running") {
            c.effort_rung = Math.max(c.effort_rung ?? 0, rung);
            if (reason) c.effort_reason = reason;
            attached = true;
            break;
          }
          if (c.kind === "user" || c.kind === "agent") break;
        }
        if (!attached && rung >= 2 && p.model_label) {
          add({
            kind: "thought",
            text: `Stepped up to ${p.model_label} for harder steps.`,
            effort_rung: rung,
            effort_reason: reason,
          });
        }
      }
      break;
    }
    case "tool.finished":
      finishTool(chat, p.tool, "ok", p.preview, p.duration_ms, time);
      break;
    case "tool.failed":
      if (!finishTool(chat, p.tool, "failed", p.preview, p.duration_ms, time)) {
        add({
          kind: "tool",
          text: p.tool,
          detail: p.preview,
          output: p.preview,
          status: "failed",
          ...(typeof p.duration_ms === "number" ? { duration_ms: p.duration_ms } : {}),
        });
      }
      break;
    case "tool.pictures": {
      // What the step just finished showed the model (ADR-0081): ids only, the core has the rest.
      const step = [...chat].reverse().find((c) => c.kind === "tool" && c.text === p.tool);
      if (step && Array.isArray(p.pictures)) step.pictures = p.pictures.map(String);
      break;
    }
    case "tool.blocked":
      add({ kind: "error", text: `Blocked ${p.tool}`, detail: p.reason });
      break;
    case "approval.resolved":
      if (p.answer === "reject") add({ kind: "info", text: "You rejected the action." });
      break;
    case "task.completed":
      if (typeof p.answer === "string" && p.answer.trim()) {
        add({
          kind: "agent",
          text: p.answer,
          task_id: p.task_id ?? undefined,
          saveable: Boolean(p.saveable),
          outcome: p.outcome === "unsure" || p.outcome === "asked" ? p.outcome : "done",
          ...ending(p),
          // Old chat events can contain model-invented buttons, including a literal "Other".
          ...(p.outcome === "asked" && p.choices_grounded === true && p.choices?.length
            ? { choices: p.choices.map(String) } : {}),
        });
      }
      break;
    case "task.failed": {
      plainNote(chat);
      const why = explain(p.error);
      add({ kind: "error", text: "That didn't work", detail: why.text, raw: why.raw, ...ending(p) });
      break;
    }
    case "task.cancelled":
      plainNote(chat);
      add({ kind: "info", text: "Cancelled.", ...ending(p) });
      break;
    case "agent.stopped":
      add({ kind: "info", text: "SPA is stopped (kill switch). Resume to continue." });
      break;
    case "agent.compacted":
      add({ kind: "summary", text: "Earlier messages summarized to save memory", detail: p.summary });
      break;
    case "agent.folded":
      add({ kind: "info", text: `Folded ${p.steps} earlier ${p.steps === 1 ? "step" : "steps"} to save room` });
      break;
    case "memory.changed":
      if (p.action === "undone") {
        const item = chat.find((c) => c.change_id === p.change_id);
        if (item) item.undone = true;
      } else if ((p.task_id || p.learned) && p.change_id) {
        add({ kind: "memory", text: memoryText(p), detail: p.text || "(cleared)", change_id: p.change_id });
      }
      break;
    case "learning.suggestion":
      add({ kind: "suggestion", text: p.summary ?? "", suggestion: p as LearningSuggestion });
      break;
    case "learning.suggestion_resolved": {
      const item = chat.find((c) => c.suggestion?.id === p.id);
      if (item) item.resolved = p.decision;
      break;
    }
    case "learning.draft_proposed":
      add({ kind: "draft", text: p.name ?? "", draft: p as SkillDraft });
      break;
    case "learning.draft_resolved": {
      const item = chat.find((c) => c.draft?.id === p.id);
      if (item) item.resolved = p.decision;
      break;
    }
    case "task.report":
      // What the task changed, with Undo task (ADR-0045).
      add({ kind: "report", text: "", report: p as TaskReport });
      break;
    case "task.undone": {
      const item = chat.find((c) => c.report?.undo_key === p.undo_key);
      if (item) item.undo = p as UndoResult;
      break;
    }
    case "agent.recalled":
      add({ kind: "recall", text: "Looked back at earlier messages", detail: p.query, excerpts: p.excerpts ?? [] });
      break;
    case "mcp.error":
      add({ kind: "error", text: p.server === "computer" ? "Computer use could not start" : `MCP server ${p.server} failed`, detail: p.detail, ...(p.sign_in ? { signIn: String(p.sign_in) } : {}) });
      break;
  }
}

/** SPA's tool for asking the user a question (ADR-0066). */
const ASK_TOOL = "ask_user";

/** SPA's memory tools (ADR-0036); their changes show through memory.changed. */
export const MEMORY_TOOLS = new Set(["remember", "forget", "set_profile", "set_default_app"]);

function memoryText(p: any): string {
  if (p.action === "episode_saved") return p.kind === "lesson" ? "Learned a lesson" : "Learned a fix";
  if (p.action === "saved") return p.learned ? "Learned preference" : "Saved to memory";
  if (p.action === "default") return "Saved as a default app"; // ADR-0044
  if (p.action === "forgot") return "Forgot";
  return p.text ? `Updated ${p.label}` : `Cleared ${p.label}`;
}

const TASK_END = new Set(["task.completed", "task.failed", "task.cancelled"]);
const RECALL_TOOL = "recall_chat";

/** A stored chat's transcript: its events replayed in order. A tool still "running" belongs to
 * a task that never ended (SPA stopped mid-task) and shows as failed, unless `busy` says the
 * last task is still running now (the window reconnected mid-task): `tool.finished` follows. */
export function replay(events: { method: string; params: any; time: number }[], busy = false): ChatItem[] {
  const chat: ChatItem[] = [];
  let lastStart = 0; // index of the last task's first transcript item
  let lastEnded = false;
  for (const e of events) {
    if (e.method === "instruction.received") {
      lastStart = chat.length;
      lastEnded = false;
    }
    if (TASK_END.has(e.method)) lastEnded = true;
    applyEvent(chat, e.method, e.params, e.time);
  }
  const live = busy && !lastEnded;
  chat.forEach((c, i) => {
    if (c.status === "running" && !(live && i >= lastStart)) c.status = "failed";
  });
  return chat;
}

function finishTool(
  chat: ChatItem[],
  tool: string,
  status: "ok" | "failed",
  preview: string,
  durationMs?: number,
  finishTime?: number,
): boolean {
  for (let i = chat.length - 1; i >= 0; i--) {
    const c = chat[i];
    if (c.kind === "tool" && c.text === tool && c.status === "running") {
      c.status = status;
      if (preview) c.output = preview;
      if (status === "failed" && preview && !c.detail) c.detail = preview;
      if (typeof durationMs === "number" && Number.isFinite(durationMs)) {
        c.duration_ms = durationMs;
      } else if (typeof finishTime === "number" && c.time) {
        c.duration_ms = Math.max(0, finishTime - c.time);
      }
      return true;
    }
  }
  return false;
}

export function summarizeArgs(args: Record<string, unknown> | undefined): string {
  const v = Object.values(args ?? {}).filter((x) => typeof x === "string") as string[];
  const s = v[0] ?? (args ? JSON.stringify(args) : "");
  return s.length > 80 ? `${s.slice(0, 77)}…` : s;
}
