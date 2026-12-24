<script lang="ts">
  // Section 1 of the Services page: the user's configured MCP servers (ADR-0031).
  import Icon from "../../../ui/Icon.svelte";
  import type { MarketplaceEntry } from "../mcpMarketplace";
  import type { ManualAuthMode } from "./authModes";
  import {
    SERVERS_SHOWN,
    toolsForServer,
    type SecretInfo,
    type SecretKind,
    type ServerMode,
    type ServerPatch,
    type SignInState,
  } from "./mcpLogic";
  import type { AuthServerInfo, ConnectFormInput } from "./ownApp";
  import ServerCard from "./ServerCard.svelte";

  let {
    servers,
    allTools,
    coreState,
    catalog,
    saved,
    secrets,
    signIn,
    confirming,
    message,
    modes,
    expanded,
    toolsOpen,
    toolFilter,
    drafts,
    values,
    busy,
    showAllServers,
    onAddServer,
    onToggleShowAll,
    onToggleTools,
    onToolFilterChange,
    onHideTools,
    onRefreshConnections,
    onSetEnabled,
    onEdit,
    onToggleOpen,
    onSetMode,
    onUrlChanged,
    onAcceptConfirm,
    onCancelConfirm,
    onSetAuth,
    onLookUpAuthServer,
    onConfirmOwnApp,
    onSaveAppChanges,
    onRevertAppChanges,
    onSetAppSecret,
    onDeleteAppSecret,
    onStartSignIn,
    onCancelSignIn,
    onSignOut,
    onSetValue,
    onAddKey,
    onRemoveKey,
    onDraftChange,
    onValueChange,
    onSetTrusted,
    onRemoveServer,
  }: {
    servers: any[];
    allTools: any[] | undefined;
    coreState: any;
    catalog: MarketplaceEntry[];
    saved: Map<string, any>;
    secrets: Record<string, SecretInfo>;
    signIn: Record<string, SignInState>;
    confirming: Record<string, string>;
    message: Record<string, string>;
    modes: Record<string, ServerMode>;
    expanded: Record<string, boolean>;
    toolsOpen: Record<string, boolean>;
    toolFilter: Record<string, string>;
    drafts: Record<string, { key: string; value: string }>;
    values: Record<string, string>;
    busy: string;
    showAllServers: boolean;
    onAddServer: () => Promise<void>;
    onToggleShowAll: () => void;
    onToggleTools: (server: any) => Promise<void>;
    onToolFilterChange: (serverId: string, value: string) => void;
    onHideTools: (serverId: string) => void;
    onRefreshConnections: () => void;
    onSetEnabled: (server: any, on: boolean) => void;
    onEdit: (server: any, patch: ServerPatch) => void;
    onToggleOpen: (serverId: string, next: boolean) => void;
    onSetMode: (server: any, mode: ServerMode) => void;
    onUrlChanged: (server: any) => void;
    onAcceptConfirm: (server: any) => void;
    onCancelConfirm: (serverId: string) => void;
    onSetAuth: (server: any, mode: ManualAuthMode) => void;
    onLookUpAuthServer: (url: string) => Promise<AuthServerInfo>;
    onConfirmOwnApp: (server: any, input: ConnectFormInput) => Promise<void>;
    onSaveAppChanges: (server: any) => Promise<void>;
    onRevertAppChanges: (server: any) => void;
    onSetAppSecret: (serverId: string, secret: string) => Promise<boolean>;
    onDeleteAppSecret: (serverId: string) => Promise<void>;
    onStartSignIn: (server: any) => Promise<void>;
    onCancelSignIn: (server: any) => Promise<void>;
    onSignOut: (server: any) => Promise<void>;
    onSetValue: (server: any, kind: SecretKind, key: string, value: string) => Promise<boolean>;
    onAddKey: (server: any, kind: SecretKind) => Promise<void>;
    onRemoveKey: (server: any, kind: SecretKind, index: number) => Promise<void>;
    onDraftChange: (serverId: string, kind: SecretKind, draft: { key: string; value: string }) => void;
    onValueChange: (cacheKey: string, value: string) => void;
    onSetTrusted: (server: any, on: boolean) => void;
    onRemoveServer: (server: any, index: number) => void;
  } = $props();

  const connectedCount = $derived(
    servers.filter((m: any) => m.enabled && coreState?.mcp?.[m.name]?.state === "connected").length,
  );
  const shownServers = $derived(showAllServers ? servers : servers.slice(0, SERVERS_SHOWN));
</script>

<section class="panel yours" aria-label="Your servers">
  <div class="panel-top">
    <h2><Icon name="plug" size={14} /> Your servers</h2>
    <div class="top-right">
      {#if connectedCount > 0}
        <span class="chip ok">{connectedCount} connected</span>
      {/if}
      <button type="button" class="primary" onclick={onAddServer}><Icon name="plus" size={12} /> Add custom server</button>
    </div>
  </div>
  {#if servers.length === 0}
    <p class="note top">No servers yet. Connect a service below, or add your own: a program on this computer or a server address.</p>
  {:else}
    <ul class="servers">
      {#each shownServers as m, i (m.id)}
        <ServerCard
          server={m}
          index={i}
          mcpState={coreState?.mcp?.[m.name]}
          {catalog}
          savedServer={saved.get(m.id)}
          serverSecrets={secrets[m.id]}
          signInState={signIn[m.name]}
          confirmHost={confirming[m.id]}
          message={message[m.id]}
          modeOverride={modes[m.id]}
          open={Boolean(expanded[m.id])}
          showTools={Boolean(toolsOpen[m.id])}
          tools={toolsForServer(allTools, m.name)}
          toolFilter={toolFilter[m.id] ?? ""}
          {drafts}
          {values}
          {busy}
          {onToggleTools}
          {onToolFilterChange}
          {onHideTools}
          {onRefreshConnections}
          {onSetEnabled}
          {onEdit}
          {onToggleOpen}
          {onSetMode}
          {onUrlChanged}
          {onAcceptConfirm}
          {onCancelConfirm}
          {onSetAuth}
          {onLookUpAuthServer}
          {onConfirmOwnApp}
          {onSaveAppChanges}
          {onRevertAppChanges}
          {onSetAppSecret}
          {onDeleteAppSecret}
          {onStartSignIn}
          {onCancelSignIn}
          {onSignOut}
          {onSetValue}
          {onAddKey}
          {onRemoveKey}
          {onDraftChange}
          {onValueChange}
          {onSetTrusted}
          {onRemoveServer}
        />
      {/each}
    </ul>
    {#if servers.length > SERVERS_SHOWN}
      <button type="button" class="ghost more" aria-expanded={showAllServers} onclick={onToggleShowAll}>
        {showAllServers ? "Show fewer" : `Show all ${servers.length} servers`}
      </button>
    {/if}
  {/if}
</section>

<style>
  .servers { list-style: none; margin: 12px 0 0; padding: 0; border-top: 2px solid var(--cream); }
  .more { margin-top: 10px; }
  .top-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
</style>
