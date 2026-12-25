// Self-contained tests for MCP Services page logic and sign-in mode registry.
// Runnable via `pnpm test` in companion/.

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  entryConnectId,
  entryDetail,
  entryState,
  entryToolCount,
  filterCatalog,
  filterTools,
  findServerRowForEvent,
  hostOf,
  isLoopbackHost,
  needsRemoteConfirm,
  applyConnectReply,
  applySignInEvent,
  createCoalescedLoader,
  createDebouncedAction,
  remoteHostOf,
  serverMode,
  serverStatus,
  splitCatalogForDisplay,
  syncRegistryResults,
  toolParams,
  toolsForServer,
  urlProblem,
} = (await load("./mcpLogic.ts")) as typeof import("./mcpLogic");
const { activeManualAuth, MANUAL_AUTH_OPTIONS } = (await load(
  "./authModes.ts",
)) as typeof import("./authModes");
const { canStartSignIn } = (await load("./ownApp.ts")) as typeof import("./ownApp");
const { authModeLabel, normalizeUrl, toolCountLabel } = (await load(
  "../mcpMarketplace.ts",
)) as typeof import("../mcpMarketplace");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

// Address and host checks
eq(hostOf("https://Example.ORG:8443/mcp"), "example.org", "hostOf lowercases and strips port");
eq(hostOf("http://[::1]:3000/mcp"), "::1", "hostOf strips IPv6 brackets");
eq(hostOf("not a url"), "", "hostOf rejects invalid URL");

eq(isLoopbackHost("localhost"), true, "localhost is loopback");
eq(isLoopbackHost("app.localhost"), true, "subdomain localhost is loopback");
eq(isLoopbackHost("127.0.0.1"), true, "127.0.0.1 is loopback");
eq(isLoopbackHost("::1"), true, "::1 is loopback");
eq(isLoopbackHost("example.org"), false, "remote domain is not loopback");

eq(remoteHostOf({ url: "https://api.example.org/mcp", command: "" }), "api.example.org", "remote host");
eq(remoteHostOf({ url: "http://127.0.0.1:8080/mcp", command: "" }), "", "loopback is not remote");
eq(remoteHostOf({ url: "https://api.example.org/mcp", command: "npx" }), "", "program is not remote");

eq(serverMode({ url: "https://api.example.org/mcp", command: "" }), "url", "url mode");
eq(serverMode({ url: "", command: "npx" }), "program", "program mode");
eq(serverMode({ url: "", command: "npx" }, "url"), "url", "mode override wins");

eq(urlProblem({ url: "", command: "" }), "", "empty url has no problem");
eq(urlProblem({ url: "ftp://example.org/mcp", command: "" }), "Use an http:// or https:// address.", "non-http rejected");
eq(
  urlProblem({ url: "http://api.example.org/mcp", command: "" }),
  "api.example.org is not this computer, so its address must start with https://.",
  "remote http rejected",
);
eq(urlProblem({ url: "http://127.0.0.1:4000/mcp", command: "" }), "", "local http allowed");
eq(urlProblem({ url: "https://api.example.org/mcp", command: "" }), "", "remote https allowed");

// Remote confirmation rules
eq(needsRemoteConfirm({ url: "https://api.example.org/mcp" }, undefined, undefined), true, "new remote needs ok");
eq(
  needsRemoteConfirm(
    { url: "https://api.example.org/mcp" },
    { enabled: true, url: "https://api.example.org/mcp" },
    undefined,
  ),
  false,
  "already enabled remote does not re-ask",
);
eq(needsRemoteConfirm({ url: "https://api.example.org/mcp" }, undefined, "api.example.org"), false, "acknowledged remote ok");
eq(needsRemoteConfirm({ url: "http://127.0.0.1:4000/mcp" }, undefined, undefined), false, "local needs no ok");

// Server status chips
eq(serverStatus({ id: "1", name: "a", enabled: true }, undefined, false, toolCountLabel), {
  label: "not saved yet",
  tone: "warn",
}, "unsaved status");
eq(serverStatus({ id: "1", name: "a", enabled: false }, undefined, true, toolCountLabel), {
  label: "off",
  tone: "",
}, "off status");
eq(
  serverStatus({ id: "1", name: "a", enabled: true }, { state: "connected", tools: 3 }, true, toolCountLabel),
  { label: "3 tools", tone: "ok" },
  "connected tools status",
);
eq(
  serverStatus({ id: "1", name: "a", enabled: true }, { state: "sign_in", tools: 0 }, true, toolCountLabel),
  { label: "sign in needed", tone: "warn" },
  "sign_in status",
);
eq(
  serverStatus({ id: "1", name: "a", enabled: true }, { state: "error", tools: 0 }, true, toolCountLabel),
  { label: "error", tone: "bad" },
  "error status",
);
eq(serverStatus({ id: "1", name: "a", enabled: true }, undefined, true, toolCountLabel), {
  label: "not started",
  tone: "",
}, "not started status");

// Catalog filtering and split
const baseEntry = {
  category: "notes",
  description: "Read notes",
  url: "https://notes.example.org/mcp",
  host: "notes.example.org",
  source_url: "https://notes.example.org/docs",
  verified_at: "2026-12-01",
  unverified: false,
  source: "bundled",
  server_id: null,
  server_name: null,
  enabled: false,
  signed_in: false,
  connect_id: null,
  state: "available" as const,
  tool_count: 0,
  detail: "",
};
const entries = [
  { ...baseEntry, id: "a", name: "Calendar", description: "Sync notes and events", auth_mode: "oauth" as const },
  { ...baseEntry, id: "b", name: "Notes App", description: "Manage items", auth_mode: "api_key" as const },
  { ...baseEntry, id: "c", name: "Legacy Notes", description: "Old", auth_mode: "unsupported" as const },
  { ...baseEntry, id: "d", name: "Mail App", category: "communication", description: "Read mail", url: "https://mail.example.org/mcp", host: "mail.example.org", auth_mode: "own_app" as const },
];
const filteredNotes = filterCatalog(entries, "notes", "all", authModeLabel);
eq(filteredNotes.map((e) => e.id), ["b", "c", "a"], "name matches sort before description matches");
eq(splitCatalogForDisplay(entries, "").shown.map((e) => e.id), ["a", "b", "d"], "browse shows own_app and hides unsupported");
eq(splitCatalogForDisplay(entries, "").unsupported.map((e) => e.id), ["c"], "browse groups unsupported");
eq(splitCatalogForDisplay(entries, "notes").shown.map((e) => e.id), ["a", "b", "c", "d"], "search shows all");
eq(splitCatalogForDisplay(entries, "notes").unsupported.length, 0, "search clears unsupported bucket");

// Live entry state / tools / detail / connect id
const configured = { ...entries[0], server_id: "s1", server_name: "Cal", enabled: true };
eq(
  entryState(configured, { "https://notes.example.org/mcp": { state: "waiting", connect_id: "c1" } }, {}, normalizeUrl),
  "waiting",
  "live waiting wins",
);
eq(
  entryState(configured, { "https://notes.example.org/mcp": { state: "failed", detail: "boom" } }, {}, normalizeUrl),
  "error",
  "live failed maps to error",
);
eq(entryState(configured, {}, { Cal: { state: "connected", tools: 4 } }, normalizeUrl), "connected", "core connected");
eq(entryState({ ...configured, enabled: false }, {}, { Cal: { state: "connected" } }, normalizeUrl), "off", "disabled is off");
eq(entryToolCount(configured, { Cal: { tools: 4 } }), 4, "core tool count wins");
eq(
  entryDetail(configured, { "https://notes.example.org/mcp": { state: "failed", detail: "bad key" } }, {}, normalizeUrl),
  "bad key",
  "live failure detail",
);
eq(entryDetail(configured, {}, { Cal: { state: "error", detail: "timeout" } }, normalizeUrl), "timeout", "core error detail");
eq(
  entryConnectId(configured, { "https://notes.example.org/mcp": { state: "waiting", connect_id: "c9" } }, normalizeUrl),
  "c9",
  "live connect id wins",
);

// Registry sync
const synced = syncRegistryResults(
  [{ ...entries[0], id: "r1", source: "registry", unverified: true }],
  [{ id: "srv-1", name: "My Notes", url: "https://notes.example.org/mcp/", command: "", enabled: true }],
  { "My Notes": { state: "connected", tools: 2, detail: "" } },
  normalizeUrl,
);
eq(synced[0].server_id, "srv-1", "registry sync maps server_id");
eq(synced[0].state, "connected", "registry sync maps state");
eq(synced[0].tool_count, 2, "registry sync maps tool_count");

// Tool sorting, filtering, and schema params
const tools = [
  { name: "z_tool", remote_name: "z_tool", description: "Last", spa: { source: "S1" } },
  {
    name: "a_tool",
    remote_name: "a_tool",
    description: "Find records",
    spa: { source: "S1" },
    inputSchema: {
      properties: {
        q: { type: "string", description: "Search text" },
        limit: { type: ["integer", "null"] },
        filter: { anyOf: [{ type: "string" }, { type: "number" }] },
      },
      required: ["q"],
    },
  },
  { name: "other", remote_name: "other", description: "Elsewhere", spa: { source: "S2" } },
];
const s1Tools = toolsForServer(tools, "S1");
eq(s1Tools.map((t) => t.name), ["a_tool", "z_tool"], "toolsForServer filters and sorts");
eq(filterTools(s1Tools, "find").map((t) => t.name), ["a_tool"], "filterTools matches description");
eq(toolParams(s1Tools[0]), [
  { name: "q", type: "string", required: true, description: "Search text" },
  { name: "limit", type: "integer|null", required: false, description: "" },
  { name: "filter", type: "string|number", required: false, description: "" },
], "toolParams reads types and required");

// Manual auth mode descriptors
eq(MANUAL_AUTH_OPTIONS.map((o) => o.id), ["none", "oauth", "own_app", "service"], "manual auth options");
eq(
  MANUAL_AUTH_OPTIONS.find((o) => o.id === "service")?.description,
  "For company servers without a person who signs in.",
  "service account explanation",
);
eq(activeManualAuth("oauth"), "oauth", "oauth stays oauth");
eq(activeManualAuth("own_app"), "own_app", "own_app stays own_app");
eq(activeManualAuth("service"), "service", "service stays service");
eq(activeManualAuth("none"), "none", "none stays none");
eq(activeManualAuth(undefined), "none", "undefined maps to none");
eq(canStartSignIn({ auth: "oauth", url: "https://a.example.org/mcp" }, undefined), false, "unsaved cannot sign in");
eq(
  canStartSignIn(
    { auth: "oauth", url: "https://a.example.org/mcp" },
    { auth: "oauth", url: "https://b.example.org/mcp" },
  ),
  false,
  "changed URL cannot sign in",
);
eq(
  canStartSignIn(
    { auth: "oauth", url: "https://a.example.org/mcp" },
    { auth: "oauth", url: "https://a.example.org/mcp" },
  ),
  true,
  "saved matching oauth can sign in",
);
const ownSaved = {
  auth: "own_app",
  url: "https://a.example.org/mcp",
  client_id: "cid-1",
  issuer: "https://auth.example.org",
  redirect_host: "127.0.0.1",
  scopes: ["read:a"],
};
eq(canStartSignIn(ownSaved, ownSaved), true, "saved matching own_app can sign in");
eq(canStartSignIn({ ...ownSaved, client_id: "cid-2" }, ownSaved), false, "changed client_id must save first");
eq(canStartSignIn({ ...ownSaved, scopes: ["read:a", "write:a"] }, ownSaved), false, "changed scopes must save first");
eq(canStartSignIn({ ...ownSaved, issuer: "https://other.example.org" }, ownSaved), false, "changed issuer must save first");
eq(canStartSignIn({ ...ownSaved, client_id: "" }, { ...ownSaved, client_id: "" }), false, "empty client_id cannot sign in");

// Row-id keyed sign-in tracking when core renames server ("Docs" -> "Docs 2") or event beats RPC reply
const draftRows = [
  { id: "row-draft-1", name: "Docs", url: "https://docs.example.org/mcp", command: "" },
  { id: "row-other", name: "Other", url: "https://other.example.org/mcp", command: "" },
];
let states: Record<string, { state: string; detail?: string; connect_id?: string }> = {};
states = applySignInEvent(states, "row-draft-1", { state: "waiting", connect_id: "cid-42" });
eq(
  findServerRowForEvent(
    draftRows,
    states,
    { connect_id: "cid-42", name: "Docs 2", url: "https://docs.example.org/mcp" },
    normalizeUrl,
  ),
  "row-draft-1",
  "finds row by connect_id even when core renamed Docs -> Docs 2",
);
eq(
  findServerRowForEvent(
    draftRows,
    {},
    { name: "Docs 2", url: "https://docs.example.org/mcp/" },
    normalizeUrl,
  ),
  "row-draft-1",
  "finds row by normalized url when event beats RPC reply",
);
eq(
  findServerRowForEvent(
    [{ id: "s-real", name: "Docs 2", url: "https://docs.example.org/mcp", command: "" }],
    {},
    { server_id: "s-real", name: "Docs 2" },
    normalizeUrl,
  ),
  "s-real",
  "finds mcp.sign_in row by server_id",
);
states = applySignInEvent(states, "row-draft-1", { state: "failed", detail: "bad secret", connect_id: "cid-42" });
eq(states["row-draft-1"], { state: "failed", detail: "bad secret", connect_id: "cid-42" }, "failed lands on row id");
states = applySignInEvent(states, "row-draft-1", { state: "cancelled", connect_id: "cid-42" });
eq("row-draft-1" in states, false, "cancelled clears row id");
states = applySignInEvent(states, "row-draft-1", { state: "done", connect_id: "cid-42" });
eq("row-draft-1" in states, false, "done clears row id");

// Event arriving before RPC reply must NOT be overwritten back to waiting
let raceStates: Record<string, { state: string; detail?: string; connect_id?: string }> = {
  "row-draft-1": { state: "waiting" },
};
raceStates = applySignInEvent(raceStates, "row-draft-1", { state: "failed", detail: "port busy", connect_id: "cid-99" });
raceStates = applyConnectReply(raceStates, "row-draft-1", "waiting", "cid-99");
eq(raceStates["row-draft-1"], { state: "failed", detail: "port busy", connect_id: "cid-99" }, "late RPC reply does not overwrite failed");

// Coalesced loader: many concurrent calls collapse into at most 2 runs; last wish never lost; errors never block
let runs = 0;
let releaseFirst!: () => void;
let firstStarted!: () => void;
const waitFirst = new Promise<void>((r) => (firstStarted = r));
const coalesced = createCoalescedLoader(async () => {
  runs += 1;
  if (runs === 1) {
    firstStarted();
    await new Promise<void>((r) => (releaseFirst = r));
  }
  if (runs === 2) {
    throw new Error("boom");
  }
});
const p1 = coalesced();
await waitFirst;
const p2 = coalesced();
const p3 = coalesced();
const p4 = coalesced();
releaseFirst();
await Promise.allSettled([p1, p2, p3, p4]);
eq(runs, 2, "4 concurrent wishes run at most 2 times (in-flight + 1 trailing)");
// Error on run 2 must not block run 3
await coalesced();
eq(runs, 3, "loader keeps working after an error");

// Debounced action collapses bursts into one call
let fired = 0;
const debounced = createDebouncedAction(() => {
  fired += 1;
}, 30);
for (let i = 0; i < 10; i++) debounced.schedule();
await new Promise((r) => setTimeout(r, 80));
eq(fired, 1, "10 rapid events trigger 1 refresh");
debounced.schedule();
debounced.cancel();
await new Promise((r) => setTimeout(r, 60));
eq(fired, 1, "cancel prevents pending refresh");

console.log("mcpLogic: all tests passed");
