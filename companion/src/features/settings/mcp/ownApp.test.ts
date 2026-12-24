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
  filterOfferedScopes,
  friendlyAuthError,
  isCrossSite,
  parseScopes,
  preserveServerFields,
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

console.log("ownApp: all tests passed");
