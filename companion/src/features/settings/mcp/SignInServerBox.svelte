<script lang="ts">
  // Sign-in server lookup and confirmation box shown before sending any client credentials (ADR-0078).
  import Icon from "../../../ui/Icon.svelte";
  import { hostOf } from "./mcpLogic";
  import { friendlyAuthError, isCrossSite, type AuthServerInfo } from "./ownApp";

  let {
    serverUrl,
    lookingUp,
    lookupInfo,
    lookupError,
    canConfirm = true,
    confirmLabel = "This is right, sign in",
    onLookUp,
    onCancelLookup,
    onConfirm,
    onCancel,
  }: {
    serverUrl: string;
    lookingUp: boolean;
    lookupInfo: AuthServerInfo | null;
    lookupError: string;
    canConfirm?: boolean;
    confirmLabel?: string;
    onLookUp: () => void;
    onCancelLookup: () => void;
    onConfirm: () => void;
    onCancel: () => void;
  } = $props();

  const serverHost = $derived(hostOf(serverUrl));
  const issuerHost = $derived(lookupInfo ? hostOf(lookupInfo.issuer) : "");
  const differentTokenHost = $derived(
    Boolean(lookupInfo && lookupInfo.token_host && issuerHost && lookupInfo.token_host.toLowerCase() !== issuerHost),
  );
  const crossSite = $derived(Boolean(lookupInfo && isCrossSite(serverUrl, lookupInfo.issuer)));
</script>

<div class="signin-server">
  <div class="ss-head">
    <b>Sign-in server</b>
    {#if !lookingUp && !lookupInfo && !lookupError}
      <button
        type="button"
        class="primary"
        disabled={!serverUrl.trim()}
        onclick={onLookUp}
      >Look up sign-in server</button>
    {/if}
  </div>

  {#if lookingUp}
    <div class="ss-status" role="status" aria-live="polite">
      <span class="led wait" aria-hidden="true"></span>
      <span>Looking up the sign-in server… This can take a few seconds.</span>
      <button type="button" class="ghost" onclick={onCancelLookup}>Cancel</button>
    </div>
  {:else if lookupError}
    <div class="ss-error" role="alert">
      <p>{friendlyAuthError(lookupError)}</p>
      <div class="ss-actions">
        <button type="button" class="ghost" onclick={onCancel}>Cancel</button>
        <button type="button" class="primary" onclick={onLookUp}>Try again</button>
      </div>
    </div>
  {:else if lookupInfo}
    <div class="ss-found" role="region" aria-label="Sign-in server found">
      <div class="issuer-box">
        <span class="issuer-lbl">Address found</span>
        <strong class="issuer-addr mono">{lookupInfo.issuer}</strong>
        {#if differentTokenHost}
          <span class="token-host">Token host: <code class="mono">{lookupInfo.token_host}</code></span>
        {/if}
      </div>

      {#if crossSite}
        <p class="cross-site">
          <Icon name="info" size={12} />
          <span>This service signs in through <b>{issuerHost}</b>, which is a different site from <b>{serverHost}</b>. Large services often do this.</span>
        </p>
      {/if}

      <p class="ss-promise">SPA sends your client ID and secret only to this address.</p>

      <div class="ss-actions">
        <button type="button" class="ghost" onclick={onCancel}>Cancel</button>
        <button type="button" class="primary" disabled={!canConfirm} onclick={onConfirm}>{confirmLabel}</button>
      </div>
    </div>
  {:else}
    <small class="muted">SPA looks up the sign-in server and shows it here before sending your client ID or secret.</small>
  {/if}
</div>

<style>
  .signin-server {
    display: flex; flex-direction: column; gap: 8px;
    padding: 10px 12px; border: 2px solid var(--line); background: var(--paper);
    min-width: 0;
  }
  .ss-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
  .ss-head b { font-size: 12.5px; color: var(--navy); }
  .ss-status {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    font-size: 12.5px; color: var(--ink);
  }
  .ss-status span:nth-child(2) { flex: 1 1 180px; }
  .ss-error { display: flex; flex-direction: column; gap: 8px; }
  .ss-error p { margin: 0; font-size: 12.5px; color: var(--dest); line-height: 1.45; }
  .ss-found { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
  .issuer-box {
    display: flex; flex-direction: column; gap: 4px;
    padding: 10px 12px; background: var(--surface-raised); border: 2px solid var(--navy);
    min-width: 0;
  }
  .issuer-lbl { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .issuer-addr {
    font-size: 14.5px !important; font-weight: 700; color: var(--navy) !important;
    line-height: 1.35; overflow-wrap: anywhere;
  }
  .token-host { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  .token-host code { font-size: 12px; color: var(--navy); }
  .cross-site {
    display: flex; align-items: flex-start; gap: 6px; margin: 0;
    font-size: 12px; line-height: 1.45; color: var(--muted);
  }
  .cross-site :global(svg) { margin-top: 2px; flex: none; }
  .ss-promise { margin: 0; font-size: 12.5px; font-weight: 650; color: var(--ink); line-height: 1.4; }
  .ss-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
</style>
