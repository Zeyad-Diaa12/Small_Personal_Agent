<script lang="ts">
  // Section 2 of the Services page: offline curated marketplace + opt-in MCP Registry search (ADR-0068).
  import Icon from "../../../ui/Icon.svelte";
  import { authModeLabel, type MarketplaceCategory, type MarketplaceEntry } from "../mcpMarketplace";
  import MarketplaceCard from "./MarketplaceCard.svelte";
  import { filterCatalog, splitCatalogForDisplay, type LiveConnect } from "./mcpLogic";
  import type { AuthServerInfo, ConnectFormInput } from "./ownApp";
  import RegistrySearch from "./RegistrySearch.svelte";

  let {
    categories,
    catalog,
    catalogLoaded,
    catalogError,
    search,
    activeCategory,
    registryQuery,
    registrySearching,
    registryError,
    registrySearched,
    registryHost,
    registryResults,
    mcpStateMap,
    liveConnect,
    openKeyCard,
    keyValue,
    disconnecting,
    serversById,
    ownAppDrafts,
    onOwnAppDraftChange,
    onSearchChange,
    onCategoryChange,
    onRegistrySearch,
    onRegistryRetry,
    onRegistryClear,
    onReloadCatalog,
    onShowKeyCard,
    onKeyValueChange,
    onClearLiveError,
    onLookUpAuthServer,
    onConnect,
    onSignInAgain,
    onCancel,
    onDisconnect,
    onDeleteAppSecret,
    onInspectTools,
    onOpenLink,
  }: {
    categories: MarketplaceCategory[];
    catalog: MarketplaceEntry[];
    catalogLoaded: boolean;
    catalogError: string;
    search: string;
    activeCategory: string;
    registryQuery: string;
    registrySearching: boolean;
    registryError: string;
    registrySearched: boolean;
    registryHost: string;
    registryResults: MarketplaceEntry[];
    mcpStateMap: Record<string, any> | undefined;
    liveConnect: Record<string, LiveConnect>;
    openKeyCard: string | null;
    keyValue: string;
    disconnecting: Record<string, boolean>;
    serversById: Map<string, any>;
    ownAppDrafts: Record<string, { client_id: string; scopes: string[] }>;
    onOwnAppDraftChange: (entry: MarketplaceEntry, draft: { client_id: string; scopes: string[] }) => void;
    onSearchChange: (value: string) => void;
    onCategoryChange: (id: string) => void;
    onRegistrySearch: () => Promise<void>;
    onRegistryRetry: () => Promise<void>;
    onRegistryClear: () => void;
    onReloadCatalog: () => Promise<void>;
    onShowKeyCard: (entry?: MarketplaceEntry) => void;
    onKeyValueChange: (value: string) => void;
    onClearLiveError: (entry: MarketplaceEntry) => void;
    onLookUpAuthServer: (url: string) => Promise<AuthServerInfo>;
    onConnect: (entry: MarketplaceEntry, input?: ConnectFormInput) => Promise<void>;
    onSignInAgain: (entry: MarketplaceEntry) => Promise<void>;
    onCancel: (entry: MarketplaceEntry) => Promise<void>;
    onDisconnect: (entry: MarketplaceEntry) => Promise<void>;
    onDeleteAppSecret: (serverId: string) => Promise<void>;
    onInspectTools: (entry: MarketplaceEntry) => Promise<void>;
    onOpenLink: (e: MouseEvent) => Promise<void>;
  } = $props();

  const filteredCatalog = $derived(filterCatalog(catalog, search, activeCategory, authModeLabel));
  const split = $derived(splitCatalogForDisplay(filteredCatalog, search));
</script>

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
        value={search}
        oninput={(e) => onSearchChange(e.currentTarget.value)}
        placeholder="Search by name, such as email or calendar…"
        aria-label="Search services"
        onkeydown={(e) => { if (e.key === "Escape") onSearchChange(""); }}
      />
    </div>
    <button
      type="button"
      class="ghost"
      disabled={registrySearching || search.trim().length < 3}
      aria-describedby="registry-hint"
      onclick={onRegistrySearch}
    ><Icon name="globe" size={12} /> {registrySearching ? "Searching…" : "Search MCP Registry"}</button>
  </div>
  <p class="note hint" id="registry-hint">
    Typing searches the list below, offline. <b>Search MCP Registry</b> sends your search (3 letters or more) to <code>{registryHost}</code>, the official public list.
  </p>

  <RegistrySearch
    {registryError}
    {registrySearched}
    {registryQuery}
    {registryResults}
    {catalog}
    {mcpStateMap}
    {liveConnect}
    {openKeyCard}
    {keyValue}
    {disconnecting}
    {serversById}
    {ownAppDrafts}
    {onOwnAppDraftChange}
    onRetry={onRegistryRetry}
    onClear={onRegistryClear}
    {onShowKeyCard}
    {onKeyValueChange}
    {onClearLiveError}
    {onLookUpAuthServer}
    {onConnect}
    {onSignInAgain}
    {onCancel}
    {onDisconnect}
    {onDeleteAppSecret}
    {onInspectTools}
    {onOpenLink}
  />

  <div class="cat-bar" role="group" aria-label="Filter by category">
    {#each [{ id: "all", label: "All" }, ...categories] as cat (cat.id)}
      <button
        type="button"
        class="cat-btn"
        class:on={activeCategory === cat.id}
        aria-pressed={activeCategory === cat.id}
        onclick={() => onCategoryChange(cat.id)}
      >{cat.label}</button>
    {/each}
  </div>

  {#if catalogError}
    <div class="callout error top-gap" role="alert">
      <span class="glyph" aria-hidden="true">!</span>
      <span>Could not load the list of services: {catalogError}</span>
      <button type="button" class="ghost" onclick={onReloadCatalog}>Retry</button>
    </div>
  {:else if !catalogLoaded}
    <p class="note">Loading services…</p>
  {:else if filteredCatalog.length === 0}
    <div class="mkt-empty">
      <p class="note top">No service in the list matches “{search.trim()}”{activeCategory === "all" ? "" : " in this category"}.</p>
      <div class="mkt-empty-actions">
        <button type="button" class="ghost" onclick={() => { onSearchChange(""); onCategoryChange("all"); }}>Show all services</button>
      </div>
    </div>
  {:else}
    <p class="note hint">SPA asks before it uses a new server's tools. What it sends them leaves this computer and goes to the address on the card.</p>
    {#if split.shown.length > 0}
      <div class="mkt-grid">
        {#each split.shown as entry (entry.id)}
          <MarketplaceCard
            {entry}
            {catalog}
            {mcpStateMap}
            {liveConnect}
            {openKeyCard}
            {keyValue}
            {disconnecting}
            savedServer={entry.server_id ? serversById.get(entry.server_id) : undefined}
            {ownAppDrafts}
            {onOwnAppDraftChange}
            {onShowKeyCard}
            {onKeyValueChange}
            {onClearLiveError}
            {onLookUpAuthServer}
            {onConnect}
            {onSignInAgain}
            {onCancel}
            {onDisconnect}
            {onDeleteAppSecret}
            {onInspectTools}
            {onOpenLink}
          />
        {/each}
      </div>
    {/if}
    {#if split.unsupported.length > 0}
      <details class="later">
        <summary>Not supported yet ({split.unsupported.length})</summary>
        <p class="note top">These services have a server of their own, but SPA can't sign in to it yet. Each card says why.</p>
        <div class="mkt-grid">
          {#each split.unsupported as entry (entry.id)}
            <MarketplaceCard
              {entry}
              {catalog}
              {mcpStateMap}
              {liveConnect}
              {openKeyCard}
              {keyValue}
              {disconnecting}
              savedServer={entry.server_id ? serversById.get(entry.server_id) : undefined}
              {ownAppDrafts}
              {onOwnAppDraftChange}
              {onShowKeyCard}
              {onKeyValueChange}
              {onClearLiveError}
              {onLookUpAuthServer}
              {onConnect}
              {onSignInAgain}
              {onCancel}
              {onDisconnect}
              {onDeleteAppSecret}
              {onInspectTools}
              {onOpenLink}
            />
          {/each}
        </div>
      </details>
    {/if}
    <p class="note legal">Names and icons belong to their owners. They show which service a server is for; SPA is not affiliated with them.</p>
  {/if}
</section>

<style>
  .mkt-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 12px; }
  .hint { margin-top: 8px; }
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

  .mkt-empty { margin-top: 14px; padding: 14px; border: 2px dashed var(--line-strong); background: var(--paper); display: grid; gap: 10px; }
  .mkt-empty-actions { display: flex; gap: 8px; flex-wrap: wrap; }

  .top-gap { margin-top: 12px; }

  @container page (max-width: 600px) {
    .mkt-grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
