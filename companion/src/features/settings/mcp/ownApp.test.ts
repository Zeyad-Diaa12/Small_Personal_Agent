// Self-contained tests for own-app and service-account helpers (ADR-0078).
// Runnable via `pnpm test` in companion/.

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  CALLBACK_PORT,
  MAX_OFFERED_BEFORE_FILTER,
  addScopeToText,
  appSettingsChange,
  buildConnectParams,
  createLookupTracker,
  credentialPromise,
  filterOfferedScopes,
  friendlyAuthError,
  initialOwnAppDraft,
  isCrossSite,
  parseScopes,
  patchOneServer,
  preserveServerFields,
  reconcileConnectedServer,
  redirectUriFor,
  siteOf,
} = (await load("./ownApp.ts")) as typeof import("./ownApp");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

// Return address constant and lookup preference
eq(CALLBACK_PORT, 43117, "fixed callback port matches ADR-0078");
eq(MAX_OFFERED_BEFORE_FILTER, 12, "scope filter threshold is 12");
eq(redirectUriFor("127.0.0.1"), "http://127.0.0.1:43117/callback", "default loopback uri");
eq(redirectUriFor("localhost"), "http://localhost:43117/callback", "localhost uri");
eq(
  redirectUriFor("localhost", ["http://127.0.0.1:43117/callback", "http://localhost:43117/callback"]),
  "http://localhost:43117/callback",
  "takes matching uri from lookup",
);
eq(
  redirectUriFor("127.0.0.1", ["http://127.0.0.1:50000/callback"]),
  "http://127.0.0.1:50000/callback",
  "prefers server-reported redirect uri over fallback",
);

// Site comparison (neutral cross-site notice)
eq(siteOf("mcp.example.org"), "example.org", "subdomain stripped");
eq(siteOf("login.example.net"), "example.net", "different domain");
eq(siteOf("auth.app.example.co.uk"), "example.co.uk", "two-part public suffix kept");
eq(isCrossSite("https://mcp.example.org/mcp", "https://auth.example.org"), false, "same site");
eq(isCrossSite("https://mcp.example.org/mcp", "https://login.example.net"), true, "different site");
eq(isCrossSite("https://api.example.com/mcp", "https://accounts.example.org/oauth"), true, "cross site");
eq(isCrossSite("http://127.0.0.1:8000/mcp", "http://127.0.0.1:9000"), false, "same loopback ip");
eq(isCrossSite("https://mcp.example.org/mcp", ""), false, "empty issuer is not cross site");

// Permission parsing and adding
eq(parseScopes(""), { scopes: [], invalid: [] }, "empty scopes allowed");
eq(
  parseScopes("  read:items \n\n write:items\nread:items\n"),
  { scopes: ["read:items", "write:items"], invalid: [] },
  "trims, drops blanks, deduplicates",
);
eq(
  parseScopes("good:scope\nbad scope\n\"quoted\"\n"),
  { scopes: ["good:scope"], invalid: ["bad scope", "\"quoted\""] },
  "flags spaces and quotes",
);
eq(addScopeToText("", "read:all"), "read:all", "adds first scope");
eq(addScopeToText("read:all", "write:all"), "read:all\nwrite:all", "appends second scope");
eq(addScopeToText("read:all\nwrite:all", "read:all"), "read:all\nwrite:all", "no duplicate added");

// Filtering offered scopes (used when > 12 offered)
const many = Array.from({ length: 20 }, (_, i) => `scope:${i < 10 ? "read" : "write"}:${i}`);
eq(filterOfferedScopes(many, "").length, 20, "empty filter keeps all");
eq(filterOfferedScopes(many, "WRITE").length, 10, "case-insensitive filter");
eq(filterOfferedScopes(many, ":3"), ["scope:read:3"], "matches specific name");

// Change warning before saving a saved own_app or service server
const saved = {
  id: "s1",
  name: "Docs",
  url: "https://mcp.example.org/mcp",
  auth: "own_app",
  client_id: "cid-1",
  issuer: "https://login.example.net",
  scopes: ["read:docs"],
  redirect_host: "127.0.0.1" as const,
};
eq(appSettingsChange(saved, { ...saved }), {
  needsWarning: false,
  keepsSecret: true,
  message: "",
  secretNote: "",
}, "unchanged server needs no warning");
eq(appSettingsChange(saved, { ...saved, name: "Docs 2" }).needsWarning, false, "renaming needs no warning");
const scopeOnly = appSettingsChange(saved, { ...saved, scopes: ["read:docs", "write:docs"] });
eq(scopeOnly.needsWarning, true, "changing scopes warns");
eq(scopeOnly.keepsSecret, true, "changing only scopes keeps secret");
eq(
  scopeOnly.message,
  "This signs SPA out of Docs and takes back what you allowed it.",
  "exact warning text",
);
eq(scopeOnly.secretNote, "Your saved client secret stays.", "tells user secret stays");

const reorderedScopes = appSettingsChange(
  { ...saved, scopes: ["a", "b"] },
  { ...saved, scopes: ["b", "a"] },
);
eq(reorderedScopes.needsWarning, false, "reordered identical scopes need no warning");

for (const change of [
  { url: "https://other.example.org/mcp" },
  { client_id: "cid-2" },
  { issuer: "https://other-auth.example.net" },
]) {
  const res = appSettingsChange(saved, { ...saved, ...change });
  eq(res.needsWarning, true, `changing ${Object.keys(change)[0]} warns`);
  eq(res.keepsSecret, false, `changing ${Object.keys(change)[0]} removes secret`);
  eq(res.secretNote, "Your saved client secret will be removed.", "tells user secret goes");
}

const redirectOnly = appSettingsChange(saved, { ...saved, redirect_host: "localhost" as const });
eq(redirectOnly.needsWarning, true, "changing redirect_host warns");
eq(redirectOnly.keepsSecret, true, "changing only redirect_host keeps secret");

// Exact trimmed URL comparison matches core identity() and keeps_app_secret()
const slashRemoved = appSettingsChange(
  { ...saved, url: "https://mcp.example.org/mcp/" },
  { ...saved, url: "https://mcp.example.org/mcp" },
);
eq(slashRemoved.needsWarning, true, "removing trailing slash warns like core");
eq(slashRemoved.keepsSecret, false, "removing trailing slash drops secret like core");

// Changing only auth warns (identity includes auth) but keeps secret (keeps_app_secret ignores auth)
const authOnly = appSettingsChange(saved, { ...saved, auth: "service" });
eq(authOnly.needsWarning, true, "changing auth warns");
eq(authOnly.keepsSecret, true, "changing only auth keeps secret like core");
eq(authOnly.secretNote, "Your saved client secret stays.", "tells user secret stays when only auth changes");

// Setting issuer when saved issuer was empty keeps secret (before.issuer in ("", after.issuer))
const issuerAdded = appSettingsChange(
  { ...saved, issuer: "" },
  { ...saved, issuer: "https://login.example.net" },
);
eq(issuerAdded.needsWarning, true, "setting issuer warns");
eq(issuerAdded.keepsSecret, true, "setting issuer from empty keeps secret like core");

// patchOneServer: sends ONLY the one server replaced in saved list; keeps other draft/new rows untouched
const savedList: any[] = [
  { id: "s1", name: "Docs", url: "https://docs.example.org/mcp", auth: "own_app", client_id: "c1", issuer: "https://auth.example.org", scopes: ["read"], redirect_host: "127.0.0.1", future_flag: "keep" },
  { id: "s2", name: "Notes", url: "https://notes.example.org/mcp", auth: "oauth" },
];
const draftList: any[] = [
  { ...savedList[0], scopes: ["read", "write"] },
  { ...savedList[1], name: "Notes (half edited)", url: "not-finished" },
  { id: "tmp-new", name: "Empty New", url: "" },
];
const patched = patchOneServer(savedList, draftList, "s1");
eq(patched.toSend.length, 2, "toSend omits unsaved new row");
eq(patched.toSend[0].scopes, ["read", "write"], "toSend updates target server");
eq(patched.toSend[0].future_flag, "keep", "toSend keeps unknown fields");
eq(patched.toSend[1], savedList[1], "toSend leaves other saved servers untouched");
eq(patched.nextDraft.length, 3, "nextDraft keeps new row");
eq(patched.nextDraft[1], draftList[1], "nextDraft keeps half-finished edits on other rows");
eq(patched.nextDraft[2], draftList[2], "nextDraft keeps empty new row");

// reconcileConnectedServer: syncs saved server without bogus conflict, keeps conflict if other edits exist
const origSettings = {
  approval_mode: "manual",
  mcp_servers: [
    { id: "s1", name: "Docs", url: "https://docs.example.org/mcp", auth: "own_app", client_id: "c1", issuer: "https://auth.example.org", scopes: ["read"] },
    { id: "s2", name: "Notes", url: "https://notes.example.org/mcp", auth: "oauth" },
  ],
};
const draftOnlyThis = {
  approval_mode: "manual",
  mcp_servers: [
    { ...origSettings.mcp_servers[0], scopes: ["read", "write"] },
    { ...origSettings.mcp_servers[1] },
  ],
};
const newlySavedS1 = { ...origSettings.mcp_servers[0], scopes: ["read", "write"], redirect_host: "127.0.0.1" };
const recClean = reconcileConnectedServer(
  draftOnlyThis,
  origSettings,
  "s1",
  newlySavedS1,
  (u) => u.replace(/\/+$/, ""),
);
eq(recClean.otherDirty, false, "only connected server was edited so no bogus conflict");
eq(recClean.nextDraft.mcp_servers[0], newlySavedS1, "draft synced to saved server");
eq(recClean.nextOriginal.mcp_servers[0], newlySavedS1, "original synced to saved server");

const draftWithOtherEdit = {
  approval_mode: "auto",
  mcp_servers: [
    { id: "tmp-1", name: "Docs", url: "https://docs.example.org/mcp/", auth: "own_app" },
    { ...origSettings.mcp_servers[1], name: "Notes Edited" },
  ],
};
const recOther = reconcileConnectedServer(
  draftWithOtherEdit,
  origSettings,
  "s1",
  newlySavedS1,
  (u) => u.replace(/\/+$/, ""),
);
eq(recOther.otherDirty, true, "other edits keep conflict flag active");
eq(recOther.nextDraft.mcp_servers.some((r: any) => r.id === "tmp-1"), false, "unsaved placeholder removed");
eq(recOther.nextDraft.mcp_servers.some((r: any) => r.id === "s1"), true, "saved server present");
eq(recOther.nextDraft.mcp_servers.find((r: any) => r.id === "s2")?.name, "Notes Edited", "other server edit kept");

// Non-own-app server needs no own-app warning
eq(appSettingsChange({ ...saved, auth: "oauth" }, { ...saved, auth: "oauth", url: "https://x.example.org" }).needsWarning, false, "oauth uses normal flow");
eq(appSettingsChange(undefined, saved).needsWarning, false, "unsaved server needs no warning");

// Preserving all new server fields when saving / editing
const preserved = preserveServerFields({
  id: "s1",
  name: "My App",
  command: "",
  args: [],
  url: "https://mcp.example.org/mcp",
  enabled: true,
  trusted_for_auto: false,
  env_keys: [],
  header_keys: [],
  auth: "own_app",
  client_id: "my-client",
  scopes: ["read:a", "write:b"],
  issuer: "https://auth.example.net",
  redirect_host: "localhost",
});
eq(preserved.auth, "own_app", "auth preserved");
eq(preserved.client_id, "my-client", "client_id preserved");
eq(preserved.scopes, ["read:a", "write:b"], "scopes preserved");
eq(preserved.issuer, "https://auth.example.net", "issuer preserved");
eq(preserved.redirect_host, "localhost", "redirect_host preserved");

const roundTripped = preserveServerFields({
  ...preserved,
  name: "Renamed",
});
eq(roundTripped.client_id, "my-client", "client_id survives rename");
eq(roundTripped.issuer, "https://auth.example.net", "issuer survives rename");
eq(roundTripped.scopes, ["read:a", "write:b"], "scopes survive rename");
eq(roundTripped.redirect_host, "localhost", "redirect_host survives rename");

// Lookup race guard
const tracker = createLookupTracker();
const t1 = tracker.start("https://a.example.org/mcp");
const t2 = tracker.start("https://b.example.org/mcp");
eq(tracker.isCurrent(t1), false, "older lookup invalidated by newer one");
eq(tracker.isCurrent(t2), true, "latest lookup is current");
tracker.cancel();
eq(tracker.isCurrent(t2), false, "cancelled lookup is no longer current");

// Connect params builder
eq(
  buildConnectParams(
    { source: "bundled", id: "demo", url: "https://demo.example.org/mcp", name: "Demo", auth_mode: "own_app" },
    {
      client_id: "cid",
      secret: "shh",
      issuer: "https://auth.example.org",
      scopes: ["read:all"],
      redirect_host: "127.0.0.1",
    },
  ),
  {
    catalog_id: "demo",
    client_id: "cid",
    secret: "shh",
    issuer: "https://auth.example.org",
    scopes: ["read:all"],
    redirect_host: "127.0.0.1",
  },
  "bundled own_app sends catalog_id + issuer + app fields",
);
const withoutSecret = buildConnectParams(
  { source: "bundled", id: "demo", url: "https://demo.example.org/mcp", name: "Demo", auth_mode: "own_app" },
  {
    client_id: "cid",
    secret: "",
    issuer: "https://auth.example.org",
    scopes: [],
    redirect_host: "localhost",
  },
);
eq("secret" in withoutSecret, false, "empty secret omitted so saved secret is reused");

const twoKeyParams = buildConnectParams(
  {
    source: "bundled",
    id: "dual",
    url: "https://dual.example.org/mcp",
    name: "Dual",
    auth_mode: "api_key",
    key_header: "Authorization",
    key_prefix: "Bearer ",
    second_key_header: "X-Account",
    second_key_prefix: "",
  },
  { secret: "k1", second_secret: "k2" },
);
eq(twoKeyParams, { catalog_id: "dual", secret: "k1", second_secret: "k2" }, "two-key entry sends both secrets");

// Marketplace own-app draft seeding: remembered draft > saved server > catalog entry
eq(
  initialOwnAppDraft(
    { scopes: ["catalog:read"] },
    undefined,
    undefined,
  ),
  { client_id: "", scopes: ["catalog:read"] },
  "fresh entry uses catalog scopes",
);
eq(
  initialOwnAppDraft(
    { scopes: ["catalog:read"] },
    { client_id: "saved-cid", scopes: ["saved:read"] },
    undefined,
  ),
  { client_id: "saved-cid", scopes: ["saved:read"] },
  "already-saved entry starts with saved client_id and scopes",
);
eq(
  initialOwnAppDraft(
    { scopes: ["catalog:read"] },
    { client_id: "saved-cid", scopes: ["saved:read"] },
    { client_id: "draft-cid", scopes: ["draft:read"] },
  ),
  { client_id: "draft-cid", scopes: ["draft:read"] },
  "remembered non-secret draft survives failed sign-in",
);

// Plain-word errors
eq(
  friendlyAuthError("Port 43117 on this computer is in use, so the sign-in could not come back."),
  "Port 43117 on this computer is in use, so the sign-in could not come back.",
  "keeps core plain port-in-use error",
);
eq(
  friendlyAuthError("the sign-in server refused (401 invalid_client)"),
  "The client ID or secret was refused by the sign-in server. Check both and try again.",
  "invalid_client explained in plain words",
);
eq(
  friendlyAuthError("the answer named another sign-in server (iss)"),
  "The sign-in server answered with a different address than expected, so SPA stopped before finishing.",
  "wrong issuer explained in plain words",
);
eq(
  friendlyAuthError("the server refused the sign-in: invalid_grant"),
  "Your sign-in has ended or was refused. Sign in again to continue.",
  "invalid_grant explained in plain words",
);
eq(
  friendlyAuthError("the server refused the sign-in: invalid_scope"),
  "One of the permissions is not allowed by this service. Check the permission list and try again.",
  "invalid_scope explained in plain words",
);
eq(friendlyAuthError(""), "Could not complete sign-in. Please try again.", "empty error gets fallback");
eq(
  friendlyAuthError("this server publishes no sign-in information SPA can use"),
  "This server publishes no sign-in information SPA can use",
  "capitalizes plain-word core error",
);
eq(
  friendlyAuthError("auth.example.org refused the request"),
  "auth.example.org refused the request",
  "does not capitalize hostnames",
);
eq(
  friendlyAuthError("invalid_request missing code"),
  "invalid_request missing code",
  "does not capitalize snake_case codes",
);
eq(
  friendlyAuthError("https://auth.example.org refused"),
  "https://auth.example.org refused",
  "does not capitalize urls",
);

// Credential destination promise when token host differs from issuer host
eq(
  credentialPromise("https://auth.example.org", "auth.example.org"),
  "SPA sends your client ID and secret only to this address.",
  "same token host uses 'this address'",
);
eq(
  credentialPromise("https://login.example.net/oauth2", "tokens.example.net"),
  "SPA sends your client ID and secret only to tokens.example.net.",
  "different token host names token_host directly",
);

console.log("ownApp: all tests passed");
