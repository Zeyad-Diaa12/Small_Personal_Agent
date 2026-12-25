<script lang="ts">
  // Opt-in official MCP Registry search error callout and results region (ADR-0068).
  import type { MarketplaceEntry } from "../mcpMarketplace";
  import MarketplaceCard from "./MarketplaceCard.svelte";
  import type { LiveConnect } from "./mcpLogic";
  import type { AuthServerInfo, ConnectFormInput } from "./ownApp";

  let {
    registryError,
    registrySearched,
    registryQuery,
    registryResults,
    catalog,
    mcpStateMap,
    liveConnect,
    openKeyCard,
    keyValue,
    disconnecting,
    serversById,
    ownAppDrafts,
    onOwnAppDraftChange,
    onRetry,
    onClear,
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
    registryError: string;
    registrySearched: boolean;
    registryQuery: string;
    registryResults: MarketplaceEntry[];
    catalog: MarketplaceEntry[];
    mcpStateMap: Record<string, any> | undefined;
    liveConnect: Record<string, LiveConnect>;
    openKeyCard: string | null;
    keyValue: string;
    disconnecting: Record<string, boolean>;
    serversById: Map<string, any>;
    ownAppDrafts: Record<string, { client_id: string; scopes: string[] }>;
    onOwnAppDraftChange: (entry: MarketplaceEntry, draft: { client_id: string; scopes: string[] }) => void;
    onRetry: () => Promise<void>;
    onClear: () => void;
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
</script>

{#if registryError}
  <div class="callout error top-gap" role="alert">
    <span class="glyph" aria-hidden="true">!</span>
    <span>{registryError}</span>
    <button type="button" class="ghost" onclick={onRetry}>Retry</button>
  </div>
{:else if registrySearched}
  <div class="results" role="region" aria-label="MCP Registry results">
    <div class="results-head">
      <h3 aria-live="polite">{registryResults.length === 0 ? "Nothing in the MCP Registry" : "From the MCP Registry"} for “{registryQuery.trim()}”</h3>
      <button type="button" class="ghost" onclick={onClear}>Close</button>
    </div>
    {#if registryResults.length === 0}
      <p class="note top">SPA shows only remote servers with an https:// address.</p>
    {:else}
      <p class="note top">Anyone can publish here and SPA has not checked these. Connect only to ones you trust.</p>
      <div class="mkt-grid">
        {#each registryResults as entry (entry.id)}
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
  </div>
{/if}

<style>
  .top-gap { margin-top: 12px; }
  .results { margin-top: 14px; padding: 12px 14px 14px; border: 2px solid var(--line-strong); background: var(--paper); }
  .results-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .results-head h3 { margin: 0; font-size: 13.5px; color: var(--navy); overflow-wrap: anywhere; }
  .mkt-grid {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px;
    margin-top: 14px;
  }

  @container page (max-width: 600px) {
    .mkt-grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
