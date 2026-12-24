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

function sameScopeList(a: readonly string[] | undefined, b: readonly string[] | undefined): boolean {
  const sa = [...new Set((a ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  const sb = [...new Set((b ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  return sa.length === sb.length && sa.every((v, i) => v === sb[i]);
}

function normUrlForCompare(url: string | undefined): string {
  const raw = (url ?? "").trim();
  try {
    const u = new URL(raw);
    const scheme = u.protocol.toLowerCase();
    const host = u.hostname.toLowerCase();
    const defaultPort = (scheme === "https:" && u.port === "443") || (scheme === "http:" && u.port === "80");
    const port = u.port && !defaultPort ? `:${u.port}` : "";
    return `${scheme}//${host}${port}${u.pathname.replace(/\/+$/, "")}${u.search}`;
  } catch {
    return raw;
  }
}

/** Describe whether saving changes to an own-app or service server signs SPA out and keeps/drops its secret. */
export function appSettingsChange(
  saved: ServerAppFields | undefined,
  draft: ServerAppFields,
): AppChangeWarning {
  if (!saved || (saved.auth !== "own_app" && saved.auth !== "service")) {
    return { needsWarning: false, keepsSecret: true, message: "", secretNote: "" };
  }
  const urlChanged = normUrlForCompare(saved.url) !== normUrlForCompare(draft.url);
  const clientChanged = (saved.client_id ?? "").trim() !== (draft.client_id ?? "").trim();
  const issuerChanged = (saved.issuer ?? "").trim() !== (draft.issuer ?? "").trim();
  const scopesChanged = !sameScopeList(saved.scopes, draft.scopes);
  const hostChanged = (saved.redirect_host ?? "127.0.0.1") !== (draft.redirect_host ?? "127.0.0.1");
  const authChanged = saved.auth !== draft.auth;

  if (!urlChanged && !clientChanged && !issuerChanged && !scopesChanged && !hostChanged && !authChanged) {
    return { needsWarning: false, keepsSecret: true, message: "", secretNote: "" };
  }
  const keepsSecret = !urlChanged && !clientChanged && !issuerChanged && !authChanged;
  return {
    needsWarning: true,
    keepsSecret,
    message: `This signs SPA out of ${draft.name || saved.name || "this server"} and takes back what you allowed it.`,
    secretNote: keepsSecret
      ? "Your saved client secret stays."
      : "Your saved client secret will be removed.",
  };
}

/** Keep every saved own-app/service field intact when updating or saving a server object. */
export function preserveServerFields<T extends Record<string, any>>(server: T): T {
  const out: Record<string, any> = { ...server };
  if (typeof server.auth === "string") out.auth = server.auth;
  if (typeof server.client_id === "string") out.client_id = server.client_id;
  if (typeof server.issuer === "string") out.issuer = server.issuer;
  if (Array.isArray(server.scopes)) out.scopes = [...server.scopes];
  if (server.redirect_host === "127.0.0.1" || server.redirect_host === "localhost") {
    out.redirect_host = server.redirect_host;
  }
  return out as T;
}

/** Monotonic lookup guard so a cancelled or late mcp.auth_server answer never lands in the wrong form. */
export function createLookupTracker(): {
  start: (url: string) => number;
  isCurrent: (token: number) => boolean;
  cancel: () => void;
} {
  let active = 0;
  let cancelled = false;
  return {
    start(_url: string): number {
      cancelled = false;
      active += 1;
      return active;
    },
    isCurrent(token: number): boolean {
      return !cancelled && token === active;
    },
    cancel(): void {
      cancelled = true;
      active += 1;
    },
  };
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
  return text;
}
