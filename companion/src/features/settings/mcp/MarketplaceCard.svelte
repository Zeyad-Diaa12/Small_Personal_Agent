<script lang="ts">
  // One card from the offline curated marketplace or the official MCP Registry (ADR-0068, ADR-0078).
  import McpServerIcon from "../McpServerIcon.svelte";
  import {
    authModeLabel,
    catalogIdFor,
    credentialTarget,
    normalizeUrl,
    safeHttpsUrl,
    toolCountLabel,
    type MarketplaceEntry,
  } from "../mcpMarketplace";
  import { entryDetail, entryState, entryToolCount, type LiveConnect } from "./mcpLogic";
  import { friendlyAuthError, type AuthServerInfo, type ConnectFormInput } from "./ownApp";
  import OwnAppSetupForm from "./OwnAppSetupForm.svelte";

  let {
    entry,
    catalog,
    mcpStateMap,
    liveConnect,
    openKeyCard,
    keyValue,
    disconnecting,
    savedServer,
    ownAppDrafts,
    onOwnAppDraftChange,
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
    entry: MarketplaceEntry;
    catalog: MarketplaceEntry[];
    mcpStateMap: Record<string, any> | undefined;
    liveConnect: Record<string, LiveConnect>;
    openKeyCard: string | null;
    keyValue: string;
    disconnecting: Record<string, boolean>;
    savedServer?: { client_id?: string; scopes?: string[] };
    ownAppDrafts?: Record<string, { client_id: string; scopes: string[] }>;
    onOwnAppDraftChange?: (entry: MarketplaceEntry, draft: { client_id: string; scopes: string[] }) => void;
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

  let secondKeyValue = $state(""); // kept only in this open card; cleared on send/cancel/error

  const st = $derived(entryState(entry, liveConnect, mcpStateMap, normalizeUrl));
  const tools = $derived(entryToolCount(entry, mcpStateMap));
  const detail = $derived(entryDetail(entry, liveConnect, mcpStateMap, normalizeUrl));
  const formOpen = $derived(openKeyCard === credentialTarget(entry));
  const hasSecondKey = $derived(entry.auth_mode === "api_key" && Boolean(entry.second_key_header));
  const safeKeyUrl = $derived(safeHttpsUrl(entry.key_url));
  const safeDocsUrl = $derived(safeHttpsUrl(entry.source_url));
  const canSubmitKey = $derived(Boolean(keyValue.trim() && (!hasSecondKey || secondKeyValue.trim())));

  // Clear the second key whenever this card's form closes.
  $effect(() => {
    if (!formOpen) secondKeyValue = "";
  });

  async function submitKeys(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (!canSubmitKey) return;
    const first = keyValue;
    const second = secondKeyValue;
    secondKeyValue = "";
    await onConnect(entry, {
      secret: first,
      ...(hasSecondKey ? { second_secret: second } : {}),
    });
  }

  function closeForm(): void {
    secondKeyValue = "";
    onShowKeyCard();
  }
</script>

{#snippet docsLink()}
  {#if safeDocsUrl}
    <a class="doc-link" href={safeDocsUrl} title={safeDocsUrl} aria-label={`Docs of ${entry.name}, opens in your browser`} onclick={onOpenLink}>Docs ↗</a>
  {:else}
    <span></span>
  {/if}
{/snippet}

{#snippet keyForm(cancelClearsError: boolean)}
  <form class="key-connect" onsubmit={submitKeys}>
    <div class="key-connect-head">
      <label for={`key-${entry.id}`}>{entry.key_label || "API key"}</label>
      {#if safeKeyUrl}
        <a class="doc-link" href={safeKeyUrl} onclick={onOpenLink}>Create key ↗</a>
      {/if}
    </div>
    <input
      id={`key-${entry.id}`}
      type="password"
      autocomplete="off"
      placeholder={`Paste ${entry.key_label || "API key"}`}
      value={keyValue}
      oninput={(e) => onKeyValueChange(e.currentTarget.value)}
    />
    {#if hasSecondKey}
      <div class="key-connect-head second-key-head">
        <label for={`key2-${entry.id}`}>{entry.second_key_label || entry.second_key_header}</label>
      </div>
      <input
        id={`key2-${entry.id}`}
        type="password"
        autocomplete="off"
        placeholder={`Paste ${entry.second_key_label || entry.second_key_header}`}
        bind:value={secondKeyValue}
      />
    {/if}
    <small class="muted">Stored encrypted for your Windows account and sent only to {entry.host}.</small>
    <div class="key-connect-actions">
      <button type="button" class="ghost" onclick={() => { closeForm(); if (cancelClearsError) onClearLiveError(entry); }}>Cancel</button>
      <button type="submit" class="primary" disabled={!canSubmitKey}>Connect</button>
    </div>
  </form>
{/snippet}

<article
  class="mkt-card"
  class:wide={formOpen && entry.auth_mode === "own_app"}
  class:connected={st === "connected"}
  class:waiting={st === "waiting" || st === "connecting"}
  class:errored={st === "error"}
>
  <div class="mkt-head">
    <McpServerIcon
      name={entry.name}
      catalogId={catalogIdFor(entry.url, catalog)}
      iconData={entry.server_name ? (mcpStateMap?.[entry.server_name]?.icon_data ?? null) : null}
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
          onclick={() => onInspectTools(entry)}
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
      <button type="button" class="ghost" onclick={() => onCancel(entry)}>Cancel</button>
    </div>
  {:else if st === "connecting"}
    <div class="mkt-status warn" role="status" aria-live="polite">
      <span class="led wait" aria-hidden="true"></span>
      <span>Connecting to <b>{entry.host}</b>…</span>
      <button type="button" class="ghost" onclick={() => onCancel(entry)}>Cancel</button>
    </div>
  {:else if st === "connected"}
    <div class="mkt-actions">
      {@render docsLink()}
      <button
        type="button"
        class="ghost"
        disabled={Boolean(entry.server_id && disconnecting[entry.server_id])}
        onclick={() => onDisconnect(entry)}
      >{entry.server_id && disconnecting[entry.server_id] ? "Disconnecting…" : "Disconnect"}</button>
    </div>
  {:else if st === "sign_in"}
    <p class="mkt-note warn">Sign in again to keep using {entry.name}. Signing in again ends trusted for Auto, Never ask and always allow for this server.</p>
    <div class="mkt-actions">
      {@render docsLink()}
      <button type="button" class="primary" onclick={() => onSignInAgain(entry)}>Sign in again</button>
      {#if entry.server_id}
        <button type="button" class="ghost" onclick={() => onDisconnect(entry)}>Disconnect</button>
      {/if}
    </div>
  {:else if st === "error"}
    <p class="mkt-note err" role="alert">{friendlyAuthError(detail || `Could not connect to ${entry.host}.`)}</p>
    {#if entry.auth_mode === "api_key" && formOpen}
      {@render keyForm(true)}
    {:else if entry.auth_mode === "own_app" && formOpen}
      <OwnAppSetupForm
        {entry}
        hasAppSecret={Boolean(entry.has_app_secret)}
        {savedServer}
        rememberedDraft={ownAppDrafts?.[credentialTarget(entry)]}
        onDraftChange={(d) => onOwnAppDraftChange?.(entry, d)}
        {onLookUpAuthServer}
        onConnect={(target, input) => onConnect(target, input)}
        onCancel={() => { closeForm(); onClearLiveError(entry); }}
        {onOpenLink}
        onDeleteSecret={onDeleteAppSecret}
      />
    {:else}
      <div class="mkt-actions">
        {@render docsLink()}
        {#if entry.auth_mode === "api_key"}
          <button type="button" class="primary" onclick={() => onShowKeyCard(entry)}>Retry with key</button>
        {:else if entry.auth_mode === "own_app"}
          <button type="button" class="primary" onclick={() => onShowKeyCard(entry)}>Set up again</button>
        {:else if entry.auth_mode !== "unsupported"}
          <button type="button" class="primary" onclick={() => onConnect(entry)}>Retry</button>
        {/if}
        {#if entry.server_id}
          <button type="button" class="ghost" onclick={() => onDisconnect(entry)}>Disconnect</button>
        {/if}
      </div>
    {/if}
  {:else if entry.auth_mode === "unsupported"}
    <p class="mkt-note muted">{entry.unsupported_reason || "Not supported for one-click Connect yet."}</p>
    <div class="mkt-actions">{@render docsLink()}</div>
  {:else if entry.auth_mode === "own_app"}
    {#if formOpen}
      <OwnAppSetupForm
        {entry}
        hasAppSecret={Boolean(entry.has_app_secret)}
        {savedServer}
        rememberedDraft={ownAppDrafts?.[credentialTarget(entry)]}
        onDraftChange={(d) => onOwnAppDraftChange?.(entry, d)}
        {onLookUpAuthServer}
        onConnect={(target, input) => onConnect(target, input)}
        onCancel={closeForm}
        {onOpenLink}
        onDeleteSecret={onDeleteAppSecret}
      />
    {:else}
      <div class="mkt-actions">
        {@render docsLink()}
        <button
          type="button"
          class="primary"
          aria-label={`Set up ${entry.name} with your own app`}
          onclick={() => onShowKeyCard(entry)}
        >Set up</button>
      </div>
    {/if}
  {:else if entry.auth_mode === "api_key"}
    {#if formOpen}
      {@render keyForm(false)}
    {:else}
      <div class="mkt-actions">
        {@render docsLink()}
        <button type="button" class="primary" onclick={() => onShowKeyCard(entry)}>Enter key</button>
      </div>
    {/if}
  {:else}
    <div class="mkt-actions">
      {@render docsLink()}
      <button
        type="button"
        class="primary"
        aria-label={`Connect ${entry.name} at ${entry.host}`}
        onclick={() => onConnect(entry)}
      >Connect</button>
    </div>
  {/if}
</article>

<style>
  .tools-toggle {
    display: inline-flex; align-items: center; gap: 5px; cursor: pointer;
    min-height: 24px !important; padding: 2px 8px; box-shadow: none;
  }
  .tools-toggle:hover { filter: brightness(0.96); box-shadow: none; }
  .tools-toggle:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }

  .mkt-card {
    display: flex; flex-direction: column; gap: 8px; min-width: 0;
    padding: 12px 14px; background: var(--surface-raised);
    border: 2px solid var(--line); box-shadow: var(--shadow-sm);
  }
  .mkt-card.wide { grid-column: 1 / -1; }
  .mkt-card.connected { border-color: var(--ok); }
  .mkt-card.waiting { border-color: var(--gold); background: var(--surface); }
  .mkt-card.errored { border-color: var(--dest); }

  .mkt-head { display: flex; align-items: flex-start; gap: 10px; min-width: 0; flex-wrap: wrap; }
  .mkt-title { display: flex; flex-direction: column; gap: 1px; flex: 1 1 120px; min-width: 0; }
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
  .second-key-head { margin-top: 2px; }
  .key-connect-head label { font-size: 12px; font-weight: 700; color: var(--navy); }
  .key-connect-actions { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
  small { font-size: 12px; line-height: 1.45; }
</style>
