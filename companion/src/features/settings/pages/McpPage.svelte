<script lang="ts">
  // MCP Marketplace + manual MCP server configuration (ADR-0011, ADR-0031, ADR-0068).
  // Your own servers come first, then one search box for the curated catalog and the MCP Registry.
  // Browsing the curated catalog works offline with zero network calls. Clicking Connect starts
  // an atomic browser sign-in or key verification; Registry search runs only when explicitly asked.
  import { onMount, tick } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import McpServerIcon from "../McpServerIcon.svelte";
  import {
    authModeLabel,
    catalogIdFor,
    credentialTarget,
    normalizeUrl,
    safeHttpsUrl,
    toolCountLabel,
    type MarketplaceCategory,
    type MarketplaceEntry,
    type MarketplaceCatalogResponse,
    type RegistrySearchResponse,
  } from "../mcpMarketplace";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const coreState = $derived(store.coreState);

  // ---- Marketplace state -----------------------------------------------------------------
  let categories = $state<MarketplaceCategory[]>([]);
  let catalog = $state<MarketplaceEntry[]>([]);
  let catalogLoaded = $state(false);
  let catalogError = $state("");
  let search = $state("");
  let activeCategory = $state("all");

  // Live connect progress keyed by normalized URL (survives between events & catalog refreshes)
  type LiveConnect = { state: string; detail?: string; connect_id?: string };
  let liveConnect = $state<Record<string, LiveConnect>>({});
  let openKeyCard = $state<string | null>(null);
  let keyValue = $state("");

  function showKeyCard(entry?: MarketplaceEntry) {
    keyValue = "";
    openKeyCard = entry ? credentialTarget(entry) : null;
  }
  let disconnecting = $state<Record<string, boolean>>({});

  // Opt-in official MCP Registry search state
  let registryQuery = $state("");
  let registrySearching = $state(false);
  let registryError = $state("");
  let registrySearched = $state(false);
  let registryHost = $state("registry.modelcontextprotocol.io");
  let registryResults = $state<MarketplaceEntry[]>([]);

  // ---- Manual / advanced servers state ---------------------------------------------------
  type Kind = "env" | "header";
  type SecretInfo = { env: string[]; header: string[]; signed_in: boolean };
  let secrets = $state<Record<string, SecretInfo>>({});
  let signIn = $state<Record<string, { state: string; detail?: string; connect_id?: string }>>({});
  let modes = $state<Record<string, "program" | "url">>({});
  let confirming = $state<Record<string, string>>({}); // server id -> host waiting for an OK
  let acknowledged = $state<Record<string, string>>({}); // server id -> host the user accepted
  let drafts = $state<Record<string, { key: string; value: string }>>({});
  let values = $state<Record<string, string>>({});
  let busy = $state("");
  let message = $state<Record<string, string>>({});
  let expanded = $state<Record<string, boolean>>({}); // server id -> its settings are open
  let toolsOpen = $state<Record<string, boolean>>({}); // server id -> its tools drawer is open
  let toolFilter = $state<Record<string, string>>({}); // server id -> search query in tools drawer
  let showAllServers = $state(false);
  const SERVERS_SHOWN = 5;

  type ToolParam = { name: string; type: string; required: boolean; description: string };

  function serverTools(serverName: string): any[] {
    if (!serverName) return [];
    return (store.tools ?? [])
      .filter((t: any) => t?.spa?.source === serverName)
      .sort((a: any, b: any) =>
        String(a.remote_name || a.name).localeCompare(String(b.remote_name || b.name)),
      );
  }

  function filteredServerTools(serverId: string, serverName: string): any[] {
    const all = serverTools(serverName);
    const q = (toolFilter[serverId] ?? "").trim().toLowerCase();
    if (!q) return all;
    return all.filter((t: any) => {
      const text = `${t.remote_name ?? ""} ${t.name ?? ""} ${t.description ?? ""}`.toLowerCase();
      return text.includes(q);
    });
  }

  function toolParams(tool: any): ToolParam[] {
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

  async function toggleTools(m: any): Promise<void> {
    const next = !toolsOpen[m.id];
    toolsOpen[m.id] = next;
    if (next) {
      await store.loadTools().catch(() => {});
    }
  }

  async function inspectEntryTools(entry: MarketplaceEntry): Promise<void> {
    if (!entry.server_id) return;
    const idx = s.mcp_servers.findIndex((m: any) => m.id === entry.server_id);
    if (idx >= SERVERS_SHOWN) showAllServers = true;
    toolsOpen[entry.server_id] = true;
    await store.loadTools().catch(() => {});
    await tick();
    document.getElementById(`mcp-tools-${entry.server_id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  const saved = $derived.by(() => {
    try {
      return new Map<string, any>((JSON.parse(store.original).mcp_servers ?? []).map((m: any) => [m.id, m]));
    } catch {
      return new Map<string, any>();
    }
  });

  const connectedCount = $derived(
    s.mcp_servers.filter((m: any) => m.enabled && coreState?.mcp?.[m.name]?.state === "connected").length,
  );
  const shownServers = $derived(showAllServers ? s.mcp_servers : s.mcp_servers.slice(0, SERVERS_SHOWN));

  const filteredCatalog = $derived.by(() => {
    const q = search.trim().toLowerCase();
    return catalog.filter((entry) => {
      if (activeCategory !== "all" && entry.category !== activeCategory) return false;
      if (!q) return true;
      const haystack = `${entry.name} ${entry.host} ${entry.description} ${entry.category} ${authModeLabel(entry.auth_mode)}`.toLowerCase();
      return haystack.includes(q);
    }).sort((a, b) => (q ? Number(b.name.toLowerCase().includes(q)) - Number(a.name.toLowerCase().includes(q)) : 0));
  });
  // A search shows every match together. Browsing keeps what SPA can't connect yet out of the way.
  const browsing = $derived(!search.trim());
  const shownCatalog = $derived(browsing ? filteredCatalog.filter((e) => !isUnsupported(e)) : filteredCatalog);
  const unsupportedCatalog = $derived(browsing ? filteredCatalog.filter(isUnsupported) : []);

  function isUnsupported(entry: MarketplaceEntry): boolean {
    return entry.auth_mode === "unsupported" && !entry.server_id;
  }

  function entryState(entry: MarketplaceEntry): string {
    const norm = normalizeUrl(entry.url);
    const live = liveConnect[norm];
    if (live?.state === "waiting" || live?.state === "connecting") return live.state;
    if (live?.state === "failed") return "error";
    if (entry.server_name) {
      const st = coreState?.mcp?.[entry.server_name];
      if (!entry.enabled) return "off";
      if (st?.state) return st.state;
    }
    return entry.state;
  }

  function entryToolCount(entry: MarketplaceEntry): number {
    if (entry.server_name) {
      const st = coreState?.mcp?.[entry.server_name];
      if (typeof st?.tools === "number") return st.tools;
    }
    return entry.tool_count ?? 0;
  }

  function entryDetail(entry: MarketplaceEntry): string {
    const norm = normalizeUrl(entry.url);
    const live = liveConnect[norm];
    if (live?.state === "failed" && live.detail) return live.detail;
    if (entry.server_name) {
      const st = coreState?.mcp?.[entry.server_name];
      if (st?.state === "error" && st.detail) return String(st.detail);
    }
    return entry.detail || "";
  }

  function entryConnectId(entry: MarketplaceEntry): string | null {
    const norm = normalizeUrl(entry.url);
    return liveConnect[norm]?.connect_id ?? entry.connect_id ?? null;
  }

  let catalogRequest = 0;
  async function loadCatalog(): Promise<void> {
    const request = ++catalogRequest;
    try {
      const res = await core.request<MarketplaceCatalogResponse>("mcp.catalog");
      if (request !== catalogRequest) return;
      categories = res.categories ?? [];
      catalog = res.servers ?? [];
      catalogError = "";
      // Keep registry results' connection status in sync when catalog refreshes
      if (registryResults.length) {
        const byUrl = new Map<string, any>(
          (s?.mcp_servers ?? [])
            .filter((m: any) => m.url && !m.command)
            .map((m: any) => [normalizeUrl(m.url), m]),
        );
        registryResults = registryResults.map((item) => {
          const configured = byUrl.get(normalizeUrl(item.url));
          if (!configured) {
            return { ...item, server_id: null, server_name: null, enabled: false, state: "available", tool_count: 0 };
          }
          const st = coreState?.mcp?.[configured.name];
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
    } catch (e) {
      if (request === catalogRequest) catalogError = String((e as Error).message ?? e);
    } finally {
      if (request === catalogRequest) catalogLoaded = true;
    }
  }

  async function refreshConnections(): Promise<void> {
    // Registry rows derive their connection status from the latest settings and tool counts.
    await Promise.all([store.refresh(), refreshState(), loadSecrets(), store.loadTools().catch(() => {})]);
    await loadCatalog();
  }

  async function connectEntry(entry: MarketplaceEntry, secretValue = ""): Promise<void> {
    if (entry.auth_mode === "unsupported") return;
    if (entry.auth_mode === "api_key" && openKeyCard !== credentialTarget(entry)) return;
    const norm = normalizeUrl(entry.url);
    const initialState = entry.auth_mode === "oauth" ? "waiting" : "connecting";
    liveConnect[norm] = { state: initialState };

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
      params.secret = secretValue;
      showKeyCard();
    }

    try {
      const res = await core.request<{ started: boolean; already_waiting?: boolean; connect_id?: string; state?: string }>(
        "mcp.connect",
        params,
      );
      // A fast connection can finish and publish its event before the RPC reply.
      if (liveConnect[norm]?.state === initialState && !liveConnect[norm]?.connect_id) {
        liveConnect[norm] = { state: res.state ?? initialState, connect_id: res.connect_id };
      }
    } catch (e) {
      liveConnect[norm] = { state: "failed", detail: String((e as Error).message ?? e) };
    }
  }

  async function cancelEntry(entry: MarketplaceEntry): Promise<void> {
    const norm = normalizeUrl(entry.url);
    const connect_id = entryConnectId(entry);
    try {
      await core.request("mcp.cancel_connect", {
        ...(connect_id ? { connect_id } : {}),
        url: entry.url,
      });
    } catch {
      /* best effort */
    }
    delete liveConnect[norm];
  }

  async function disconnectEntry(entry: MarketplaceEntry): Promise<void> {
    if (!entry.server_id) return;
    const sid = entry.server_id;
    disconnecting[sid] = true;
    try {
      await core.request("mcp.disconnect", { server: sid });
      delete liveConnect[normalizeUrl(entry.url)];
      await refreshConnections();
      store.flash(`Disconnected ${entry.name}`);
    } catch (e) {
      liveConnect[normalizeUrl(entry.url)] = {
        state: "failed",
        detail: String((e as Error).message ?? e),
      };
    } finally {
      delete disconnecting[sid];
    }
  }

  async function runRegistrySearch(e?: Event): Promise<void> {
    e?.preventDefault();
    const q = registryQuery.trim();
    if (q.length < 3) {
      registryError = "Enter at least 3 characters to search the official MCP Registry.";
      return;
    }
    registrySearching = true;
    registryError = "";
    try {
      const res = await core.request<RegistrySearchResponse>("mcp.registry_search", { query: q });
      showKeyCard();
      registryResults = res.servers ?? [];
      registrySearched = true;
      try {
        registryHost = new URL(res.registry).hostname;
      } catch {
        registryHost = "registry.modelcontextprotocol.io";
      }
    } catch (err) {
      registryError = String((err as Error).message ?? err);
    } finally {
      registrySearching = false;
    }
  }

  // ---- Manual server helpers -------------------------------------------------------------
  function host(url: string): string {
    try {
      return new URL(url.trim()).hostname.replace(/^\[|\]$/g, "").toLowerCase();
    } catch {
      return "";
    }
  }
  function isLoopback(h: string): boolean {
    return h === "localhost" || h.endsWith(".localhost") || h === "::1" || /^127\.\d+\.\d+\.\d+$/.test(h);
  }
  const remoteHost = (m: any) => (m.url && !m.command && host(m.url) && !isLoopback(host(m.url)) ? host(m.url) : "");
  const mode = (m: any) => modes[m.id] ?? (m.url && !m.command ? "url" : "program");

  function urlProblem(m: any): string {
    if (!m.url || m.command) return "";
    const h = host(m.url);
    if (!h || !/^https?:\/\//i.test(m.url.trim())) return "Use an http:// or https:// address.";
    if (/^http:/i.test(m.url.trim()) && !isLoopback(h)) return `${h} is not this computer, so its address must start with https://.`;
    return "";
  }

  // A remote server connects only after the user said yes to its host, once.
  function needsOk(m: any): boolean {
    const h = remoteHost(m);
    if (!h) return false;
    const before = saved.get(m.id);
    const wasOn = before && before.enabled && remoteHost(before) === h;
    return !wasOn && acknowledged[m.id] !== h;
  }
  function setEnabled(m: any, on: boolean): void {
    if (on && needsOk(m)) confirming[m.id] = remoteHost(m);
    else m.enabled = on;
  }
  function urlChanged(m: any): void {
    if (m.enabled && needsOk(m)) {
      m.enabled = false;
      confirming[m.id] = remoteHost(m);
    }
  }
  function accept(m: any): void {
    acknowledged[m.id] = confirming[m.id];
    delete confirming[m.id];
    m.enabled = true;
  }

  function setMode(m: any, to: "program" | "url"): void {
    modes[m.id] = to;
    if (to === "url") {
      m.command = "";
      m.args = [];
    } else {
      m.url = "";
      m.auth = "none";
    }
  }

  async function loadSecrets(): Promise<void> {
    secrets = await core.request("mcp.secrets").catch(() => ({}));
  }
  async function refreshState(): Promise<void> {
    store.coreState = await core.request("state.get").catch(() => store.coreState);
  }

  async function setValue(m: any, kind: Kind, key: string, value: string): Promise<boolean> {
    busy = `${m.id}/${kind}/${key}`;
    try {
      await core.request("mcp.set_secret", { server: m.id, kind, key, value });
      await loadSecrets();
      message[m.id] = "";
      return true;
    } catch (e) {
      message[m.id] = String((e as Error).message);
      return false;
    } finally {
      busy = "";
    }
  }

  async function addKey(m: any, kind: Kind): Promise<void> {
    const d = drafts[`${m.id}/${kind}`];
    const key = d?.key.trim() ?? "";
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    if (!key || !d.value || list.includes(key)) return;
    if (await setValue(m, kind, key, d.value)) {
      list.push(key);
      drafts[`${m.id}/${kind}`] = { key: "", value: "" };
    }
  }

  async function removeKey(m: any, kind: Kind, i: number): Promise<void> {
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    list.splice(i, 1);
  }

  async function startSignIn(m: any): Promise<void> {
    signIn[m.name] = { state: "waiting" };
    try {
      const res = await core.request<{ connect_id?: string }>("mcp.sign_in", { server: m.id });
      if (signIn[m.name]?.state === "waiting" && !signIn[m.name]?.connect_id) {
        signIn[m.name] = { state: "waiting", connect_id: res?.connect_id };
      }
    } catch (e) {
      signIn[m.name] = { state: "failed", detail: String((e as Error).message) };
    }
  }
  async function cancelManualSignIn(m: any): Promise<void> {
    const attempt = signIn[m.name];
    await core.request("mcp.cancel_connect", { server: m.id, connect_id: attempt?.connect_id }).catch(() => {});
    if (signIn[m.name] === attempt) delete signIn[m.name];
  }
  async function signOut(m: any): Promise<void> {
    await core.request("mcp.sign_out", { server: m.id }).catch(() => {});
    delete signIn[m.name];
    await loadSecrets();
  }

  async function addServer(): Promise<void> {
    const id = crypto.randomUUID();
    expanded[id] = true;
    showAllServers = true;
    s.mcp_servers.push({
      id,
      name: `server${s.mcp_servers.length + 1}`,
      command: "",
      args: [],
      url: "",
      enabled: true,
      trusted_for_auto: false,
      env_keys: [],
      header_keys: [],
      auth: "none",
    });
    await tick();
    const name = document.getElementById(`mcp-name-${id}`) as HTMLInputElement | null;
    name?.focus();
    name?.select();
  }

  /** The web view opens no new windows, so the core opens the page in the user's browser. */
  async function openLink(e: MouseEvent): Promise<void> {
    e.preventDefault();
    const url = (e.currentTarget as HTMLAnchorElement).href;
    try {
      await core.request("mcp.open_link", { url });
    } catch (err) {
      store.flash(`Could not open ${url}: ${String((err as Error).message ?? err)}`);
    }
  }

  function clearRegistry(): void {
    registryResults = [];
    registrySearched = false;
    registryError = "";
  }

  /** What one of your servers is doing, in a word or two. */
  function serverStatus(m: any): { label: string; tone: string } {
    const st = coreState?.mcp?.[m.name];
    if (!saved.has(m.id)) return { label: "not saved yet", tone: "warn" };
    if (!m.enabled) return { label: "off", tone: "" };
    if (st?.state === "connected" && st.tools > 0) return { label: toolCountLabel(st.tools), tone: "ok" };
    return { label: STATE[st?.state] ?? "not started", tone: TONE[st?.state] ?? "" };
  }

  onMount(() => {
    void loadCatalog();
    void loadSecrets();
    void store.loadTools().catch(() => {});
    return core.onEvent((method, p: any) => {
      if (method === "mcp.connect" && p?.url) {
        const norm = normalizeUrl(String(p.url));
        if (p.state === "done") {
          delete liveConnect[norm];
          void refreshConnections();
          store.flash(`Connected ${p.name || p.host || "server"}`);
        } else if (p.state === "cancelled") {
          delete liveConnect[norm];
          void loadCatalog();
        } else {
          liveConnect[norm] = { state: String(p.state), detail: p.detail, connect_id: p.connect_id };
        }
      }
      if (method === "mcp.sign_in") {
        if (p.state === "cancelled") {
          delete signIn[p.server];
        } else {
          signIn[p.server] = { state: p.state, detail: p.detail, connect_id: p.connect_id };
        }
        if (p.state === "done") {
          void loadSecrets();
          void loadCatalog();
        }
      }
      if (method === "settings.changed") {
        void loadSecrets();
        void loadCatalog();
      }
      if (method === "mcp.connected" || method === "mcp.error" || method === "mcp.tools_changed") {
        void Promise.all([refreshState(), store.loadTools().catch(() => {})]).then(() => loadCatalog());
      }
      if (method === "mcp.icon") {
        void refreshState();
      }
    });
  });

  const STATE: Record<string, string> = {
    connected: "connected",
    reconnecting: "reconnecting",
    error: "error",
    sign_in: "sign in needed",
  };
  const TONE: Record<string, string> = {
    connected: "ok",
    reconnecting: "warn",
    error: "bad",
    sign_in: "warn",
  };
</script>

{#snippet docsLink(entry: MarketplaceEntry)}
  {@const url = safeHttpsUrl(entry.source_url)}
  {#if url}
    <a class="doc-link" href={url} title={url} aria-label={`Docs of ${entry.name}, opens in your browser`} onclick={openLink}>Docs ↗</a>
  {:else}
    <span></span>
  {/if}
{/snippet}

{#snippet marketplaceCard(entry: MarketplaceEntry)}
  {@const st = entryState(entry)}
  {@const tools = entryToolCount(entry)}
  {@const detail = entryDetail(entry)}
  {@const keyOpen = openKeyCard === credentialTarget(entry)}
  {@const safeKeyUrl = safeHttpsUrl(entry.key_url)}
  <article class="mkt-card" class:connected={st === "connected"} class:waiting={st === "waiting" || st === "connecting"} class:errored={st === "error"}>
    <div class="mkt-head">
      <McpServerIcon
        name={entry.name}
        catalogId={catalogIdFor(entry.url, catalog)}
        iconData={entry.server_name ? (coreState?.mcp?.[entry.server_name]?.icon_data ?? null) : null}
        unchecked={entry.unverified}
      />
      <div class="mkt-title">
        <b>{entry.name}</b>
        <span class="mono host">{entry.host}</span>
      </div>
      {#if st === "connected"}
        {#if tools > 0 && entry.server_id}
          <button
            type="button"
            class="chip ok tools-toggle"
            title="View all tools from this server"
            onclick={() => inspectEntryTools(entry)}
          >{toolCountLabel(tools)}</button>
        {:else}
          <span class="chip ok">{toolCountLabel(tools)}</span>
        {/if}
      {:else if st === "waiting"}
        <span class="chip warn">Waiting</span>
      {:else if st === "connecting" || st === "reconnecting"}
        <span class="chip warn">{st === "reconnecting" ? "Reconnecting" : "Connecting"}</span>
      {:else if st === "sign_in"}
        <span class="chip warn">Sign in needed</span>
      {:else if st === "error"}
        <span class="chip bad">Error</span>
      {:else if st === "off"}
        <span class="chip">Off</span>
      {:else if entry.auth_mode === "unsupported"}
        <span class="chip">Not supported yet</span>
      {:else if entry.auth_mode !== "oauth"}
        <span class="chip mode">{authModeLabel(entry.auth_mode)}</span>
      {/if}
    </div>

    <p class="mkt-desc">{entry.description}</p>

    {#if entry.unverified}
      <div class="mkt-meta"><span class="chip warn">Not checked by SPA</span></div>
    {/if}

    {#if st === "waiting"}
      <div class="mkt-status warn" role="status" aria-live="polite">
        <span class="led wait" aria-hidden="true"></span>
        <span>Waiting for you to sign in at <b>{entry.host}</b> in your browser…</span>
        <button type="button" class="ghost" onclick={() => cancelEntry(entry)}>Cancel</button>
      </div>
    {:else if st === "connecting"}
      <div class="mkt-status warn" role="status" aria-live="polite">
        <span class="led wait" aria-hidden="true"></span>
        <span>Connecting to <b>{entry.host}</b>…</span>
        <button type="button" class="ghost" onclick={() => cancelEntry(entry)}>Cancel</button>
      </div>
    {:else if st === "connected"}
      <div class="mkt-actions">
        {@render docsLink(entry)}
        <button
          type="button"
          class="ghost"
          disabled={Boolean(entry.server_id && disconnecting[entry.server_id])}
          onclick={() => disconnectEntry(entry)}
        >{entry.server_id && disconnecting[entry.server_id] ? "Disconnecting…" : "Disconnect"}</button>
      </div>
    {:else if st === "sign_in"}
      <p class="mkt-note warn">Sign in again to keep using {entry.name}.</p>
      <div class="mkt-actions">
        {@render docsLink(entry)}
        <button type="button" class="primary" onclick={() => connectEntry(entry)}>Sign in again</button>
        {#if entry.server_id}
          <button type="button" class="ghost" onclick={() => disconnectEntry(entry)}>Disconnect</button>
        {/if}
      </div>
    {:else if st === "error"}
      <p class="mkt-note err" role="alert">{detail || `Could not connect to ${entry.host}.`}</p>
      {#if entry.auth_mode === "api_key" && keyOpen}
        <form
          class="key-connect"
          onsubmit={(e) => {
            e.preventDefault();
            void connectEntry(entry, keyValue);
          }}
        >
          <div class="key-connect-head">
            <label for={`key-${entry.id}`}>{entry.key_label || "API key"}</label>
            {#if safeKeyUrl}
              <a class="doc-link" href={safeKeyUrl} onclick={openLink}>Create key ↗</a>
            {/if}
          </div>
          <input
            id={`key-${entry.id}`}
            type="password"
            autocomplete="off"
            placeholder={`Paste ${entry.key_label || "API key"}`}
            bind:value={keyValue}
          />
          <div class="key-connect-actions">
            <button type="button" class="ghost" onclick={() => { showKeyCard(); delete liveConnect[normalizeUrl(entry.url)]; }}>Cancel</button>
            <button type="submit" class="primary" disabled={!keyValue.trim()}>Connect</button>
          </div>
        </form>
      {:else}
        <div class="mkt-actions">
          {@render docsLink(entry)}
          {#if entry.auth_mode === "api_key"}
            <button type="button" class="primary" onclick={() => showKeyCard(entry)}>Retry with key</button>
          {:else if entry.auth_mode !== "unsupported"}
            <button type="button" class="primary" onclick={() => connectEntry(entry)}>Retry</button>
          {/if}
          {#if entry.server_id}
            <button type="button" class="ghost" onclick={() => disconnectEntry(entry)}>Disconnect</button>
          {/if}
        </div>
      {/if}
    {:else if entry.auth_mode === "unsupported"}
      <p class="mkt-note muted">{entry.unsupported_reason || "Not supported for one-click Connect yet."}</p>
      <div class="mkt-actions">{@render docsLink(entry)}</div>
    {:else if entry.auth_mode === "api_key"}
      {#if keyOpen}
        <form
          class="key-connect"
          onsubmit={(e) => {
            e.preventDefault();
            void connectEntry(entry, keyValue);
          }}
        >
          <div class="key-connect-head">
            <label for={`key-${entry.id}`}>{entry.key_label || "API key"}</label>
            {#if safeKeyUrl}
              <a class="doc-link" href={safeKeyUrl} onclick={openLink}>Create key ↗</a>
            {/if}
          </div>
          <input
            id={`key-${entry.id}`}
            type="password"
            autocomplete="off"
            placeholder={`Paste ${entry.key_label || "API key"}`}
            bind:value={keyValue}
          />
          <small class="muted">Stored encrypted for your Windows account and sent only to {entry.host}.</small>
          <div class="key-connect-actions">
            <button type="button" class="ghost" onclick={() => { showKeyCard(); }}>Cancel</button>
            <button type="submit" class="primary" disabled={!keyValue.trim()}>Connect</button>
          </div>
        </form>
      {:else}
        <div class="mkt-actions">
          {@render docsLink(entry)}
          <button type="button" class="primary" onclick={() => showKeyCard(entry)}>Enter key</button>
        </div>
      {/if}
    {:else}
      <div class="mkt-actions">
        {@render docsLink(entry)}
        <button
          type="button"
          class="primary"
          aria-label={`Connect ${entry.name} at ${entry.host}`}
          onclick={() => connectEntry(entry)}
        >Connect</button>
      </div>
    {/if}
  </article>
{/snippet}

{#snippet keys(m: any, kind: Kind)}
  {@const list = kind === "env" ? m.env_keys : m.header_keys}
  {@const set = secrets[m.id]?.[kind] ?? []}
  {@const draftKey = `${m.id}/${kind}`}
  <div class="keys span2">
    <div class="keys-head">
      <b>{kind === "env" ? "Environment variables" : "Headers"}</b>
      <small>{kind === "env" ? "For API keys and settings the program reads, such as GITHUB_TOKEN." : "Sent with every request, such as Authorization: Bearer …"} Values are kept encrypted for your Windows account and never shown again.</small>
    </div>
    {#if !saved.has(m.id)}
      <p class="note top">Save this server first, then add {kind === "env" ? "variables" : "headers"}.</p>
    {:else}
      <ul class="keylist">
        {#each list as key, i (key)}
          {@const k = `${m.id}/${kind}/${key}`}
          <li>
            <code>{key}</code>
            <input type="password" autocomplete="off" placeholder={set.includes(key) ? "saved · type to replace" : "not set"} bind:value={values[k]} aria-label={`Value of ${key}`} />
            <button class="ghost" disabled={!values[k] || busy === k} onclick={async () => { if (await setValue(m, kind, key, values[k])) values[k] = ""; }}>Save</button>
            <button class="ghost icon" aria-label={`Remove ${key}`} title="Remove" onclick={() => removeKey(m, kind, i)}><Icon name="trash" size={12} /></button>
          </li>
        {/each}
      </ul>
      <form class="keyadd" onsubmit={(e) => { e.preventDefault(); addKey(m, kind); }}>
        <input placeholder={kind === "env" ? "NAME" : "Header-Name"} bind:value={() => drafts[draftKey]?.key ?? "", (v) => (drafts[draftKey] = { value: drafts[draftKey]?.value ?? "", key: v })} aria-label="Name" />
        <input type="password" autocomplete="off" placeholder="value" bind:value={() => drafts[draftKey]?.value ?? "", (v) => (drafts[draftKey] = { key: drafts[draftKey]?.key ?? "", value: v })} aria-label="Value" />
        <button class="ghost" disabled={!drafts[draftKey]?.key?.trim() || !drafts[draftKey]?.value}><Icon name="plus" size={12} /> Add</button>
      </form>
    {/if}
  </div>
{/snippet}

<!-- 1. The servers SPA already has, with their settings (ADR-0031) -->
<section class="panel yours" aria-label="Your servers">
  <div class="panel-top">
    <h2><Icon name="plug" size={14} /> Your servers</h2>
    <div class="top-right">
      {#if connectedCount > 0}
        <span class="chip ok">{connectedCount} connected</span>
      {/if}
      <button type="button" class="primary" onclick={addServer}><Icon name="plus" size={12} /> Add custom server</button>
    </div>
  </div>
  {#if s.mcp_servers.length === 0}
    <p class="note top">No servers yet. Connect a service below, or add your own: a program on this computer or a server address.</p>
  {:else}
    <ul class="servers">
      {#each shownServers as m, i (m.id)}
        {@const st = coreState?.mcp?.[m.name]}
        {@const rh = remoteHost(m)}
        {@const problem = urlProblem(m)}
        {@const si = signIn[m.name]}
        {@const status = serverStatus(m)}
        {@const open = Boolean(expanded[m.id])}
        {@const showTools = Boolean(toolsOpen[m.id])}
        {@const canInspectTools = saved.has(m.id) && m.enabled && st?.state === "connected" && st.tools > 0}
        <li class="server" class:open>
          <div class="server-row">
            <McpServerIcon
              name={m.name || "New server"}
              catalogId={m.command ? null : catalogIdFor(m.url, catalog)}
              iconData={st?.icon_data ?? null}
            />
            <div class="server-title">
              <b class="name">{m.name || "New server"}</b>
              <span class="mono where">{mode(m) === "program" ? "Program on this computer" : rh ? rh : "URL on this computer"}</span>
            </div>
            {#if canInspectTools}
              <button
                type="button"
                class="chip ok tools-toggle"
                class:open={showTools}
                aria-expanded={showTools}
                aria-controls={`mcp-tools-${m.id}`}
                title="Show all tools exposed by this server"
                onclick={() => toggleTools(m)}
              >
                <span>{status.label}</span>
                <span class="chev" class:open={showTools}><Icon name="chevron" size={10} /></span>
              </button>
            {:else}
              <span class="chip {status.tone}">{status.label}</span>
            {/if}
            {#if m.enabled && st?.state === "sign_in" && saved.get(m.id)?.auth === "oauth" && si?.state !== "waiting"}
              <button type="button" class="primary" onclick={() => startSignIn(m)}>Sign in</button>
            {/if}
            <Switch on={m.enabled} set={(v) => setEnabled(m, v)} label={`Use ${m.name}`} />
            <button
              type="button"
              class="ghost edit"
              aria-expanded={open}
              aria-controls={`mcp-settings-${m.id}`}
              aria-label={`Settings of ${m.name || "new server"}`}
              onclick={() => (expanded[m.id] = !open)}
            >{open ? "Close" : "Edit"}</button>
          </div>

          {#if showTools && canInspectTools}
            {@const allTools = serverTools(m.name)}
            {@const visibleTools = filteredServerTools(m.id, m.name)}
            <div class="tools-drawer" id={`mcp-tools-${m.id}`}>
              <div class="tools-drawer-head">
                <b>Tools ({visibleTools.length}{visibleTools.length !== allTools.length ? ` of ${allTools.length}` : ""})</b>
                {#if allTools.length > 5}
                  <div class="search-box tools-search">
                    <Icon name="search" size={12} />
                    <input
                      type="search"
                      placeholder="Filter tools…"
                      aria-label={`Filter tools for ${m.name}`}
                      bind:value={toolFilter[m.id]}
                    />
                  </div>
                {/if}
                <button type="button" class="ghost small-btn" onclick={() => (toolsOpen[m.id] = false)}>Hide</button>
              </div>
              {#if allTools.length === 0}
                <p class="note">
                  {st?.state === "reconnecting" ? "Reconnecting to server…" : "No tools loaded yet."}
                  <button type="button" class="textbtn" onclick={() => refreshConnections()}>Refresh</button>
                </p>
              {:else if visibleTools.length === 0}
                <p class="note">No tools match "{toolFilter[m.id]}".</p>
              {:else}
                <ul class="tools-list">
                  {#each visibleTools as tool (tool.name)}
                    {@const params = toolParams(tool)}
                    <li class="tool-item" class:disabled={!tool.enabled}>
                      <div class="tool-head">
                        <code class="tool-name">{tool.remote_name || tool.name}</code>
                        <div class="tool-badges">
                          {#if !tool.enabled}
                            <span class="chip">Off</span>
                          {:else if tool.always_allow}
                            <span class="chip ok">Never ask</span>
                          {/if}
                        </div>
                      </div>
                      {#if tool.description}
                        <p class="tool-desc">{tool.description}</p>
                      {/if}
                      {#if params.length > 0}
                        <div class="tool-params" aria-label="Parameters">
                          {#each params as param (param.name)}
                            <span class="param-pill" class:req={param.required} title={param.description || param.type}>
                              <code>{param.name}{param.required ? "*" : ""}</code>
                              <span class="ptype">{param.type}</span>
                            </span>
                          {/each}
                        </div>
                      {/if}
                    </li>
                  {/each}
                </ul>
              {/if}
            </div>
          {/if}

          {#if confirming[m.id]}
            <div class="confirm" role="alert">
              <p><b>Connect to {confirming[m.id]}?</b> What SPA gives this server's tools, including text from your files or chats, leaves this computer and goes to {confirming[m.id]}. Only connect to services you trust.</p>
              <div class="confirm-actions">
                <button class="ghost" onclick={() => delete confirming[m.id]}>Cancel</button>
                <button class="primary" onclick={() => accept(m)}>Connect</button>
              </div>
            </div>
          {/if}
          {#if message[m.id]}<p class="note err">{message[m.id]}</p>{/if}
          {#if st?.detail && m.enabled && st.state !== "sign_in"}<p class="note" class:err={st.state === "error"}>{st.detail}</p>{/if}
          {#if si?.state === "failed" && !open}<p class="note err">{si.detail}</p>{/if}

          {#if open}
            <div class="server-settings" id={`mcp-settings-${m.id}`}>
            <div class="grid">
              <label>Name<input id={`mcp-name-${m.id}`} bind:value={m.name} /></label>
              <div class="howto">
                <span class="lbl-sm">Runs as</span>
                <div class="seg small" role="group" aria-label="How the server runs">
                  <button class:on={mode(m) === "program"} onclick={() => setMode(m, "program")}>Program</button>
                  <button class:on={mode(m) === "url"} onclick={() => setMode(m, "url")}>URL</button>
                </div>
              </div>

              {#if mode(m) === "program"}
                <label class="span2">Command<input bind:value={m.command} placeholder="npx" /></label>
                <label class="span2">Arguments <small>one per line</small>
                  <textarea rows="3" value={m.args.join("\n")} oninput={(e) => (m.args = e.currentTarget.value.split("\n").filter(Boolean))}></textarea></label>
                {@render keys(m, "env")}
              {:else}
                <label class="span2">URL <small>https:// for remote services; http:// only on this computer</small>
                  <input bind:value={m.url} onchange={() => urlChanged(m)} placeholder="https://mcp.example.com/mcp" class:bad={!!problem} /></label>
                {#if problem}<p class="note err span2">{problem}</p>{/if}
                {#if rh && !problem}
                  <p class="note remote-note span2"><Icon name="info" size={12} /> Remote: what SPA sends to this server's tools leaves this computer and goes to <b>{rh}</b>.</p>
                {/if}
                {@render keys(m, "header")}
                <div class="keys span2">
                  <div class="keys-head">
                    <b>Sign-in</b>
                    <small>For services that ask you to sign in with your account in the browser (OAuth).</small>
                  </div>
                  <div class="signin">
                    <div class="seg small" role="group" aria-label="Sign-in">
                      <button class:on={m.auth !== "oauth"} onclick={() => (m.auth = "none")}>None</button>
                      <button class:on={m.auth === "oauth"} onclick={() => (m.auth = "oauth")}>Sign in with browser</button>
                    </div>
                    {#if m.auth === "oauth"}
                      {#if !saved.has(m.id) || saved.get(m.id)?.auth !== "oauth" || saved.get(m.id)?.url !== m.url}
                        <span class="muted small">Save first, then sign in.</span>
                      {:else if secrets[m.id]?.signed_in}
                        <span class="chip ok">signed in</span>
                        <button class="ghost" onclick={() => signOut(m)}>Sign out</button>
                      {:else if si?.state === "waiting"}
                        <span class="chip warn">finish in your browser…</span>
                        <button class="ghost" onclick={() => cancelManualSignIn(m)}>Cancel</button>
                      {:else}
                        <button class="primary" onclick={() => startSignIn(m)}>Sign in</button>
                      {/if}
                    {/if}
                  </div>
                  {#if si?.state === "failed"}<p class="note err">{si.detail}</p>{/if}
                </div>
              {/if}

              <div class="inline span2">
                <Switch on={m.trusted_for_auto} set={(v) => (m.trusted_for_auto = v)} label="Trusted in Auto mode" />
                <span>Trusted in Auto mode <small>its tools have no risk level, so Auto mode asks before them unless you trust this server</small></span>
              </div>
            </div>
              <div class="row-end"><button type="button" class="ghost" onclick={() => { delete confirming[m.id]; delete expanded[m.id]; s.mcp_servers.splice(i, 1); }}><Icon name="trash" size={12} /> Remove server</button></div>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
    {#if s.mcp_servers.length > SERVERS_SHOWN}
      <button type="button" class="ghost more" aria-expanded={showAllServers} onclick={() => (showAllServers = !showAllServers)}>
        {showAllServers ? "Show fewer" : `Show all ${s.mcp_servers.length} servers`}
      </button>
    {/if}
  {/if}
</section>

<!-- 2. One search for the offline catalog and, only when asked, the official MCP Registry (ADR-0068) -->
<section class="panel marketplace" aria-label="Find a server">
  <div class="panel-top">
    <h2><Icon name="apps" size={14} /> Find a server</h2>
    <span class="chip">{catalog.length} services</span>
  </div>

  <div class="mkt-toolbar">
    <div class="search-box">
      <Icon name="search" size={12} />
      <input
        type="search"
        bind:value={search}
        placeholder="Search by name, such as email or calendar…"
        aria-label="Search services"
        onkeydown={(e) => { if (e.key === "Escape") search = ""; }}
      />
    </div>
    <button
      type="button"
      class="ghost"
      disabled={registrySearching || search.trim().length < 3}
      aria-describedby="registry-hint"
      onclick={() => { registryQuery = search.trim(); void runRegistrySearch(); }}
    ><Icon name="globe" size={12} /> {registrySearching ? "Searching…" : "Search MCP Registry"}</button>
  </div>
  <p class="note hint" id="registry-hint">
    Typing searches the list below, offline. <b>Search MCP Registry</b> sends your search (3 letters or more) to <code>{registryHost}</code>, the official public list.
  </p>

  {#if registryError}
    <div class="callout error top-gap" role="alert">
      <span class="glyph" aria-hidden="true">!</span>
      <span>{registryError}</span>
      <button type="button" class="ghost" onclick={() => runRegistrySearch()}>Retry</button>
    </div>
  {:else if registrySearched}
    <div class="results" role="region" aria-label="MCP Registry results">
      <div class="results-head">
        <h3 aria-live="polite">{registryResults.length === 0 ? "Nothing in the MCP Registry" : "From the MCP Registry"} for “{registryQuery.trim()}”</h3>
        <button type="button" class="ghost" onclick={clearRegistry}>Close</button>
      </div>
      {#if registryResults.length === 0}
        <p class="note top">SPA shows only remote servers with an https:// address.</p>
      {:else}
        <p class="note top">Anyone can publish here and SPA has not checked these. Connect only to ones you trust.</p>
        <div class="mkt-grid">
          {#each registryResults as entry (entry.id)}
            {@render marketplaceCard(entry)}
          {/each}
        </div>
      {/if}
    </div>
  {/if}

  <div class="cat-bar" role="group" aria-label="Filter by category">
    {#each [{ id: "all", label: "All" }, ...categories] as cat (cat.id)}
      <button
        type="button"
        class="cat-btn"
        class:on={activeCategory === cat.id}
        aria-pressed={activeCategory === cat.id}
        onclick={() => (activeCategory = cat.id)}
      >{cat.label}</button>
    {/each}
  </div>

  {#if catalogError}
    <div class="callout error top-gap" role="alert">
      <span class="glyph" aria-hidden="true">!</span>
      <span>Could not load the list of services: {catalogError}</span>
      <button type="button" class="ghost" onclick={() => loadCatalog()}>Retry</button>
    </div>
  {:else if !catalogLoaded}
    <p class="note">Loading services…</p>
  {:else if filteredCatalog.length === 0}
    <div class="mkt-empty">
      <p class="note top">No service in the list matches “{search.trim()}”{activeCategory === "all" ? "" : " in this category"}.</p>
      <div class="mkt-empty-actions">
        <button type="button" class="ghost" onclick={() => { search = ""; activeCategory = "all"; }}>Show all services</button>
      </div>
    </div>
  {:else}
    <p class="note hint">SPA asks before it uses a new server's tools. What it sends them leaves this computer and goes to the address on the card.</p>
    {#if shownCatalog.length > 0}
      <div class="mkt-grid">
        {#each shownCatalog as entry (entry.id)}
          {@render marketplaceCard(entry)}
        {/each}
      </div>
    {/if}
    {#if unsupportedCatalog.length > 0}
      <details class="later">
        <summary>Not supported yet ({unsupportedCatalog.length})</summary>
        <p class="note top">These services have a server of their own, but SPA can't sign in to it yet. Each card says why.</p>
        <div class="mkt-grid">
          {#each unsupportedCatalog as entry (entry.id)}
            {@render marketplaceCard(entry)}
          {/each}
        </div>
      </details>
    {/if}
    <p class="note legal">Names and icons belong to their owners. They show which service a server is for; SPA is not affiliated with them.</p>
  {/if}
</section>

<style>
  .servers { list-style: none; margin: 12px 0 0; padding: 0; border-top: 2px solid var(--cream); }
  .server { padding: 10px 0; border-bottom: 2px solid var(--cream); }
  .server-row { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .server-title { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
  .server-title .name { font-size: 13.5px; color: var(--navy); line-height: 1.25; }
  .server-title .where { color: var(--muted); overflow-wrap: anywhere; }
  .edit { min-width: 62px; }
  .server-settings { margin-top: 12px; padding: 14px; background: var(--paper); border: 2px solid var(--line); }
  .tools-toggle {
    display: inline-flex; align-items: center; gap: 5px; cursor: pointer;
    min-height: 24px !important; padding: 2px 8px; box-shadow: none;
  }
  .tools-toggle:hover { filter: brightness(0.96); box-shadow: none; }
  .tools-toggle:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }
  .chev { display: inline-grid; place-items: center; transition: transform 120ms ease-out; }
  .chev.open { transform: rotate(180deg); }
  .tools-drawer {
    margin-top: 10px; padding: 12px 14px;
    background: var(--paper); border: 2px solid var(--line-strong);
  }
  .tools-drawer-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .tools-drawer-head b { font-size: 13px; color: var(--navy); }
  .tools-search { flex: 1 1 180px; max-width: 280px; }
  .tools-search input { padding: 4px 0; font-size: 12.5px; }
  .small-btn { min-height: 26px !important; padding: 2px 10px; font-size: 12px; }
  .tools-list {
    list-style: none; margin: 0; padding: 0;
    display: grid; gap: 8px;
    max-height: 360px; overflow-y: auto;
  }
  .tool-item {
    padding: 9px 11px; background: var(--surface-raised); border: 2px solid var(--line);
    display: flex; flex-direction: column; gap: 5px;
  }
  .tool-item.disabled { opacity: 0.65; }
  .tool-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .tool-name { font-size: 12.5px; font-weight: 700; color: var(--navy); overflow-wrap: anywhere; }
  .tool-badges { display: flex; align-items: center; gap: 6px; }
  .tool-desc { margin: 0; font-size: 12px; line-height: 1.45; color: var(--ink); white-space: pre-line; }
  .tool-params { display: flex; flex-wrap: wrap; gap: 5px; padding-top: 2px; }
  .param-pill {
    display: inline-flex; align-items: baseline; gap: 4px;
    padding: 1px 6px; font-size: 11px;
    background: var(--cream); border: 1px solid var(--line-strong); color: var(--navy);
  }
  .param-pill.req { border-color: var(--navy); background: var(--gold-soft); }
  .param-pill code { font-size: 11px; font-weight: 650; }
  .ptype { color: var(--muted); font-size: 10.5px; }
  .more { margin-top: 10px; }

  .mkt-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 12px; }
  .hint { margin-top: 8px; }
  .results { margin-top: 14px; padding: 12px 14px 14px; border: 2px solid var(--line-strong); background: var(--paper); }
  .results-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .results-head h3 { margin: 0; font-size: 13.5px; color: var(--navy); overflow-wrap: anywhere; }
  .later { margin-top: 18px; }
  .later summary { cursor: pointer; width: fit-content; padding: 4px 0; font-size: 13px; font-weight: 700; color: var(--navy); }
  .later summary:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }
  .legal { margin-top: 16px; }
  .search-box {
    display: flex; align-items: center; gap: 8px; flex: 1 1 240px; min-width: 0;
    padding: 0 10px; background: var(--surface-raised); border: 2px solid var(--line-strong); color: var(--muted);
  }
  .search-box:focus-within { border-color: var(--navy); color: var(--navy); }
  .search-box input {
    flex: 1; min-width: 0; border: 0; background: transparent; padding: 6px 0;
    box-shadow: none; color: var(--ink); font-size: 13px;
  }
  .search-box input:focus { outline: none; box-shadow: none; }

  .cat-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
  .cat-btn {
    min-height: 28px !important; padding: 3px 10px;
    border: 2px solid var(--line); background: var(--cream); color: var(--navy);
    font-size: 11.5px; font-weight: 650; box-shadow: none;
  }
  .cat-btn:hover:not(.on) { border-color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .cat-btn.on { background: var(--navy); border-color: var(--navy); color: var(--cream); box-shadow: none; }
  .cat-btn:focus-visible { outline: 2px solid var(--gold); outline-offset: 1px; }

  .mkt-grid {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px;
    margin-top: 14px;
  }
  .mkt-card {
    display: flex; flex-direction: column; gap: 8px; min-width: 0;
    padding: 12px 14px; background: var(--surface-raised);
    border: 2px solid var(--line); box-shadow: var(--shadow-sm);
  }
  .mkt-card.connected { border-color: var(--ok); }
  .mkt-card.waiting { border-color: var(--gold); background: var(--surface); }
  .mkt-card.errored { border-color: var(--dest); }

  .mkt-head { display: flex; align-items: flex-start; gap: 10px; min-width: 0; }
  .mkt-title { display: flex; flex-direction: column; gap: 1px; flex: 1; min-width: 0; }
  .mkt-title b { font-size: 13.5px; color: var(--navy); line-height: 1.25; }
  .mkt-title .host { font-size: 11px; color: var(--muted); overflow-wrap: anywhere; }
  .chip.mode { text-transform: none; letter-spacing: 0; font-weight: 650; }

  .mkt-desc { margin: 0; font-size: 12.5px; line-height: 1.45; color: var(--ink); flex: 1; }
  .mkt-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 11.5px; color: var(--muted); }

  .mkt-status {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    padding: 8px 10px; border: 2px solid var(--gold); background: var(--warn-soft);
    color: var(--warn-ink); font-size: 12px; line-height: 1.4;
  }
  .mkt-status span:nth-child(2) { flex: 1; min-width: 120px; }

  .mkt-note { margin: 0; font-size: 12px; line-height: 1.45; }
  .mkt-note.err { color: var(--dest); }
  .mkt-note.warn { color: var(--warn-ink); }

  .mkt-actions {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    padding-top: 6px; border-top: 2px solid var(--cream);
  }
  .doc-link {
    font-size: 12px; font-weight: 650; color: var(--navy); text-decoration: underline;
    text-decoration-thickness: 2px; text-underline-offset: 2px; text-decoration-color: var(--line-strong);
  }
  .doc-link:hover { text-decoration-color: var(--gold); }
  .doc-link:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }

  .key-connect {
    display: flex; flex-direction: column; gap: 8px;
    padding-top: 8px; border-top: 2px solid var(--cream);
  }
  .key-connect input { width: 100%; }
  .key-connect-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .key-connect-head label { font-size: 12px; font-weight: 700; color: var(--navy); }
  .key-connect-actions { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }

  .mkt-empty { margin-top: 14px; padding: 14px; border: 2px dashed var(--line-strong); background: var(--paper); display: grid; gap: 10px; }
  .mkt-empty-actions { display: flex; gap: 8px; flex-wrap: wrap; }

  .top-gap { margin-top: 12px; }

  /* Manual / advanced panel styles */
  .top-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
  .name { overflow-wrap: anywhere; }
  .howto { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; }
  .lbl-sm { font-size: 12.5px; font-weight: 600; color: var(--ink); }
  .note.err { color: var(--dest); }
  .note.span2 { margin: -4px 0 0; }
  .remote-note { color: var(--ink); }
  .remote-note :global(svg) { display: inline-block; vertical-align: -1px; margin-right: 4px; }
  input.bad { border-color: var(--dest); }
  .confirm { margin: 10px 0 2px; padding: 12px 14px; border: 2px solid var(--gold); background: var(--warn-soft); box-shadow: var(--shadow-sm); font-size: 13px; line-height: 1.5; }
  .confirm p { margin: 0; }
  .confirm-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }
  .keys { display: flex; flex-direction: column; gap: 8px; padding-top: 10px; border-top: 2px solid var(--cream); }
  .keys-head { display: flex; flex-direction: column; gap: 2px; }
  .keys-head b { font-size: 12.5px; }
  .keys-head small { color: var(--muted); font-size: 12px; line-height: 1.45; }
  .keylist { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .keylist li, .keyadd { display: grid; grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto auto; gap: 8px; align-items: center; }
  .keyadd { grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto; }
  .keylist code { font-size: 12px; overflow-wrap: anywhere; }
  .icon { padding: 6px 8px; }
  .signin { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .small { font-size: 12px; }

  @container page (max-width: 600px) {
    .mkt-grid { grid-template-columns: minmax(0, 1fr); }
    .keylist li { grid-template-columns: minmax(0, 1fr) auto auto; }
    .keylist li input { grid-column: 1 / -1; grid-row: 2; }
    .keyadd { grid-template-columns: minmax(0, 1fr); }
  }
</style>
