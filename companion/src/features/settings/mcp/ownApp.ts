// Pure helpers for "Your own app" and "Service account" MCP connections (ADR-0078).
// Kept free of Svelte imports so Node unit tests can import them directly.

import type { MarketplaceEntry } from "../mcpMarketplace";

/** The one local callback port every browser sign-in returns to (ADR-0078). */
export const CALLBACK_PORT = 43117;

/** Show a filter box when the sign-in server offers more than this many permissions. */
export const MAX_OFFERED_BEFORE_FILTER = 12;

/** OAuth scope token grammar matching spa-core (RFC 6749 section 3.3). */
const SCOPE_RE = /^[\x21\x23-\x5b\x5d-\x7e]{1,200}$/;

/** Common two-part public suffixes so foo.example.co.uk compares as example.co.uk. */
const TWO_PART_SUFFIXES = new Set([
  "co.uk", "org.uk", "ac.uk", "gov.uk",
  "com.au", "net.au", "org.au", "edu.au",
  "co.jp", "ne.jp", "or.jp", "go.jp",
  "co.nz", "co.in", "com.br", "com.mx",
]);

export type RedirectHost = "127.0.0.1" | "localhost";

export interface AuthServerInfo {
  issuer: string;
  token_host: string;
  authorize_host: string;
  scopes_offered: string[];
  redirect_uris: string[];
}

export interface ServerAppFields {
  id: string;
  name: string;
  url?: string;
  auth?: string;
  client_id?: string;
  issuer?: string;
  scopes?: string[];
  redirect_host?: RedirectHost;
  [key: string]: unknown;
}

export interface AppChangeWarning {
  needsWarning: boolean;
  keepsSecret: boolean;
  message: string;
  secretNote: string;
}

export interface ConnectFormInput {
  client_id?: string;
  secret?: string;
  second_secret?: string;
  issuer?: string;
  scopes?: string[];
  redirect_host?: RedirectHost;
}

/** Return the exact callback URL for this redirect host, preferring what the lookup reported. */
export function redirectUriFor(host: RedirectHost, offeredUris?: readonly string[]): string {
  const fromServer = (offeredUris ?? []).find((uri) => {
    try {
      return new URL(uri).hostname.toLowerCase() === host;
    } catch {
      return false;
    }
  });
  return fromServer ?? `http://${host}:${CALLBACK_PORT}/callback`;
}

/** Extract a host's base site name (e.g. mcp.example.org -> example.org). */
export function siteOf(host: string): string {
  const clean = host.trim().replace(/^\[|\]$/g, "").replace(/\.$/, "").toLowerCase();
  if (!clean || clean === "localhost" || clean.includes(":") || /^\d+\.\d+\.\d+\.\d+$/.test(clean)) {
    return clean;
  }
  const parts = clean.split(".");
  if (parts.length <= 2) return clean;
  const tail2 = parts.slice(-2).join(".");
  if (TWO_PART_SUFFIXES.has(tail2) && parts.length >= 3) {
    return parts.slice(-3).join(".");
  }
  return tail2;
}

function hostFromUrl(url: string): string {
  try {
    return new URL(url.trim()).hostname.replace(/^\[|\]$/g, "").toLowerCase();
  } catch {
    return "";
  }
}

/** True when the sign-in server's site differs from the MCP server's site. */
export function isCrossSite(serverUrl: string, issuerUrl: string): boolean {
  const serverSite = siteOf(hostFromUrl(serverUrl));
  const issuerSite = siteOf(hostFromUrl(issuerUrl));
  if (!serverSite || !issuerSite) return false;
  return serverSite !== issuerSite;
}

/** Parse one-permission-per-line text into valid unique names and invalid entries. */
export function parseScopes(text: string): { scopes: string[]; invalid: string[] } {
  const scopes: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    if (!SCOPE_RE.test(line)) {
      if (!invalid.includes(line)) invalid.push(line);
      continue;
    }
    if (!seen.has(line)) {
      seen.add(line);
      scopes.push(line);
    }
  }
  return { scopes, invalid };
}

/** Append one permission on its own line if it is not already listed. */
export function addScopeToText(text: string, scope: string): string {
  const clean = scope.trim();
  if (!clean) return text;
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  if (lines.includes(clean)) return text;
  return lines.length > 0 ? `${lines.join("\n")}\n${clean}` : clean;
}

/** Filter server-offered permissions by a case-insensitive substring query. */
export function filterOfferedScopes(offered: readonly string[], query: string): string[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...offered];
  return offered.filter((scope) => scope.toLowerCase().includes(q));
}

export function sameScopes(a: readonly string[] | undefined, b: readonly string[] | undefined): boolean {
  const sa = [...new Set((a ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  const sb = [...new Set((b ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  return sa.length === sb.length && sa.every((v, i) => v === sb[i]);
}

/** True when a manual URL server's saved settings match and can start a sign-in flow. */
export function canStartSignIn(
  server: {
    auth?: string;
    url?: string;
    client_id?: string;
    issuer?: string;
    redirect_host?: string;
    scopes?: string[];
  },
  savedServer:
    | {
        auth?: string;
        url?: string;
        client_id?: string;
        issuer?: string;
        redirect_host?: string;
        scopes?: string[];
      }
    | undefined,
): boolean {
  if (!savedServer || savedServer.url !== server.url) return false;
  if (savedServer.auth === "oauth") return server.auth === "oauth";
  if (savedServer.auth === "own_app" || savedServer.auth === "service") {
    if (server.auth !== savedServer.auth) return false;
    if (!savedServer.client_id?.trim() || !savedServer.issuer?.trim()) return false;
    return (
      (server.client_id ?? "").trim() === savedServer.client_id.trim() &&
      (server.issuer ?? "").trim() === savedServer.issuer.trim() &&
      (server.redirect_host ?? "127.0.0.1") === (savedServer.redirect_host ?? "127.0.0.1") &&
      sameScopes(server.scopes, savedServer.scopes)
    );
  }
  return false;
}

/** Describe whether saving changes to an own-app or service server signs SPA out and keeps/drops its secret.
 * Matches spa-core's McpServerSettings.identity() and keeps_app_secret() exactly (ADR-0078). */
export function appSettingsChange(
  saved: ServerAppFields | undefined,
  draft: ServerAppFields,
): AppChangeWarning {
  if (!saved || (saved.auth !== "own_app" && saved.auth !== "service")) {
    return { needsWarning: false, keepsSecret: true, message: "", secretNote: "" };
  }
  const savedUrl = (saved.url ?? "").trim();
  const draftUrl = (draft.url ?? "").trim();
  const savedClient = (saved.client_id ?? "").trim();
  const draftClient = (draft.client_id ?? "").trim();
  const savedIssuer = (saved.issuer ?? "").trim();
  const draftIssuer = (draft.issuer ?? "").trim();

  const urlChanged = savedUrl !== draftUrl;
  const clientChanged = savedClient !== draftClient;
  const issuerChanged = savedIssuer !== draftIssuer;
  const scopesChanged = !sameScopes(saved.scopes, draft.scopes);
  const hostChanged = (saved.redirect_host ?? "127.0.0.1") !== (draft.redirect_host ?? "127.0.0.1");
  const authChanged = saved.auth !== draft.auth;

  if (!urlChanged && !clientChanged && !issuerChanged && !scopesChanged && !hostChanged && !authChanged) {
    return { needsWarning: false, keepsSecret: true, message: "", secretNote: "" };
  }
  // Matches keeps_app_secret(): auth is ignored; issuer going from "" -> non-empty keeps the secret.
  const keepsSecret = !urlChanged && !clientChanged && (savedIssuer === "" || savedIssuer === draftIssuer);
  return {
    needsWarning: true,
    keepsSecret,
    message: `This signs SPA out of ${draft.name || saved.name || "this server"} and takes back what you allowed it.`,
    secretNote: keepsSecret
      ? "Your saved client secret stays."
      : "Your saved client secret will be removed.",
  };
}

/** Build the mcp_servers list to send when saving one server row, leaving all other rows untouched. */
export function patchOneServer<T extends { id: string }>(
  savedServers: readonly T[],
  draftServers: readonly T[],
  serverId: string,
): { toSend: T[]; nextDraft: T[] } {
  const edited = draftServers.find((row) => row.id === serverId);
  const toSend = edited
    ? savedServers.map((row) => (row.id === serverId ? { ...edited } : { ...row }))
    : savedServers.map((row) => ({ ...row }));
  const nextDraft = draftServers.map((row) => ({ ...row }));
  return { toSend, nextDraft };
}

/** Sync one freshly-saved server from the core into draft and original settings without losing other edits. */
export function reconcileConnectedServer(
  draft: Record<string, any>,
  original: Record<string, any>,
  serverId: string,
  savedServer: Record<string, any>,
  normUrl: (url: string) => string,
): { nextDraft: Record<string, any>; nextOriginal: Record<string, any>; otherDirty: boolean } {
  const savedNorm = savedServer.url ? normUrl(String(savedServer.url)) : "";
  const origList: any[] = Array.isArray(original.mcp_servers) ? original.mcp_servers : [];
  const origIds = new Set(origList.map((r) => r.id));

  const nextOrigServers = origList.some((r) => r.id === serverId)
    ? origList.map((r) => (r.id === serverId ? structuredClone(savedServer) : r))
    : [...origList, structuredClone(savedServer)];

  const draftList: any[] = Array.isArray(draft.mcp_servers) ? draft.mcp_servers : [];
  let replaced = false;
  const nextDraftServers: any[] = [];
  for (const row of draftList) {
    if (row.id === serverId) {
      nextDraftServers.push(structuredClone(savedServer));
      replaced = true;
      continue;
    }
    const isPlaceholder =
      !origIds.has(row.id) &&
      !row.command &&
      row.url &&
      savedNorm &&
      normUrl(String(row.url)) === savedNorm;
    if (isPlaceholder) {
      if (!replaced) {
        nextDraftServers.push(structuredClone(savedServer));
        replaced = true;
      }
      continue;
    }
    nextDraftServers.push(row);
  }
  if (!replaced) {
    nextDraftServers.push(structuredClone(savedServer));
  }

  const nextOriginal = { ...original, mcp_servers: nextOrigServers };
  const nextDraft = { ...draft, mcp_servers: nextDraftServers };
  const otherDirty = JSON.stringify(nextDraft) !== JSON.stringify(nextOriginal);
  return { nextDraft, nextOriginal, otherDirty };
}

/** Monotonic lookup guard so a cancelled or late mcp.auth_server answer never lands in the wrong form. */
export function createLookupTracker(): {
  start: () => number;
  isCurrent: (token: number) => boolean;
  cancel: () => void;
} {
  let active = 0;
  return {
    start(): number {
      active += 1;
      return active;
    },
    isCurrent(token: number): boolean {
      return token === active;
    },
    cancel(): void {
      active += 1;
    },
  };
}

/** Seed a marketplace own-app form: remembered draft after a failed try, else saved server, else entry defaults.
 * Never holds a client secret. */
export function initialOwnAppDraft(
  entry: { scopes?: readonly string[] },
  savedServer: { client_id?: string; scopes?: readonly string[] } | undefined,
  remembered: { client_id: string; scopes: readonly string[] } | undefined,
): { client_id: string; scopes: string[] } {
  if (remembered) {
    return { client_id: remembered.client_id, scopes: [...remembered.scopes] };
  }
  if (savedServer) {
    return {
      client_id: savedServer.client_id ?? "",
      scopes: [...(savedServer.scopes ?? entry.scopes ?? [])],
    };
  }
  return { client_id: "", scopes: [...(entry.scopes ?? [])] };
}

/** Build the JSON-RPC params for `mcp.connect` without retaining empty secret fields. */
export function buildConnectParams(
  entry: Pick<
    MarketplaceEntry,
    | "source"
    | "id"
    | "url"
    | "name"
    | "auth_mode"
    | "key_header"
    | "key_prefix"
    | "second_key_header"
    | "second_key_prefix"
  >,
  input: ConnectFormInput = {},
): Record<string, unknown> {
  const params: Record<string, unknown> =
    entry.source === "bundled"
      ? { catalog_id: entry.id }
      : {
          url: entry.url,
          name: entry.name,
          auth_mode: entry.auth_mode,
          ...(entry.key_header ? { key_header: entry.key_header } : {}),
          ...(entry.key_prefix ? { key_prefix: entry.key_prefix } : {}),
        };

  if (entry.auth_mode === "api_key") {
    params.secret = input.secret ?? "";
    if (entry.second_key_header) {
      params.second_secret = input.second_secret ?? "";
    }
  } else if (entry.auth_mode === "own_app") {
    if (input.client_id !== undefined) params.client_id = input.client_id.trim();
    if (input.secret && input.secret.trim()) params.secret = input.secret.trim();
    if (input.issuer !== undefined) params.issuer = input.issuer.trim();
    if (input.scopes !== undefined) params.scopes = [...input.scopes];
    if (input.redirect_host) params.redirect_host = input.redirect_host;
  }
  return params;
}

/** Tell the user the exact host SPA sends their client ID and secret to. */
export function credentialPromise(issuerUrl: string, tokenHost: string | undefined): string {
  const issuerHost = hostFromUrl(issuerUrl);
  const cleanToken = (tokenHost ?? "").trim().toLowerCase();
  if (cleanToken && issuerHost && cleanToken !== issuerHost) {
    return `SPA sends your client ID and secret only to ${tokenHost!.trim()}.`;
  }
  return "SPA sends your client ID and secret only to this address.";
}

/** Keep plain core messages readable and translate common OAuth failure codes into plain words. */
export function friendlyAuthError(raw: string): string {
  const text = raw.trim();
  if (!text) return "Could not complete sign-in. Please try again.";
  const lower = text.toLowerCase();
  if (lower.includes("invalid_client")) {
    return "The client ID or secret was refused by the sign-in server. Check both and try again.";
  }
  if (lower.includes("named another sign-in server") || lower.includes("another sign-in server (iss)")) {
    return "The sign-in server answered with a different address than expected, so SPA stopped before finishing.";
  }
  if (lower.includes("invalid_scope") || lower.includes("insufficient_scope")) {
    return "One of the permissions is not allowed by this service. Check the permission list and try again.";
  }
  if (lower.includes("invalid_grant") || lower.includes("expired_token")) {
    return "Your sign-in has ended or was refused. Sign in again to continue.";
  }
  // Capitalize a leading plain lowercase English word, never a hostname, URL, or code name.
  if (/^[a-z]+(?:\s|$)/.test(text)) {
    return text[0].toUpperCase() + text.slice(1);
  }
  return text;
}
