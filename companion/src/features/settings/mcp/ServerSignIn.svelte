<script lang="ts">
  // Sign-in controls for a manual URL server (ADR-0031).
  // New sign-in methods register in authModes.ts and render their branch here.
  import { activeManualAuth, canStartSignIn, MANUAL_AUTH_OPTIONS, type ManualAuthMode } from "./authModes";
  import type { SignInState } from "./mcpLogic";

  let {
    server,
    savedServer,
    signedIn,
    signInState,
    onSetAuth,
    onStartSignIn,
    onCancelSignIn,
    onSignOut,
  }: {
    server: any;
    savedServer: any | undefined;
    signedIn: boolean;
    signInState: SignInState | undefined;
    onSetAuth: (server: any, mode: ManualAuthMode) => void;
    onStartSignIn: (server: any) => Promise<void>;
    onCancelSignIn: (server: any) => Promise<void>;
    onSignOut: (server: any) => Promise<void>;
  } = $props();

  const activeAuth = $derived(activeManualAuth(server.auth));
</script>

<div class="keys span2">
  <div class="keys-head">
    <b>Sign-in</b>
    <small>For services that ask you to sign in with your account in the browser (OAuth).</small>
  </div>
  <div class="signin">
    <div class="seg small" role="group" aria-label="Sign-in">
      {#each MANUAL_AUTH_OPTIONS as opt (opt.id)}
        <button class:on={activeAuth === opt.id} onclick={() => onSetAuth(server, opt.id)}>{opt.label}</button>
      {/each}
    </div>
    {#if activeAuth === "oauth"}
      {#if !canStartSignIn(server, savedServer)}
        <span class="muted small">Save first, then sign in.</span>
      {:else if signedIn}
        <span class="chip ok">signed in</span>
        <button class="ghost" onclick={() => onSignOut(server)}>Sign out</button>
      {:else if signInState?.state === "waiting"}
        <span class="chip warn">finish in your browser…</span>
        <button class="ghost" onclick={() => onCancelSignIn(server)}>Cancel</button>
      {:else}
        <button class="primary" onclick={() => onStartSignIn(server)}>Sign in</button>
      {/if}
    {/if}
  </div>
  {#if signInState?.state === "failed"}<p class="note err">{signInState.detail}</p>{/if}
</div>

<style>
  .keys { display: flex; flex-direction: column; gap: 8px; padding-top: 10px; border-top: 2px solid var(--cream); }
  .keys-head { display: flex; flex-direction: column; gap: 2px; }
  .keys-head b { font-size: 12.5px; }
  .keys-head small { color: var(--muted); font-size: 12px; line-height: 1.45; }
  .signin { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .small { font-size: 12px; }
  .note.err { color: var(--dest); }
</style>
