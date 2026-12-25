// Pure helpers and shared types for the MCP Services settings page (ADR-0011, ADR-0031, ADR-0068).
// Kept free of Svelte runtime imports so Node unit tests can import them directly.

import type { MarketplaceAuthMode, MarketplaceEntry } from "../mcpMarketplace";

export type ServerMode = "program" | "url";
export type ServerPatch = Partial<{
  name: string;
  command: string;
  args: string[];
  url: string;
  client_id: string;
  issuer: string;
  scopes: string[];
  redirect_host: "127.0.0.1" | "localhost";
}>;
export type SecretKind = "env" | "header";
export type SecretInfo = { env: string[]; header: string[]; signed_in: boolean; has_app_secret?: boolean };
export type LiveConnect = { state: string; detail?: string; connect_id?: string };
export type SignInState = { state: string; detail?: string; connect_id?: string };
export type StatusChip = { label: string; tone: string };
export type ToolParam = { name: string; type: string; required: boolean; description: string };

/** Number of configured servers shown before the "Show all N servers" toggle. */
export const SERVERS_SHOWN = 5;

export const SERVER_STATE_LABELS: Record<string, string> = {
  connected: "connected",
  reconnecting: "reconnecting",
  error: "error",
  sign_in: "sign in needed",
};

export const SERVER_STATE_TONES: Record<string, string> = {
  connected: "ok",
  reconnecting: "warn",
  error: "bad",
  sign_in: "warn",
};

/** Extract the normalized hostname from an http(s) URL, stripping IPv6 brackets. */
export function hostOf(url: string): string {
  try {
    return new URL(url.trim()).hostname.replace(/^\[|\]$/g, "").toLowerCase();
  } catch {
    return "";
  }
}

/** True when the host points back to this computer (localhost, ::1, 127.x.x.x). */
export function isLoopbackHost(h: string): boolean {
  return h === "localhost" || h.endsWith(".localhost") || h === "::1" || /^127\.\d+\.\d+\.\d+$/.test(h);
}

/** Remote hostname of a URL server, or empty string for local/program servers. */
export function remoteHostOf(m: { url?: string; command?: string }): string {
  if (!m.url || m.command) return "";
  const h = hostOf(m.url);
  return h && !isLoopbackHost(h) ? h : "";
}

/** Resolve whether a server row is edited as a local program or a remote/local URL. */
export function serverMode(m: { url?: string; command?: string }, override?: ServerMode): ServerMode {
  return override ?? (m.url && !m.command ? "url" : "program");
}

/** Return a plain error message when a URL server's address cannot be used. */
export function urlProblem(m: { url?: string; command?: string }): string {
  if (!m.url || m.command) return "";
  const h = hostOf(m.url);
  if (!h || !/^https?:\/\//i.test(m.url.trim())) return "Use an http:// or https:// address.";
  if (/^http:/i.test(m.url.trim()) && !isLoopbackHost(h)) {
    return `${h} is not this computer, so its address must start with https://.`;
  }
  return "";
}

/** True when enabling a remote server requires the user to confirm its host once. */
export function needsRemoteConfirm(
  m: { url?: string; command?: string },
  savedServer: { enabled?: boolean; url?: string; command?: string } | undefined,
  acknowledgedHost: string | undefined,
): boolean {
  const h = remoteHostOf(m);
  if (!h) return false;
  const wasOn = Boolean(savedServer && savedServer.enabled && remoteHostOf(savedServer) === h);
  return !wasOn && acknowledgedHost !== h;
}

/** Format the status chip for one configured server row. */
export function serverStatus(
  m: { id: string; name: string; enabled: boolean },
  mcpState: { state?: string; tools?: number } | undefined,
  isSaved: boolean,
  formatToolCount: (count: number) => string,
): StatusChip {
  if (!isSaved) return { label: "not saved yet", tone: "warn" };
  if (!m.enabled) return { label: "off", tone: "" };
  if (mcpState?.state === "connected" && (mcpState.tools ?? 0) > 0) {
    return { label: formatToolCount(mcpState.tools ?? 0), tone: "ok" };
  }
  const state = mcpState?.state ?? "";
  return {
    label: SERVER_STATE_LABELS[state] ?? "not started",
    tone: SERVER_STATE_TONES[state] ?? "",
  };
}

/** True when a marketplace entry is unsupported and not already configured by the user. */
export function isUnsupportedEntry(entry: MarketplaceEntry): boolean {
  return entry.auth_mode === "unsupported" && !entry.server_id;
}

/** Filter and sort bundled catalog entries by category and free-text query. */
export function filterCatalog(
  catalog: MarketplaceEntry[],
  search: string,
  activeCategory: string,
  formatAuthMode: (mode: MarketplaceAuthMode) => string,
): MarketplaceEntry[] {
  const q = search.trim().toLowerCase();
  return catalog
    .filter((entry) => {
      if (activeCategory !== "all" && entry.category !== activeCategory) return false;
      if (!q) return true;
      const haystack = `${entry.name} ${entry.host} ${entry.description} ${entry.category} ${formatAuthMode(entry.auth_mode)}`.toLowerCase();
      return haystack.includes(q);
    })
    .sort((a, b) => (q ? Number(b.name.toLowerCase().includes(q)) - Number(a.name.toLowerCase().includes(q)) : 0));
}

/** A search shows every match together. Browsing keeps what SPA can't connect yet out of the way. */
export function splitCatalogForDisplay(
  filtered: MarketplaceEntry[],
  search: string,
): { shown: MarketplaceEntry[]; unsupported: MarketplaceEntry[] } {
  const browsing = !search.trim();
  if (!browsing) {
    return { shown: filtered, unsupported: [] };
  }
  return {
    shown: filtered.filter((e) => !isUnsupportedEntry(e)),
    unsupported: filtered.filter(isUnsupportedEntry),
  };
}

/** Derive the display state of a marketplace or registry card from live events and core state. */
export function entryState(
  entry: MarketplaceEntry,
  liveConnect: Record<string, LiveConnect>,
  mcpStateMap: Record<string, any> | undefined,
  normUrl: (url: string) => string,
): string {
  const norm = normUrl(entry.url);
  const live = liveConnect[norm];
  if (live?.state === "waiting" || live?.state === "connecting") return live.state;
  if (live?.state === "failed") return "error";
  if (entry.server_name) {
    const st = mcpStateMap?.[entry.server_name];
    if (!entry.enabled) return "off";
    if (st?.state) return st.state;
  }
  return entry.state;
}

/** Current tool count for a marketplace or registry card. */
export function entryToolCount(
  entry: MarketplaceEntry,
  mcpStateMap: Record<string, any> | undefined,
): number {
  if (entry.server_name) {
    const st = mcpStateMap?.[entry.server_name];
    if (typeof st?.tools === "number") return st.tools;
  }
  return entry.tool_count ?? 0;
}

/** Current error detail message for a marketplace or registry card. */
export function entryDetail(
  entry: MarketplaceEntry,
  liveConnect: Record<string, LiveConnect>,
  mcpStateMap: Record<string, any> | undefined,
  normUrl: (url: string) => string,
): string {
  const norm = normUrl(entry.url);
  const live = liveConnect[norm];
  if (live?.state === "failed" && live.detail) return live.detail;
  if (entry.server_name) {
    const st = mcpStateMap?.[entry.server_name];
    if (st?.state === "error" && st.detail) return String(st.detail);
  }
  return entry.detail || "";
}

/** Current connect attempt ID for cancelling a live sign-in or connect flow. */
export function entryConnectId(
  entry: MarketplaceEntry,
  liveConnect: Record<string, LiveConnect>,
  normUrl: (url: string) => string,
): string | null {
  const norm = normUrl(entry.url);
  return liveConnect[norm]?.connect_id ?? entry.connect_id ?? null;
}

/** Keep registry search results' connection status synced with configured servers and core state. */
export function syncRegistryResults(
  results: MarketplaceEntry[],
  configuredServers: any[] | undefined,
  mcpStateMap: Record<string, any> | undefined,
  normUrl: (url: string) => string,
): MarketplaceEntry[] {
  if (!results.length) return results;
  const byUrl = new Map<string, any>(
    (configuredServers ?? [])
      .filter((m: any) => m.url && !m.command)
      .map((m: any) => [normUrl(m.url), m]),
  );
  return results.map((item) => {
    const configured = byUrl.get(normUrl(item.url));
    if (!configured) {
      return {
        ...item,
        server_id: null,
        server_name: null,
        enabled: false,
        state: "available",
        tool_count: 0,
      };
    }
    const st = mcpStateMap?.[configured.name];
    return {
      ...item,
      server_id: configured.id,
      server_name: configured.name,
      enabled: Boolean(configured.enabled),
      state: configured.enabled ? (st?.state ?? "connecting") : "off",
      tool_count: typeof st?.tools === "number" ? st.tools : 0,
      detail: st?.detail ? String(st.detail) : "",
    };
  });
}

/** Return sorted tools belonging to a given MCP server name. */
export function toolsForServer(tools: any[] | undefined, serverName: string): any[] {
  if (!serverName) return [];
  return (tools ?? [])
    .filter((t: any) => t?.spa?.source === serverName)
    .sort((a: any, b: any) =>
      String(a.remote_name || a.name).localeCompare(String(b.remote_name || b.name)),
    );
}

/** Filter a server's tools by name, remote name, or description. */
export function filterTools(tools: any[], query: string): any[] {
  const q = query.trim().toLowerCase();
  if (!q) return tools;
  return tools.filter((t: any) => {
    const text = `${t.remote_name ?? ""} ${t.name ?? ""} ${t.description ?? ""}`.toLowerCase();
    return text.includes(q);
  });
}

/** Extract display metadata for a tool's input schema properties. */
export function toolParams(tool: any): ToolParam[] {
  const schema = tool?.inputSchema;
  const props = schema && typeof schema === "object" ? schema.properties : null;
  if (!props || typeof props !== "object") return [];
  const req = new Set<string>(Array.isArray(schema.required) ? schema.required : []);
  return Object.entries(props).map(([name, raw]: [string, any]) => {
    const typ =
      typeof raw?.type === "string"
        ? raw.type
        : Array.isArray(raw?.type)
          ? raw.type.join("|")
          : Array.isArray(raw?.anyOf)
            ? raw.anyOf.map((x: any) => x?.type).filter(Boolean).join("|") || "any"
            : "any";
    return {
      name,
      type: typ,
      required: req.has(name),
      description: typeof raw?.description === "string" ? raw.description : "",
    };
  });
}

/** Match an `mcp.connect` or `mcp.sign_in` event to a configured/draft row id, never by name. */
export function findServerRowForEvent(
  servers: readonly { id: string; url?: string; command?: string; [key: string]: unknown }[],
  signInMap: Record<string, SignInState>,
  event: { connect_id?: string; server_id?: string; url?: string; [key: string]: unknown },
  normUrl: (url: string) => string,
): string | null {
  if (event.connect_id) {
    const byConnect = Object.entries(signInMap).find(([, st]) => st.connect_id === event.connect_id);
    if (byConnect) return byConnect[0];
  }
  if (event.server_id) {
    const byId = servers.find((s) => s.id === event.server_id);
    if (byId) return byId.id;
  }
  if (event.url) {
    const wanted = normUrl(event.url);
    const byUrl = servers.find((s) => !s.command && s.url && normUrl(s.url) === wanted);
    if (byUrl) return byUrl.id;
  }
  return null;
}

/** Apply an incoming `mcp.connect` or `mcp.sign_in` event to the row-id keyed state map. */
export function applySignInEvent(
  signInMap: Record<string, SignInState>,
  rowId: string,
  event: { state: string; detail?: string; connect_id?: string },
): Record<string, SignInState> {
  const next = { ...signInMap };
  if (event.state === "done" || event.state === "cancelled") {
    delete next[rowId];
  } else {
    next[rowId] = {
      state: event.state,
      ...(event.detail ? { detail: event.detail } : {}),
      ...(event.connect_id ? { connect_id: event.connect_id } : {}),
    };
  }
  return next;
}

/** Merge the RPC reply of `mcp.connect` / `mcp.sign_in` without overwriting a faster event. */
export function applyConnectReply(
  signInMap: Record<string, SignInState>,
  rowId: string,
  initialState: string,
  connectId: string | undefined,
): Record<string, SignInState> {
  const cur = signInMap[rowId];
  if (cur?.state !== initialState || cur?.connect_id) return signInMap;
  return {
    ...signInMap,
    [rowId]: { state: initialState, ...(connectId ? { connect_id: connectId } : {}) },
  };
}

/** Share one in-flight run across concurrent callers; extra wishes cause at most one trailing run.
 * Errors never block later calls. */
export function createCoalescedLoader(run: () => Promise<void>): () => Promise<void> {
  let active: Promise<void> | null = null;
  let again = false;

  const pump = async (): Promise<void> => {
    do {
      again = false;
      try {
        await run();
      } catch {
        // Keep the loader usable after a failure; callers handle errors inside `run`.
      }
    } while (again);
  };

  return () => {
    if (active) {
      again = true;
      return active;
    }
    active = pump().finally(() => {
      active = null;
    });
    return active;
  };
}

/** Collapse bursts of events into one trailing callback. */
export function createDebouncedAction(
  run: () => void,
  delayMs: number,
): { schedule: () => void; cancel: () => void } {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return {
    schedule(): void {
      if (timer !== undefined) return;
      timer = setTimeout(() => {
        timer = undefined;
        run();
      }, delayMs);
    },
    cancel(): void {
      if (timer !== undefined) {
        clearTimeout(timer);
        timer = undefined;
      }
    },
  };
}
