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
const { requestBefore, signInLook, watchService, withoutSignInRepeats } = (await load(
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

/** A core that holds what settings.get and state.get answer, and sends events. */
function fakeCore() {
  const listeners = new Set<(method: string, params: any) => void>();
  const tick = () => new Promise((done) => setTimeout(done, 0));
  const core = {
    servers: [server] as (typeof server)[],
    mcp: { Hub: { state: "sign_in" } } as Record<string, { state: string }>,
    request: async (method: string) => {
      const answer = method === "settings.get" ? { mcp_servers: core.servers } : { mcp: core.mcp };
      await tick();
      return answer;
    },
    onEvent: (fn: (method: string, params: any) => void) => {
      listeners.add(fn);
      return () => void listeners.delete(fn);
    },
    send: (method: string, params: any = {}) => listeners.forEach((fn) => fn(method, params)),
    async emit(method: string, params: any = {}) {
      core.send(method, params);
      await tick();
      await tick();
    },
  };
  return core;
}
const done = { server_id: "s-1", state: "done" };

// The core's own order after a sign-in: "done", then an empty state while it connects again,
// then connected. "Signed in" holds all the way.
const core = fakeCore();
let seen = "";
const watching = watchService(hub, core, (view) => (seen = view.look));
await watching.read();
eq(seen, "sign_in", "looked up");
await core.emit("mcp.sign_in", { ...done, server_id: "s-2" });
eq(seen, "sign_in", "another service's sign-in");
await core.emit("mcp.sign_in", done);
eq(seen, "signed_in", "done, the state not yet changed");
core.mcp = {};
await core.emit("mcp.tools_changed");
eq(seen, "signed_in", "connecting again");
core.mcp = { Hub: { state: "connected" } };
await core.emit("mcp.connected");
eq(seen, "signed_in", "connected");

// It is taken back when the core says the sign-in ended again, or the service is off or gone.
core.mcp = { Hub: { state: "sign_in" } };
await core.emit("mcp.error", { sign_in: "s-1" });
eq(seen, "sign_in", "ended again");
core.mcp = {};
await core.emit("mcp.tools_changed");
eq(seen, "sign_in", "and stays so while connecting");
await core.emit("mcp.sign_in", done);
core.servers = [{ ...server, enabled: false }];
await core.emit("settings.changed");
eq(seen, "off", "turned off after signing in");
core.servers = [];
await core.emit("settings.changed");
eq(seen, "gone", "removed after signing in");

// An answer asked for before the sign-in finished, arriving after it, changes nothing.
core.servers = [server];
core.mcp = { Hub: { state: "sign_in" } };
core.send("settings.changed");
await core.emit("mcp.sign_in", done);
eq(seen, "signed_in", "a late answer");
watching.stop();
core.servers = [];
await core.emit("settings.changed");
eq(seen, "signed_in", "stopped");

// Signed in before the card was there (while the closing note was saved): connected says so.
const early = fakeCore();
early.mcp = {};
let late = "";
await watchService(hub, early, (view) => (late = view.look)).read();
eq(late, "sign_in", "not connected yet");
early.mcp = { Hub: { state: "connected" } };
await early.emit("mcp.connected");
eq(late, "signed_in", "connected");

// A service account signs in without a browser.
const robot = fakeCore();
robot.servers = [{ ...server, auth: "service" }];
eq((await watchService(hub, robot, () => {}).read())?.browser, false, "service account");
eq((await watchService(hub, fakeCore(), () => {}).read())?.browser, true, "browser sign-in");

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

// The closing note is written by code and names things as the user typed them, so it is shown as
// typed: a name that looks like a link or like bold never becomes one.
const linked = "Hub **one** [open](https://example.org/x)";
const note = `SPA stopped before finishing. The sign-in to ${linked} has ended.`;
const named = events.map((e) => (e.method === "agent.message" ? { ...e, params: { ...e.params, text: note } } : e));
const replies = (chat: ChatItem[]) => chat.filter((c) => c.kind === "agent").map((c) => [c.text, c.plain ?? false]);
eq(replies(replay(named)), [[note, true]], "the note, as typed");
const stopped = [...named.slice(0, 4), { method: "task.cancelled", params: { task_id: "t1" }, time: 5 }];
eq(replies(replay(stopped)), [[note, true]], "of a stopped task too");
const answered = { method: "task.completed", params: { task_id: "t0", answer: "**Two** rows." }, time: 0 };
const failedLater = [answered, events[0], events[4]];
eq(replies(replay(failedLater)), [["**Two** rows.", false]], "an earlier answer keeps its Markdown");

console.log("# signInAgain: all tests passed");
