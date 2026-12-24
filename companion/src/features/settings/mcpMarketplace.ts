// Types and pure helpers for the MCP Marketplace UI (ADR-0068).
// All catalog and registry text is strictly treated as untrusted plain data.

export type MarketplaceAuthMode = "oauth" | "api_key" | "none" | "own_app" | "unsupported";

export type MarketplaceState =
  | "available"
  | "waiting"
  | "connecting"
  | "connected"
  | "sign_in"
  | "error"
  | "off"
  | "unsupported";

export interface MarketplaceCategory {
  id: string;
  label: string;
}

export interface MarketplaceEntry {
  id: string;
  name: string;
  category: string;
  description: string;
  url: string;
  host: string;
  auth_mode: MarketplaceAuthMode;
  source_url: string;
  verified_at: string;
  verification?: string;
  unverified: boolean;
  source: "bundled" | "registry" | string;
  registry_name?: string;
  key_header?: string;
  key_prefix?: string;
  key_label?: string;
  key_url?: string;
  second_key_header?: string;
  second_key_prefix?: string;
  second_key_label?: string;
  setup_url?: string;
  scopes?: string[];
  redirect_host?: "127.0.0.1" | "localhost";
  needs_secret?: boolean;
  notes?: string;
  has_app_secret?: boolean;
  unsupported_reason?: string;
  // Live state populated by spa-core
  server_id: string | null;
  server_name: string | null;
  enabled: boolean;
  signed_in: boolean;
  connect_id: string | null;
  state: MarketplaceState | string;
  tool_count: number;
  detail: string;
}

export interface MarketplaceCatalogResponse {
  categories: MarketplaceCategory[];
  servers: MarketplaceEntry[];
}

/** Bind even an unsent key to this exact destination and header, including the path and query. */
export function credentialTarget(
  entry: Pick<
    MarketplaceEntry,
    "source" | "id" | "url" | "key_header" | "key_prefix" | "second_key_header" | "second_key_prefix"
  >,
): string {
  return JSON.stringify([
    entry.source,
    entry.id,
    entry.url,
    entry.key_header,
    entry.key_prefix,
    entry.second_key_header,
    entry.second_key_prefix,
  ]);
}

export interface RegistrySearchResponse {
  query: string;
  registry: string;
  servers: MarketplaceEntry[];
}

/** Two letters for a server that has no bundled icon (ADR-0068). */
export function initials(name: string): string {
  const words = name
    .replace(/[^A-Za-z0-9 ]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  const single = words[0] ?? "MC";
  return single.slice(0, 2).toUpperCase();
}

/** Normalize an MCP URL the same way as spa-core for matching live events to cards. */
export function normalizeUrl(url: string): string {
  try {
    const u = new URL(url.trim());
    const scheme = u.protocol.toLowerCase();
    const host = u.hostname.toLowerCase();
    const defaultPort = (scheme === "https:" && u.port === "443") || (scheme === "http:" && u.port === "80");
    const port = u.port && !defaultPort ? `:${u.port}` : "";
    const path = u.pathname.replace(/\/+$/, "");
    return `${scheme}//${host}${port}${path}${u.search}`;
  } catch {
    return url.trim();
  }
}

/** The bundled catalog id that has exactly this address, if any. A name never decides it. */
export function catalogIdFor(url: string | undefined, catalog: { id: string; url: string }[]): string | null {
  if (!url) return null;
  const wanted = normalizeUrl(url);
  return catalog.find((entry) => normalizeUrl(entry.url) === wanted)?.id ?? null;
}

/** Only open safe https:// documentation or key-creation URLs in external links. */
export function safeHttpsUrl(url: string | undefined): string {
  if (!url) return "";
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === "https:" ? parsed.toString() : "";
  } catch {
    return "";
  }
}

export function authModeLabel(mode: MarketplaceAuthMode): string {
  switch (mode) {
    case "oauth":
      return "One-click sign-in";
    case "own_app":
      return "Your own app";
    case "api_key":
      return "Needs a key";
    case "none":
      return "No sign-in";
    case "unsupported":
      return "Not supported yet";
  }
}

export function toolCountLabel(count: number): string {
  if (count <= 0) return "Connected";
  return count === 1 ? "1 tool" : `${count} tools`;
}
