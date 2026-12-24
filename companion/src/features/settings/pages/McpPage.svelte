<script lang="ts">
  // MCP Marketplace + manual MCP server configuration (ADR-0011, ADR-0031, ADR-0068).
  // Browsing the curated catalog works offline with zero network calls. Clicking Connect starts
  // an atomic browser sign-in or key verification; Registry search runs only when explicitly asked.
  // Coordinates data loading, core events, and actions across the parts in ../mcp/.
  import { onMount, tick } from "svelte";
  import { core } from "../../../core/client.svelte";
  import {
    credentialTarget,
    normalizeUrl,
    type MarketplaceCategory,
    type MarketplaceCatalogResponse,
    type MarketplaceEntry,
    type RegistrySearchResponse,
  } from "../mcpMarketplace";
  import type { ManualAuthMode } from "../mcp/authModes";
  import MarketplaceSection from "../mcp/MarketplaceSection.svelte";
  import {
    applyConnectReply,
    applySignInEvent,
    createCoalescedLoader,
    createDebouncedAction,
    entryConnectId,
    findServerRowForEvent,
    needsRemoteConfirm,
    remoteHostOf,
    SERVERS_SHOWN,
    syncRegistryResults,
    type LiveConnect,
    type SecretInfo,
    type SecretKind,
    type ServerMode,
    type ServerPatch,
    type SignInState,
  } from "../mcp/mcpLogic";
  import ServerList from "../mcp/ServerList.svelte";
  import {
    buildConnectParams,
    patchOneServer,
    type AuthServerInfo,
    type ConnectFormInput,
  } from "../mcp/ownApp";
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
  let liveConnect = $state<Record<string, LiveConnect>>({});
  let openKeyCard = $state<string | null>(null);
  let keyValue = $state("");
  let disconnecting = $state<Record<string, boolean>>({});
  // Remembers only client_id and scopes across failed marketplace setups (never the secret).
  let ownAppDrafts = $state<Record<string, { client_id: string; scopes: string[] }>>({});

  // Opt-in official MCP Registry search state
  let registryQuery = $state("");
  let registrySearching = $state(false);
  let registryError = $state("");
  let registrySearched = $state(false);
  let registryHost = $state("registry.modelcontextprotocol.io");
  let registryResults = $state<MarketplaceEntry[]>([]);

  // ---- Manual / advanced servers state ---------------------------------------------------
  let secrets = $state<Record<string, SecretInfo>>({});
  let signIn = $state<Record<string, SignInState>>({});
  let modes = $state<Record<string, ServerMode>>({});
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

  const saved = $derived.by(() => {
    try {
      return new Map<string, any>((JSON.parse(store.original).mcp_servers ?? []).map((m: any) => [m.id, m]));
    } catch {
      return new Map<string, any>();
    }
  });

  function showKeyCard(entry?: MarketplaceEntry): void {
    keyValue = "";
    openKeyCard = entry ? credentialTarget(entry) : null;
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

  let catalogRequest = 0;
  const loadCatalog = createCoalescedLoader(async () => {
    const request = ++catalogRequest;
    try {
      const res = await core.request<MarketplaceCatalogResponse>("mcp.catalog");
      if (request !== catalogRequest) return;
      categories = res.categories ?? [];
      catalog = res.servers ?? [];
      catalogError = "";
      registryResults = syncRegistryResults(registryResults, s?.mcp_servers, coreState?.mcp, normalizeUrl);
    } catch (e) {
      if (request === catalogRequest) catalogError = String((e as Error).message ?? e);
    } finally {
      if (request === catalogRequest) catalogLoaded = true;
    }
  });

  const loadSecrets = createCoalescedLoader(async () => {
    secrets = await core.request("mcp.secrets").catch(() => ({}));
  });

  const refreshState = createCoalescedLoader(async () => {
    store.coreState = await core.request("state.get").catch(() => store.coreState);
  });

  const loadTools = createCoalescedLoader(async () => {
    await store.loadTools().catch(() => {});
  });

  // Coalesce bursts of core events into one refresh so we stay well below the core rate limit.
  const pendingRefresh = {
    state: false,
    tools: false,
    catalog: false,
    secrets: false,
    settings: false,
    syncServerId: "" as string,
  };
  const eventRefresh = createDebouncedAction(() => {
    const wants = { ...pendingRefresh };
    pendingRefresh.state = false;
    pendingRefresh.tools = false;
    pendingRefresh.catalog = false;
    pendingRefresh.secrets = false;
    pendingRefresh.settings = false;
    pendingRefresh.syncServerId = "";
    const tasks: Promise<unknown>[] = [];
    if (wants.syncServerId) {
      tasks.push(store.syncSavedServer(wants.syncServerId, normalizeUrl));
    } else if (wants.settings) {
      tasks.push(store.refresh());
    }
    if (wants.state) tasks.push(refreshState());
    if (wants.secrets) tasks.push(loadSecrets());
    if (wants.tools) tasks.push(store.loadTools().catch(() => {}));
    if (wants.catalog) tasks.push(loadCatalog());
    void Promise.all(tasks);
  }, 350);

  function scheduleRefresh(opts: Partial<typeof pendingRefresh>): void {
    if (opts.state) pendingRefresh.state = true;
    if (opts.tools) pendingRefresh.tools = true;
    if (opts.catalog) pendingRefresh.catalog = true;
    if (opts.secrets) pendingRefresh.secrets = true;
    if (opts.settings) pendingRefresh.settings = true;
    if (opts.syncServerId) pendingRefresh.syncServerId = opts.syncServerId;
    eventRefresh.schedule();
  }

  async function refreshConnections(): Promise<void> {
    await Promise.all([store.refresh(), refreshState(), loadSecrets(), loadTools(), loadCatalog()]);
  }

  async function lookUpAuthServer(url: string): Promise<AuthServerInfo> {
    return await core.request<AuthServerInfo>("mcp.auth_server", { url });
  }

  async function connectEntry(entry: MarketplaceEntry, input: ConnectFormInput = {}): Promise<void> {
    if (entry.auth_mode === "unsupported") return;
    if ((entry.auth_mode === "api_key" || entry.auth_mode === "own_app") && openKeyCard !== credentialTarget(entry)) return;
    const norm = normalizeUrl(entry.url);
    const initialState = entry.auth_mode === "oauth" || entry.auth_mode === "own_app" ? "waiting" : "connecting";
    liveConnect[norm] = { state: initialState };

    const params = buildConnectParams(entry, input);

    if (entry.auth_mode === "api_key" || entry.auth_mode === "own_app") {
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

  async function signInAgainEntry(entry: MarketplaceEntry): Promise<void> {
    if (!entry.server_id) {
      if (entry.auth_mode === "own_app") {
        showKeyCard(entry);
      } else {
        await connectEntry(entry);
      }
      return;
    }
    const norm = normalizeUrl(entry.url);
    const initialState = entry.auth_mode === "own_app" || entry.auth_mode === "oauth" ? "waiting" : "connecting";
    liveConnect[norm] = { state: initialState };
    try {
      const res = await core.request<{ connect_id?: string }>("mcp.sign_in", { server: entry.server_id });
      if (liveConnect[norm]?.state === initialState && !liveConnect[norm]?.connect_id) {
        liveConnect[norm] = { state: initialState, connect_id: res?.connect_id };
      }
    } catch (e) {
      liveConnect[norm] = { state: "failed", detail: String((e as Error).message ?? e) };
    }
  }

  async function cancelEntry(entry: MarketplaceEntry): Promise<void> {
    const norm = normalizeUrl(entry.url);
    const connect_id = entryConnectId(entry, liveConnect, normalizeUrl);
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
      delete ownAppDrafts[credentialTarget(entry)];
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

  async function runRegistrySearch(): Promise<void> {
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

  function clearRegistry(): void {
    registryResults = [];
    registrySearched = false;
    registryError = "";
  }

  function editServer(m: any, patch: ServerPatch): void {
    const idx = s.mcp_servers.findIndex((row: any) => row.id === m.id);
    if (idx >= 0) {
      s.mcp_servers[idx] = { ...s.mcp_servers[idx], ...patch };
    }
  }

  async function confirmOwnApp(m: any, input: ConnectFormInput): Promise<void> {
    const initialState = m.auth === "service" ? "connecting" : "waiting";
    signIn = { ...signIn, [m.id]: { state: initialState } };
    const params: Record<string, unknown> = {
      url: m.url,
      name: m.name,
      auth_mode: m.auth === "service" ? "service" : "own_app",
      client_id: input.client_id ?? "",
      issuer: input.issuer ?? "",
      scopes: input.scopes ?? [],
      redirect_host: input.redirect_host ?? "127.0.0.1",
    };
    if (input.secret && input.secret.trim()) {
      params.secret = input.secret.trim();
    }
    try {
      const res = await core.request<{ connect_id?: string }>("mcp.connect", params);
      signIn = applyConnectReply(signIn, m.id, initialState, res?.connect_id);
    } catch (e) {
      signIn = { ...signIn, [m.id]: { state: "failed", detail: String((e as Error).message ?? e) } };
    }
  }

  async function saveAppChanges(m: any): Promise<void> {
    const savedList: any[] = JSON.parse(store.original).mcp_servers ?? [];
    const { toSend } = patchOneServer(savedList, s.mcp_servers, m.id);
    const ok = await store.saveOneMcpServer(m.id, toSend, "Server saved");
    if (ok) {
      await loadSecrets();
      await loadCatalog();
    }
  }

  function revertAppChanges(m: any): void {
    const orig = saved.get(m.id);
    if (!orig) return;
    const idx = s.mcp_servers.findIndex((row: any) => row.id === m.id);
    if (idx >= 0) {
      s.mcp_servers[idx] = structuredClone(orig);
    }
  }

  async function setAppSecret(serverId: string, secret: string): Promise<boolean> {
    await core.request("mcp.set_app_secret", { server_id: serverId, secret });
    await loadSecrets();
    await loadCatalog();
    store.flash("Client secret saved");
    return true;
  }

  async function deleteAppSecret(serverId: string): Promise<void> {
    await core.request("mcp.delete_app_secret", { server_id: serverId });
    await loadSecrets();
    await loadCatalog();
    store.flash("Client secret removed");
  }

  function setEnabled(m: any, on: boolean): void {
    if (on && needsRemoteConfirm(m, saved.get(m.id), acknowledged[m.id])) {
      confirming[m.id] = remoteHostOf(m);
    } else {
      m.enabled = on;
    }
  }

  function urlChanged(m: any): void {
    if (m.enabled && needsRemoteConfirm(m, saved.get(m.id), acknowledged[m.id])) {
      m.enabled = false;
      confirming[m.id] = remoteHostOf(m);
    }
  }

  function acceptConfirm(m: any): void {
    acknowledged[m.id] = confirming[m.id];
    delete confirming[m.id];
    m.enabled = true;
  }

  function setMode(m: any, to: ServerMode): void {
    modes[m.id] = to;
    if (to === "url") {
      m.command = "";
      m.args = [];
    } else {
      m.url = "";
      m.auth = "none";
    }
  }

  async function setValue(m: any, kind: SecretKind, key: string, value: string): Promise<boolean> {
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

  async function addKey(m: any, kind: SecretKind): Promise<void> {
    const d = drafts[`${m.id}/${kind}`];
    const key = d?.key.trim() ?? "";
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    if (!key || !d.value || list.includes(key)) return;
    if (await setValue(m, kind, key, d.value)) {
      list.push(key);
      drafts[`${m.id}/${kind}`] = { key: "", value: "" };
    }
  }

  async function removeKey(m: any, kind: SecretKind, i: number): Promise<void> {
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    list.splice(i, 1);
  }

  async function startSignIn(m: any): Promise<void> {
    signIn = { ...signIn, [m.id]: { state: "waiting" } };
    try {
      const res = await core.request<{ connect_id?: string }>("mcp.sign_in", { server: m.id });
      signIn = applyConnectReply(signIn, m.id, "waiting", res?.connect_id);
    } catch (e) {
      signIn = { ...signIn, [m.id]: { state: "failed", detail: String((e as Error).message) } };
    }
  }

  async function cancelManualSignIn(m: any): Promise<void> {
    const attempt = signIn[m.id];
    const params: Record<string, unknown> = attempt?.connect_id
      ? { connect_id: attempt.connect_id }
      : { ...(saved.has(m.id) ? { server: m.id } : {}), ...(m.url ? { url: m.url } : {}) };
    await core.request("mcp.cancel_connect", params).catch(() => {});
    if (signIn[m.id] === attempt) {
      const next = { ...signIn };
      delete next[m.id];
      signIn = next;
    }
  }

  async function signOut(m: any): Promise<void> {
    await core.request("mcp.sign_out", { server: m.id }).catch(() => {});
    const next = { ...signIn };
    delete next[m.id];
    signIn = next;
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
      client_id: "",
      scopes: [],
      issuer: "",
      redirect_host: "127.0.0.1",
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

  onMount(() => {
    void loadCatalog();
    void loadSecrets();
    if (!store.tools?.length) void loadTools();
    const stop = core.onEvent((method, p: any) => {
      if (method === "mcp.connect" && p?.url) {
        const norm = normalizeUrl(String(p.url));
        const rowId = findServerRowForEvent(s.mcp_servers, signIn, p, normalizeUrl);
        if (rowId) {
          signIn = applySignInEvent(signIn, rowId, {
            state: String(p.state),
            detail: p.detail,
            connect_id: p.connect_id,
          });
        }
        if (p.state === "done") {
          delete liveConnect[norm];
          for (const key of Object.keys(ownAppDrafts)) {
            if (normalizeUrl(JSON.parse(key)[2] ?? "") === norm) delete ownAppDrafts[key];
          }
          if (p.server_id) {
            if (rowId && rowId !== p.server_id) {
              delete expanded[rowId];
              expanded[p.server_id] = true;
            }
            scheduleRefresh({ syncServerId: String(p.server_id), state: true, secrets: true, tools: true, catalog: true });
          } else {
            scheduleRefresh({ settings: true, state: true, secrets: true, tools: true, catalog: true });
          }
          store.flash(`Connected ${p.name || p.host || "server"}`);
        } else if (p.state === "cancelled") {
          delete liveConnect[norm];
          scheduleRefresh({ catalog: true });
        } else {
          liveConnect[norm] = { state: String(p.state), detail: p.detail, connect_id: p.connect_id };
        }
      }
      if (method === "mcp.sign_in") {
        const rowId = findServerRowForEvent(s.mcp_servers, signIn, p, normalizeUrl);
        if (rowId) {
          signIn = applySignInEvent(signIn, rowId, {
            state: String(p.state),
            detail: p.detail,
            connect_id: p.connect_id,
          });
        }
        const srv = rowId ? s.mcp_servers.find((r: any) => r.id === rowId) : undefined;
        if (srv?.url) {
          if (p.state === "cancelled" || p.state === "done") delete liveConnect[normalizeUrl(srv.url)];
          else liveConnect[normalizeUrl(srv.url)] = { state: String(p.state), detail: p.detail, connect_id: p.connect_id };
        }
        if (p.state === "done") {
          scheduleRefresh({ secrets: true, catalog: true });
        }
      }
      if (method === "settings.changed") {
        scheduleRefresh({ secrets: true, catalog: true });
      }
      if (method === "mcp.connected" || method === "mcp.error" || method === "mcp.tools_changed") {
        scheduleRefresh({ state: true, tools: true, catalog: true });
      }
      if (method === "mcp.icon") {
        scheduleRefresh({ state: true });
      }
    });
    return () => {
      eventRefresh.cancel();
      stop();
    };
  });
</script>

<ServerList
  servers={s.mcp_servers}
  allTools={store.tools}
  {coreState}
  {catalog}
  {saved}
  {secrets}
  {signIn}
  {confirming}
  {message}
  {modes}
  {expanded}
  {toolsOpen}
  {toolFilter}
  {drafts}
  {values}
  {busy}
  {showAllServers}
  onAddServer={addServer}
  onToggleShowAll={() => (showAllServers = !showAllServers)}
  onToggleTools={toggleTools}
  onToolFilterChange={(serverId, value) => (toolFilter[serverId] = value)}
  onHideTools={(serverId) => (toolsOpen[serverId] = false)}
  onRefreshConnections={() => void refreshConnections()}
  onSetEnabled={setEnabled}
  onEdit={editServer}
  onToggleOpen={(serverId, next) => (expanded[serverId] = next)}
  onSetMode={setMode}
  onUrlChanged={urlChanged}
  onAcceptConfirm={acceptConfirm}
  onCancelConfirm={(serverId) => delete confirming[serverId]}
  onSetAuth={(m, mode: ManualAuthMode) => (m.auth = mode)}
  onLookUpAuthServer={lookUpAuthServer}
  onConfirmOwnApp={confirmOwnApp}
  onSaveAppChanges={saveAppChanges}
  onRevertAppChanges={revertAppChanges}
  onSetAppSecret={setAppSecret}
  onDeleteAppSecret={deleteAppSecret}
  onStartSignIn={startSignIn}
  onCancelSignIn={cancelManualSignIn}
  onSignOut={signOut}
  onSetValue={setValue}
  onAddKey={addKey}
  onRemoveKey={removeKey}
  onDraftChange={(serverId, kind, draft) => (drafts[`${serverId}/${kind}`] = draft)}
  onValueChange={(cacheKey, value) => (values[cacheKey] = value)}
  onSetTrusted={(m, on) => (m.trusted_for_auto = on)}
  onRemoveServer={(m, index) => { delete confirming[m.id]; delete expanded[m.id]; s.mcp_servers.splice(index, 1); }}
/>

<MarketplaceSection
  {categories}
  {catalog}
  {catalogLoaded}
  {catalogError}
  {search}
  {activeCategory}
  {registryQuery}
  {registrySearching}
  {registryError}
  {registrySearched}
  {registryHost}
  {registryResults}
  mcpStateMap={coreState?.mcp}
  {liveConnect}
  {openKeyCard}
  {keyValue}
  {disconnecting}
  serversById={saved}
  {ownAppDrafts}
  onOwnAppDraftChange={(entry, draft) => {
    ownAppDrafts = { ...ownAppDrafts, [credentialTarget(entry)]: draft };
  }}
  onSearchChange={(v) => (search = v)}
  onCategoryChange={(id) => (activeCategory = id)}
  onRegistrySearch={() => { registryQuery = search.trim(); return runRegistrySearch(); }}
  onRegistryRetry={runRegistrySearch}
  onRegistryClear={clearRegistry}
  onReloadCatalog={loadCatalog}
  onShowKeyCard={showKeyCard}
  onKeyValueChange={(v) => (keyValue = v)}
  onClearLiveError={(entry) => delete liveConnect[normalizeUrl(entry.url)]}
  onLookUpAuthServer={lookUpAuthServer}
  onConnect={connectEntry}
  onSignInAgain={signInAgainEntry}
  onCancel={cancelEntry}
  onDisconnect={disconnectEntry}
  onDeleteAppSecret={deleteAppSecret}
  onInspectTools={inspectEntryTools}
  onOpenLink={openLink}
/>
