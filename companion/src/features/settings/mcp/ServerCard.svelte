<script lang="ts">
  // One configured MCP server row with its confirmation alert, tools drawer, and settings form.
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import McpServerIcon from "../McpServerIcon.svelte";
  import { catalogIdFor, toolCountLabel, type MarketplaceEntry } from "../mcpMarketplace";
  import type { ManualAuthMode } from "./authModes";
  import {
    remoteHostOf,
    serverMode,
    serverStatus,
    urlProblem,
    type SecretInfo,
    type SecretKind,
    type ServerMode,
    type ServerPatch,
    type SignInState,
  } from "./mcpLogic";
  import type { AuthServerInfo, ConnectFormInput } from "./ownApp";
  import ServerKeys from "./ServerKeys.svelte";
  import ServerSignIn from "./ServerSignIn.svelte";
  import ServerToolsDrawer from "./ServerToolsDrawer.svelte";

  let {
    server,
    index,
    mcpState,
    catalog,
    savedServer,
    serverSecrets,
    signInState,
    confirmHost,
    message,
    modeOverride,
    open,
    showTools,
    tools,
    toolFilter,
    drafts,
    values,
    busy,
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
    server: any;
    index: number;
    mcpState: any;
    catalog: MarketplaceEntry[];
    savedServer: any | undefined;
    serverSecrets: SecretInfo | undefined;
    signInState: SignInState | undefined;
    confirmHost: string | undefined;
    message: string | undefined;
    modeOverride: ServerMode | undefined;
    open: boolean;
    showTools: boolean;
    tools: any[];
    toolFilter: string;
    drafts: Record<string, { key: string; value: string }>;
    values: Record<string, string>;
    busy: string;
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

  const rh = $derived(remoteHostOf(server));
  const problem = $derived(urlProblem(server));
  const currentMode = $derived(serverMode(server, modeOverride));
  const isSaved = $derived(savedServer !== undefined);
  const isWaiting = $derived(signInState?.state === "waiting" || signInState?.state === "connecting");
  const status = $derived(serverStatus(server, mcpState, isSaved, toolCountLabel));
  const canInspectTools = $derived(
    isSaved && server.enabled && mcpState?.state === "connected" && mcpState.tools > 0,
  );
</script>

<li class="server" class:open data-anchor={`server-${server.id}`}>
  <div class="server-row">
    <McpServerIcon
      name={server.name || "New server"}
      catalogId={server.command ? null : catalogIdFor(server.url, catalog)}
      iconData={mcpState?.icon_data ?? null}
    />
    <div class="server-title">
      <b class="name">{server.name || "New server"}</b>
      <span class="mono where">{currentMode === "program" ? "Program on this computer" : rh ? rh : "URL on this computer"}</span>
    </div>
    {#if canInspectTools}
      <button
        type="button"
        class="chip ok tools-toggle"
        class:open={showTools}
        aria-expanded={showTools}
        aria-controls={`mcp-tools-${server.id}`}
        title="Show all tools exposed by this server"
        onclick={() => onToggleTools(server)}
      >
        <span>{status.label}</span>
        <span class="chev" class:open={showTools}><Icon name="chevron" size={10} /></span>
      </button>
    {:else}
      <span class="chip {status.tone}">{status.label}</span>
    {/if}
    {#if server.enabled && mcpState?.state === "sign_in" && (savedServer?.auth === "oauth" || savedServer?.auth === "own_app" || savedServer?.auth === "service") && signInState?.state !== "waiting"}
      <button type="button" class="primary" onclick={() => onStartSignIn(server)}>Sign in</button>
    {/if}
    <Switch on={server.enabled} set={(v) => onSetEnabled(server, v)} label={`Use ${server.name}`} />
    <button
      type="button"
      class="ghost edit"
      data-focus
      aria-expanded={open}
      aria-controls={`mcp-settings-${server.id}`}
      aria-label={`Settings of ${server.name || "new server"}`}
      onclick={() => onToggleOpen(server.id, !open)}
    >{open ? "Close" : "Edit"}</button>
  </div>

  {#if showTools && canInspectTools}
    <ServerToolsDrawer
      serverId={server.id}
      serverName={server.name}
      {mcpState}
      {tools}
      filter={toolFilter}
      onFilterChange={(v) => onToolFilterChange(server.id, v)}
      onHide={() => onHideTools(server.id)}
      onRefresh={onRefreshConnections}
    />
  {/if}

  {#if confirmHost}
    <div class="confirm" role="alert">
      <p><b>Connect to {confirmHost}?</b> What SPA gives this server's tools, including text from your files or chats, leaves this computer and goes to {confirmHost}. Only connect to services you trust.</p>
      <div class="confirm-actions">
        <button class="ghost" onclick={() => onCancelConfirm(server.id)}>Cancel</button>
        <button class="primary" onclick={() => onAcceptConfirm(server)}>Connect</button>
      </div>
    </div>
  {/if}
  {#if message}<p class="note err">{message}</p>{/if}
  {#if mcpState?.detail && server.enabled && mcpState.state !== "sign_in"}<p class="note" class:err={mcpState.state === "error"}>{mcpState.detail}</p>{/if}
  {#if signInState?.state === "failed" && !open}<p class="note err">{signInState.detail}</p>{/if}

  {#if open}
    <div class="server-settings" id={`mcp-settings-${server.id}`}>
      <div class="grid">
        <label>Name<input id={`mcp-name-${server.id}`} disabled={isWaiting} value={server.name} oninput={(e) => onEdit(server, { name: e.currentTarget.value })} /></label>
        <div class="howto">
          <span class="lbl-sm">Runs as</span>
          <div class="seg small" role="group" aria-label="How the server runs">
            <button disabled={isWaiting} class:on={currentMode === "program"} onclick={() => onSetMode(server, "program")}>Program</button>
            <button disabled={isWaiting} class:on={currentMode === "url"} onclick={() => onSetMode(server, "url")}>URL</button>
          </div>
        </div>

        {#if currentMode === "program"}
          <label class="span2">Command<input value={server.command} oninput={(e) => onEdit(server, { command: e.currentTarget.value })} placeholder="npx" /></label>
          <label class="span2">Arguments <small>one per line</small>
            <textarea rows="3" value={server.args.join("\n")} oninput={(e) => onEdit(server, { args: e.currentTarget.value.split("\n").filter(Boolean) })}></textarea></label>
          <ServerKeys
            {server}
            kind="env"
            {isSaved}
            setKeys={serverSecrets?.env ?? []}
            draft={drafts[`${server.id}/env`]}
            {values}
            {busy}
            {onSetValue}
            {onAddKey}
            {onRemoveKey}
            {onDraftChange}
            {onValueChange}
          />
        {:else}
          <label class="span2">URL <small>https:// for remote services; http:// only on this computer</small>
            <input disabled={isWaiting} value={server.url} oninput={(e) => onEdit(server, { url: e.currentTarget.value })} onchange={() => onUrlChanged(server)} placeholder="https://mcp.example.com/mcp" class:bad={!!problem} /></label>
          {#if problem}<p class="note err span2">{problem}</p>{/if}
          {#if rh && !problem}
            <p class="note remote-note span2"><Icon name="info" size={12} /> Remote: what SPA sends to this server's tools leaves this computer and goes to <b>{rh}</b>.</p>
          {/if}
          <ServerKeys
            {server}
            kind="header"
            {isSaved}
            setKeys={serverSecrets?.header ?? []}
            draft={drafts[`${server.id}/header`]}
            {values}
            {busy}
            {onSetValue}
            {onAddKey}
            {onRemoveKey}
            {onDraftChange}
            {onValueChange}
          />
          <ServerSignIn
            {server}
            {savedServer}
            signedIn={Boolean(serverSecrets?.signed_in)}
            hasAppSecret={Boolean(serverSecrets?.has_app_secret)}
            {signInState}
            {onSetAuth}
            {onEdit}
            {onLookUpAuthServer}
            {onConfirmOwnApp}
            {onSaveAppChanges}
            {onRevertAppChanges}
            {onSetAppSecret}
            {onDeleteAppSecret}
            {onStartSignIn}
            {onCancelSignIn}
            {onSignOut}
          />
        {/if}

        <div class="inline span2">
          <Switch on={server.trusted_for_auto} disabled={isWaiting} set={(v) => onSetTrusted(server, v)} label="Trusted in Auto mode" />
          <span>Trusted in Auto mode <small>its tools have no risk level, so Auto mode asks before them unless you trust this server</small></span>
        </div>
      </div>
      <div class="row-end"><button type="button" class="ghost" disabled={isWaiting} onclick={() => onRemoveServer(server, index)}><Icon name="trash" size={12} /> Remove server</button></div>
    </div>
  {/if}
</li>

<style>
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
</style>
