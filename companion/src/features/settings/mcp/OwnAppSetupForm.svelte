<script lang="ts">
  // Numbered setup guide for marketplace entries with auth_mode === "own_app" (ADR-0078).
  // Nothing is sent to mcp.connect until the user confirms the sign-in server address.
  import { onDestroy } from "svelte";
  import { safeHttpsUrl, type MarketplaceEntry } from "../mcpMarketplace";
  import {
    createLookupTracker,
    initialOwnAppDraft,
    parseScopes,
    type AuthServerInfo,
    type ConnectFormInput,
    type RedirectHost,
  } from "./ownApp";
  import OwnAppSecretField from "./OwnAppSecretField.svelte";
  import ReturnAddress from "./ReturnAddress.svelte";
  import ScopesEditor from "./ScopesEditor.svelte";
  import SignInServerBox from "./SignInServerBox.svelte";

  let {
    entry,
    hasAppSecret = false,
    savedServer,
    rememberedDraft,
    onDraftChange,
    onLookUpAuthServer,
    onConnect,
    onCancel,
    onOpenLink,
    onDeleteSecret,
  }: {
    entry: MarketplaceEntry;
    hasAppSecret?: boolean;
    savedServer?: { client_id?: string; scopes?: string[] };
    rememberedDraft?: { client_id: string; scopes: string[] };
    onDraftChange?: (draft: { client_id: string; scopes: string[] }) => void;
    onLookUpAuthServer: (url: string) => Promise<AuthServerInfo>;
    onConnect: (entry: MarketplaceEntry, input: ConnectFormInput) => Promise<void>;
    onCancel: () => void;
    onOpenLink: (e: MouseEvent) => Promise<void>;
    onDeleteSecret?: (serverId: string) => Promise<void>;
  } = $props();

  const tracker = createLookupTracker();
  const redirectHost = $derived<RedirectHost>(entry.redirect_host === "localhost" ? "localhost" : "127.0.0.1");
  const setupUrl = $derived(safeHttpsUrl(entry.setup_url));

  let clientId = $state("");
  let secret = $state(""); // kept only in this open form; cleared on send, lookup error, or close
  let scopesText = $state("");
  let initializedFor = $state("");
  let lookingUp = $state(false);
  let lookupInfo = $state<AuthServerInfo | null>(null);
  let lookupError = $state("");

  // Initialize from remembered non-secret draft -> saved server -> catalog entry defaults.
  $effect(() => {
    const key = `${entry.source}:${entry.id}:${entry.url}`;
    if (initializedFor !== key) {
      tracker.cancel();
      initializedFor = key;
      const seed = initialOwnAppDraft(entry, savedServer, rememberedDraft);
      clientId = seed.client_id;
      secret = "";
      scopesText = seed.scopes.join("\n");
      lookingUp = false;
      lookupInfo = null;
      lookupError = "";
    }
  });

  function updateClientId(next: string): void {
    clientId = next;
    onDraftChange?.({ client_id: next, scopes: parseScopes(scopesText).scopes });
  }

  function updateScopesText(next: string): void {
    scopesText = next;
    onDraftChange?.({ client_id: clientId, scopes: parseScopes(next).scopes });
  }

  onDestroy(() => {
    tracker.cancel();
    secret = "";
  });

  const parsedScopes = $derived(parseScopes(scopesText));
  const needsSecret = $derived(Boolean(entry.needs_secret) && !hasAppSecret);
  const canConfirm = $derived(
    Boolean(
      lookupInfo &&
        clientId.trim() &&
        parsedScopes.invalid.length === 0 &&
        (!needsSecret || secret.trim()),
    ),
  );

  async function lookUp(): Promise<void> {
    const token = tracker.start(entry.url);
    lookingUp = true;
    lookupInfo = null;
    lookupError = "";
    try {
      const info = await onLookUpAuthServer(entry.url);
      if (!tracker.isCurrent(token)) return;
      lookupInfo = info;
    } catch (e) {
      if (!tracker.isCurrent(token)) return;
      secret = ""; // always clear the secret after a lookup error
      lookupError = String((e as Error).message ?? e);
    } finally {
      if (tracker.isCurrent(token)) lookingUp = false;
    }
  }

  function cancelLookup(): void {
    tracker.cancel();
    lookingUp = false;
  }

  function cancelAll(): void {
    tracker.cancel();
    secret = "";
    onCancel();
  }

  async function confirmSignIn(): Promise<void> {
    if (!lookupInfo || !canConfirm) return;
    const typedSecret = secret;
    secret = ""; // clear as soon as sent
    const info = lookupInfo;
    onDraftChange?.({ client_id: clientId.trim(), scopes: parsedScopes.scopes });
    await onConnect(entry, {
      client_id: clientId.trim(),
      secret: typedSecret,
      issuer: info.issuer,
      scopes: parsedScopes.scopes,
      redirect_host: redirectHost,
    });
  }
</script>

<div class="own-setup" role="region" aria-label={`Set up ${entry.name} with your own app`}>
  <ol class="steps">
    <li class="step">
      <div class="step-head">
        <b>1. Make an app with {entry.name}</b>
        {#if setupUrl}
          <a class="doc-link" href={setupUrl} onclick={onOpenLink}>Open setup page ↗</a>
        {/if}
      </div>
      {#if entry.notes}
        <p class="notes">{entry.notes}</p>
      {/if}
      <ReturnAddress {redirectHost} offeredUris={lookupInfo?.redirect_uris} />
      <ScopesEditor
        id={`own-scopes-${entry.id}`}
        value={scopesText}
        offered={lookupInfo?.scopes_offered ?? []}
        onChange={updateScopesText}
      />
    </li>

    <li class="step">
      <div class="step-head">
        <b>2. Client ID and secret</b>
      </div>
      <div class="cred-grid">
        <label class="cred-lbl">
          <span>Client ID</span>
          <input
            id={`own-cid-${entry.id}`}
            type="text"
            autocomplete="off"
            spellcheck="false"
            placeholder="Paste client ID"
            value={clientId}
            oninput={(e) => updateClientId(e.currentTarget.value)}
          />
        </label>
        <OwnAppSecretField
          id={`own-secret-${entry.id}`}
          required={Boolean(entry.needs_secret)}
          hasSaved={hasAppSecret}
          bind:value={secret}
          onDeleteDirect={entry.server_id && onDeleteSecret ? () => onDeleteSecret(entry.server_id!) : undefined}
        />
      </div>
    </li>

    <li class="step">
      <div class="step-head">
        <b>3. Sign-in server</b>
      </div>
      <SignInServerBox
        serverUrl={entry.url}
        {lookingUp}
        {lookupInfo}
        {lookupError}
        {canConfirm}
        onLookUp={() => void lookUp()}
        onCancelLookup={cancelLookup}
        onConfirm={() => void confirmSignIn()}
        onCancel={cancelAll}
      />
      {#if !lookingUp && !lookupInfo && !lookupError}
        <div class="bottom-cancel">
          <button type="button" class="ghost" onclick={cancelAll}>Cancel</button>
        </div>
      {/if}
    </li>
  </ol>
</div>

<style>
  .own-setup {
    display: flex; flex-direction: column; gap: 10px;
    padding-top: 10px; border-top: 2px solid var(--cream); min-width: 0;
  }
  .steps {
    list-style: none; margin: 0; padding: 0;
    display: flex; flex-direction: column; gap: 14px; min-width: 0;
  }
  .step {
    display: flex; flex-direction: column; gap: 8px;
    padding-bottom: 12px; border-bottom: 2px dashed var(--cream); min-width: 0;
  }
  .step:last-child { padding-bottom: 0; border-bottom: 0; }
  .step-head {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
  }
  .step-head b { font-size: 13px; color: var(--navy); }
  .notes {
    margin: 0; padding: 8px 10px;
    background: var(--paper); border: 1px solid var(--line);
    font-size: 12.5px; line-height: 1.5; color: var(--ink);
    white-space: normal; overflow-wrap: anywhere;
  }
  .cred-grid {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; align-items: start;
  }
  .cred-lbl { display: flex; flex-direction: column; gap: 5px; font-size: 12px; font-weight: 700; color: var(--ink); min-width: 0; }
  .cred-lbl input { width: 100%; }
  .doc-link {
    font-size: 12px; font-weight: 650; color: var(--navy); text-decoration: underline;
    text-decoration-thickness: 2px; text-underline-offset: 2px; text-decoration-color: var(--line-strong);
  }
  .doc-link:hover { text-decoration-color: var(--gold); }
  .bottom-cancel { display: flex; justify-content: flex-end; }

  @container page (max-width: 600px) {
    .cred-grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
