<script lang="ts">
  // Sign-in controls for a manual URL server (ADR-0031, ADR-0078).
  // Order for "Your own app": URL (above) -> Make an app -> Client ID & secret -> Sign-in server.
  import { onDestroy } from "svelte";
  import { activeManualAuth, MANUAL_AUTH_OPTIONS, type ManualAuthMode } from "./authModes";
  import type { ServerPatch, SignInState } from "./mcpLogic";
  import {
    appSettingsChange,
    canStartSignIn,
    createLookupTracker,
    friendlyAuthError,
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
    server,
    savedServer,
    signedIn,
    hasAppSecret = false,
    signInState,
    onSetAuth,
    onEdit,
    onLookUpAuthServer,
    onConfirmOwnApp,
    onSaveAppChanges,
    onRevertAppChanges,
    onSetAppSecret,
    onDeleteAppSecret,
    onStartSignIn,
    onCancelSignIn,
    onSignOut,
  }: {
    server: any;
    savedServer: any | undefined;
    signedIn: boolean;
    hasAppSecret?: boolean;
    signInState: SignInState | undefined;
    onSetAuth: (server: any, mode: ManualAuthMode) => void;
    onEdit: (server: any, patch: ServerPatch) => void;
    onLookUpAuthServer: (url: string) => Promise<AuthServerInfo>;
    onConfirmOwnApp: (server: any, input: ConnectFormInput) => Promise<void>;
    onSaveAppChanges: (server: any) => Promise<void>;
    onRevertAppChanges: (server: any) => void;
    onSetAppSecret: (serverId: string, secret: string) => Promise<boolean>;
    onDeleteAppSecret: (serverId: string) => Promise<void>;
    onStartSignIn: (server: any) => Promise<void>;
    onCancelSignIn: (server: any) => Promise<void>;
    onSignOut: (server: any) => Promise<void>;
  } = $props();

  const tracker = createLookupTracker();
  const activeAuth = $derived(activeManualAuth(server.auth));
  const activeOption = $derived(MANUAL_AUTH_OPTIONS.find((o) => o.id === activeAuth));
  const isSaved = $derived(savedServer !== undefined);
  const redirectHost = $derived<RedirectHost>(server.redirect_host === "localhost" ? "localhost" : "127.0.0.1");
  const isOwnClient = $derived(activeAuth === "own_app" || activeAuth === "service");
  const isWaiting = $derived(signInState?.state === "waiting" || signInState?.state === "connecting");

  let secret = $state(""); // kept only in this open form; cleared on send, lookup error, or close
  let scopesText = $state("");
  let syncedScopesFor = $state("");
  let lookingUp = $state(false);
  let lookupInfo = $state<AuthServerInfo | null>(null);
  let lookupError = $state("");
  let lastUrl = $state("");
  let savingChanges = $state(false);

  // Sync permissions textarea when opening another server or reverting changes.
  $effect(() => {
    const joined = Array.isArray(server.scopes) ? server.scopes.join("\n") : "";
    const key = server.id;
    const parsed = parseScopes(scopesText);
    if (syncedScopesFor !== key || (parsed.scopes.join("\n") !== joined && parsed.invalid.length === 0)) {
      syncedScopesFor = key;
      scopesText = joined;
    }
  });

  // Invalidate any in-flight or stale lookup whenever the URL changes.
  $effect(() => {
    const curUrl = server.url ?? "";
    if (lastUrl && lastUrl !== curUrl) {
      tracker.cancel();
      lookingUp = false;
      lookupInfo = null;
      lookupError = "";
    }
    lastUrl = curUrl;
  });

  onDestroy(() => {
    tracker.cancel();
    secret = "";
  });

  const parsedScopes = $derived(parseScopes(scopesText));
  const changeWarning = $derived(appSettingsChange(savedServer, server));
  const readyToSignIn = $derived(canStartSignIn(server, savedServer));
  const canConfirm = $derived(
    Boolean(
      lookupInfo &&
        (server.client_id ?? "").trim() &&
        parsedScopes.invalid.length === 0 &&
        (activeAuth !== "service" || hasAppSecret || secret.trim()),
    ),
  );

  function updateScopes(next: string): void {
    scopesText = next;
    const { scopes, invalid } = parseScopes(next);
    if (invalid.length === 0) {
      onEdit(server, { scopes });
    }
  }

  async function lookUp(): Promise<void> {
    const url = (server.url ?? "").trim();
    if (!url) return;
    const token = tracker.start();
    lookingUp = true;
    lookupInfo = null;
    lookupError = "";
    try {
      const info = await onLookUpAuthServer(url);
      if (!tracker.isCurrent(token)) return;
      lookupInfo = info;
    } catch (e) {
      if (!tracker.isCurrent(token)) return;
      secret = ""; // always clear secret after a lookup error
      lookupError = String((e as Error).message ?? e);
    } finally {
      if (tracker.isCurrent(token)) lookingUp = false;
    }
  }

  function cancelLookup(): void {
    tracker.cancel();
    lookingUp = false;
  }

  function cancelConfirm(): void {
    tracker.cancel();
    lookingUp = false;
    lookupInfo = null;
    lookupError = "";
    secret = "";
  }

  async function confirmSignIn(): Promise<void> {
    if (!lookupInfo || !canConfirm) return;
    const typedSecret = secret;
    secret = ""; // clear as soon as sent
    const info = lookupInfo;
    lookupInfo = null;
    onEdit(server, { issuer: info.issuer });
    await onConfirmOwnApp(server, {
      client_id: (server.client_id ?? "").trim(),
      secret: typedSecret,
      issuer: info.issuer,
      scopes: parsedScopes.scopes,
      redirect_host: redirectHost,
    });
  }

  async function saveChanges(): Promise<void> {
    savingChanges = true;
    try {
      await onSaveAppChanges(server);
    } finally {
      savingChanges = false;
    }
  }

  function switchAuth(mode: ManualAuthMode): void {
    tracker.cancel();
    lookupInfo = null;
    lookupError = "";
    lookingUp = false;
    secret = "";
    onSetAuth(server, mode);
  }
</script>

<div class="keys span2">
  <div class="keys-head">
    <b>Sign-in</b>
    <small>{activeOption?.description ?? ""}</small>
  </div>

  <div class="seg small" role="group" aria-label="Sign-in method">
    {#each MANUAL_AUTH_OPTIONS as opt (opt.id)}
      <button type="button" disabled={isWaiting} class:on={activeAuth === opt.id} onclick={() => switchAuth(opt.id)}>{opt.label}</button>
    {/each}
  </div>

  {#if activeAuth === "oauth"}
    <div class="signin">
      {#if !readyToSignIn}
        <span class="muted small">Save first, then sign in.</span>
      {:else if signedIn}
        <span class="chip ok">signed in</span>
        <button type="button" class="primary" onclick={() => onStartSignIn(server)}>Sign in again</button>
        <button type="button" class="ghost" onclick={() => onSignOut(server)}>Sign out</button>
      {:else if signInState?.state === "waiting"}
        <span class="chip warn">finish in your browser…</span>
        <button type="button" class="ghost" onclick={() => onCancelSignIn(server)}>Cancel</button>
      {:else}
        <button type="button" class="primary" onclick={() => onStartSignIn(server)}>Sign in</button>
      {/if}
    </div>
    {#if readyToSignIn && signedIn}
      <small class="muted">Signing in again ends trusted for Auto, Never ask and always allow for this server.</small>
    {/if}
  {:else if isOwnClient}
    <div class="own-app-panel">
      <fieldset class="lockable" disabled={isWaiting}>
      {#if activeAuth === "own_app"}
        <section class="own-section" aria-label="Make an app with the service">
          <b class="sub-head">Make an app with the service</b>
          <ReturnAddress
            {redirectHost}
            offeredUris={lookupInfo?.redirect_uris}
            allowLocalhostSwitch={true}
            onChangeHost={(host) => onEdit(server, { redirect_host: host })}
          />
          <ScopesEditor
            id={`srv-scopes-${server.id}`}
            value={scopesText}
            offered={lookupInfo?.scopes_offered ?? []}
            onChange={updateScopes}
          />
        </section>
      {/if}

      <section class="own-section" aria-label="Client ID and secret">
        <b class="sub-head">Client ID and secret</b>
        <div class="cred-grid">
          <label class="cred-lbl">
            <span>Client ID</span>
            <input
              id={`srv-cid-${server.id}`}
              type="text"
              autocomplete="off"
              spellcheck="false"
              placeholder="Paste client ID"
              value={server.client_id ?? ""}
              oninput={(e) => onEdit(server, { client_id: e.currentTarget.value })}
            />
          </label>
          <OwnAppSecretField
            id={`srv-secret-${server.id}`}
            required={activeAuth === "service"}
            hasSaved={hasAppSecret}
            canSaveDirectly={isSaved && changeWarning.keepsSecret && !changeWarning.needsWarning}
            bind:value={secret}
            onSaveDirect={(s) => onSetAppSecret(server.id, s)}
            onDeleteDirect={() => onDeleteAppSecret(server.id)}
          />
        </div>
        {#if activeAuth === "service"}
          <ScopesEditor
            id={`srv-svc-scopes-${server.id}`}
            value={scopesText}
            offered={lookupInfo?.scopes_offered ?? []}
            label="Permissions"
            hint="Optional. One per line."
            onChange={updateScopes}
          />
        {/if}
      </section>

      {#if changeWarning.needsWarning}
        <div class="change-warn" role="alert">
          <p><b>{changeWarning.message}</b> {changeWarning.secretNote}</p>
          <div class="warn-actions">
            <button type="button" class="ghost" disabled={savingChanges} onclick={() => onRevertAppChanges(server)}>Cancel</button>
            <button type="button" class="primary" disabled={savingChanges} onclick={saveChanges}>
              {savingChanges ? "Saving…" : "Save"}
            </button>
          </div>
        </div>
      {/if}
      </fieldset>

      {#if isWaiting}
        <div class="saved-signin" role="status" aria-live="polite">
          <div class="signin">
            <span class="led wait" aria-hidden="true"></span>
            <span class="chip warn">{activeAuth === "service" ? "signing in…" : "finish in your browser…"}</span>
            <button type="button" class="ghost" onclick={() => onCancelSignIn(server)}>Cancel</button>
          </div>
        </div>
      {:else if readyToSignIn}
        <div class="saved-signin">
          <div class="signin">
            <span class="issuer-saved">Sign-in server: <code class="mono">{server.issuer}</code></span>
            {#if signedIn}
              <span class="chip ok">signed in</span>
              <button type="button" class="primary" onclick={() => onStartSignIn(server)}>Sign in again</button>
              <button type="button" class="ghost" onclick={() => onSignOut(server)}>Sign out</button>
            {:else}
              <button type="button" class="primary" onclick={() => onStartSignIn(server)}>Sign in</button>
            {/if}
            {#if !lookingUp && !lookupInfo && !lookupError}
              <button type="button" class="ghost" onclick={() => void lookUp()}>Check again</button>
            {/if}
          </div>
          {#if activeAuth === "own_app" && signedIn}
            <small class="muted">Signing in again ends trusted for Auto, Never ask and always allow for this server.</small>
          {/if}
        </div>
      {/if}

      {#if !isWaiting && (!readyToSignIn || lookingUp || lookupInfo || lookupError)}
        <SignInServerBox
          serverUrl={server.url ?? ""}
          {lookingUp}
          {lookupInfo}
          {lookupError}
          {canConfirm}
          onLookUp={() => void lookUp()}
          onCancelLookup={cancelLookup}
          onConfirm={() => void confirmSignIn()}
          onCancel={cancelConfirm}
        />
      {/if}
    </div>
  {/if}

  {#if signInState?.state === "failed"}
    <p class="note err" role="alert">{friendlyAuthError(signInState.detail ?? "")}</p>
  {/if}
</div>

<style>
  .keys { display: flex; flex-direction: column; gap: 10px; padding-top: 10px; border-top: 2px solid var(--cream); min-width: 0; }
  .keys-head { display: flex; flex-direction: column; gap: 2px; }
  .keys-head b { font-size: 12.5px; }
  .keys-head small { color: var(--muted); font-size: 12px; line-height: 1.45; }
  .seg { align-self: flex-start; }
  .signin { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .own-app-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .lockable { border: 0; padding: 0; margin: 0; min-width: 0; display: flex; flex-direction: column; gap: 12px; }
  .own-section { display: flex; flex-direction: column; gap: 8px; padding-top: 8px; border-top: 2px dashed var(--cream); min-width: 0; }
  .sub-head { font-size: 12.5px; color: var(--navy); }
  .cred-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; align-items: start; }
  .cred-lbl { display: flex; flex-direction: column; gap: 5px; font-size: 12px; font-weight: 700; color: var(--ink); min-width: 0; }
  .cred-lbl input { width: 100%; }
  .saved-signin { display: flex; flex-direction: column; gap: 4px; padding: 8px 10px; background: var(--surface-raised); border: 2px solid var(--line); }
  .issuer-saved { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  .issuer-saved code { font-size: 12px; color: var(--navy); font-weight: 600; }
  .change-warn {
    display: flex; flex-direction: column; gap: 8px;
    padding: 10px 12px; border: 2px solid var(--gold); background: var(--warn-soft);
    font-size: 12.5px; line-height: 1.45; color: var(--warn-ink);
  }
  .change-warn p { margin: 0; }
  .warn-actions { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
  .small { font-size: 12px; }
  small.muted { font-size: 12px; line-height: 1.45; }
  .note.err { color: var(--dest); }

  @container page (max-width: 600px) {
    .cred-grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
