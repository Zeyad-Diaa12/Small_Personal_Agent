// Self-contained tests for what a task that stopped for a service's sign-in offers (ADR-0078 §6),
// from the events the core sends (runnable via `pnpm test` in companion/).

import type { ChatItem } from "../../core/types";

// The transcript builder imports its neighbours without ".ts", which Node does not guess.
const nodeModule = "node:module";
(await import(nodeModule)).register(
  "data:text/javascript,export async function resolve(s, c, next) { try { return await next(s, c); } " +
    "catch (e) { if (s.startsWith('.')) return next(s + '.ts', c); throw e; } }",
);
const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const { replay } = (await load("../../core/transcript.ts")) as typeof import("../../core/transcript");
const { lookUpService, requestBefore, signInLook, withoutSignInRepeats } = (await load(
  "./signInAgain.ts",
)) as typeof import("./signInAgain");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

const hub = { server_id: "s-1", name: "Hub" };
const server = { id: "s-1", name: "Hub", enabled: true, auth: "oauth" };

// The events the core sends for a task whose service needs a new sign-in (ADR-0078 §6).
const events = [
  { method: "instruction.received", params: { task_id: "t1", text: "Post the greeting" }, time: 1 },
  { method: "tool.started", params: { task_id: "t1", tool: "hub__post", arguments: {} }, time: 2 },
  { method: "tool.failed", params: { task_id: "t1", tool: "hub__post", preview: "The sign-in to Hub has ended." }, time: 3 },
  { method: "agent.message", params: { task_id: "t1", text: "SPA stopped before finishing." }, time: 4 },
  {
    method: "task.failed",
    params: { task_id: "t1", error: "The sign-in to Hub has ended.", end: { kind: "auth_expired", why: "The sign-in to Hub has ended.", reconnect: hub } },
    time: 5,
  },
];
const failedLine = { method: "mcp.error", params: { server: "Hub", detail: "sign in from this page to use this server", sign_in: "s-1" }, time: 6 };

// A sign-in is offered for a signed-out service, found by its id.
eq(signInLook(hub, [server], { Hub: { state: "sign_in" } }), "sign_in", "signed out");
eq(signInLook(hub, [server], {}), "sign_in", "not connected yet");
eq(signInLook(hub, [{ ...server, name: "Home" }], { Home: { state: "connected" } }), "signed_in", "renamed");

// It says so instead when the service is signed in again, turned off or removed.
eq(signInLook(hub, [server], { Hub: { state: "connected" } }), "signed_in", "signed in again");
eq(signInLook(hub, [{ ...server, enabled: false }], {}), "off", "turned off");
eq(signInLook(hub, [], {}), "gone", "removed");
eq(signInLook(hub, [{ ...server, id: "s-2" }], {}), "gone", "the same name under another id");

// A service that takes a key has nothing to sign in to, connected or not.
eq(signInLook(hub, [{ ...server, auth: "none" }], { Hub: { state: "connected" } }), "key", "a key");

// Looked up in the core's settings and state.
const asked: string[] = [];
const request = async (method: string) => {
  asked.push(method);
  return method === "settings.get" ? { mcp_servers: [server] } : { mcp: { Hub: { state: "sign_in" } } };
};
eq(await lookUpService(request, hub), "sign_in", "looked up");
eq(asked.sort(), ["settings.get", "state.get"], "from settings and state");

// A saved chat that is opened again keeps what the card needs, and the message of its own task.
const cardIn = (chat: ChatItem[]) => chat.find((c) => c.end?.kind === "auth_expired")!;
const saved = replay(events);
eq(cardIn(saved).end?.reconnect, hub, "the saved card");
eq(requestBefore(saved, cardIn(saved)), "Post the greeting", "its message");
const next = { method: "instruction.received", params: { task_id: "t2", text: "Something else" }, time: 7 };
const longer = replay([...events, next]);
eq(requestBefore(longer, cardIn(longer)), "Post the greeting", "not a later message");

// The service's own "failed" line is not shown next to the card, in either order.
const errors = (chat: ChatItem[]) => chat.filter((c) => c.kind === "error");
for (const order of [[...events, failedLine], [...events.slice(0, 3), failedLine, ...events.slice(3)]]) {
  const shown = errors(withoutSignInRepeats(replay(order)));
  eq(shown.map((c) => c.end?.reconnect), [hub], "the card alone");
}
// It stays where no task stopped for that sign-in.
eq(errors(withoutSignInRepeats(replay([failedLine]))).length, 1, "no card");
const other = { ...failedLine, params: { ...failedLine.params, server: "Other", sign_in: "s-9" } };
eq(errors(withoutSignInRepeats(replay([...events, other]))).length, 2, "another service");

console.log("# signInAgain: all tests passed");
