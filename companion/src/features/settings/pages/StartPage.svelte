<script lang="ts">
  import { tick } from "svelte";
  import companion from "../../../../src-tauri/icons/icon.png";
  import { core } from "../../../core/client.svelte";
  import { openFirstChat } from "../../../platform/window";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";
  import { FIRST_CHAT_EXAMPLE, setWalkthroughState, walkthroughState } from "../walkthrough";
  import ModelPage from "./ModelPage.svelte";

  let { store, onmodel, onskip }: { store: SettingsStore; onmodel: () => void; onskip: () => void } = $props();
  const ready = $derived(core.connected && core.model.state === "ready");
  let readyHeading = $state<HTMLHeadingElement>();
  let hadSetupStep = false;
  let opening = $state(false);
  let chatError = $state("");

  $effect(() => {
    if (!ready) hadSetupStep = true;
    else if (hadSetupStep) {
      hadSetupStep = false;
      void tick().then(() => readyHeading?.focus());
    }
  });

  function skip() {
    setWalkthroughState("finished");
    onskip();
  }

  async function tryChat() {
    const previous = walkthroughState();
    opening = true;
    chatError = "";
    setWalkthroughState("finished");
    try {
      await openFirstChat();
    } catch {
      if (previous === "in-progress") setWalkthroughState(previous);
      chatError = "Could not open chat. Double-click the SPA character on your desktop to open it.";
    } finally {
      opening = false;
    }
  }
</script>

<div class="progress">
  <ol class="steps" aria-label="Setup progress">
    <li class:current={!ready} aria-current={!ready ? "step" : undefined}>1. Set up a model</li>
    <li class:current={ready} aria-current={ready ? "step" : undefined}>2. Try SPA</li>
  </ol>
  {#if !ready}<button class="ghost" onclick={skip}>Skip walkthrough</button>{/if}
</div>

{#if ready}
  <section class="intro ready" aria-labelledby="ready-title">
    <div>
      <h2 id="ready-title" bind:this={readyHeading} tabindex="-1">Your model is ready</h2>
      <p>Ask SPA a question, get help with a draft, or ask it to work with a file you choose.</p>
      <div class="try">
        <span>Try asking</span>
        <q>{FIRST_CHAT_EXAMPLE}</q>
      </div>
      <button class="primary" onclick={tryChat} disabled={opening}>{opening ? "Opening…" : "Open chat with this example"}</button>
      {#if chatError}<p class="chat-error" role="alert">{chatError}</p>{/if}
    </div>
    <img src={companion} alt="" width="136" height="136" />
  </section>
{:else}
  <section class="intro" aria-labelledby="welcome-title">
    <div>
      <h2 id="welcome-title">Meet your Small Personal Agent</h2>
      <p>SPA answers questions, drafts text and uses the tools you allow. Choose a starter model to run chats on this computer.</p>
    </div>
    <img src={companion} alt="" width="136" height="136" />
  </section>
  <ModelPage {store} guided />
{/if}

<section class="guide" aria-labelledby="controls-title">
  <h2 id="controls-title">Use SPA day to day</h2>
  <dl>
    <div>
      <dt><Icon name="face" size={15} /> Open a chat</dt>
      <dd>Double-click the desktop character. Type a request and press Enter to send it.</dd>
    </div>
    <div>
      <dt><Icon name="shield" size={15} /> Review actions</dt>
      <dd>Manual mode is the default. When SPA asks, review the action before allowing it. Settings lets you manage tools and see recent activity.</dd>
    </div>
    <div>
      <dt><Icon name="bolt" size={15} /> Pause or stop</dt>
      <dd>Use the controls in chat. Press <kbd>Ctrl+Alt+Shift+K</kbd> to stop SPA from anywhere.</dd>
    </div>
  </dl>
  <p>Local chats can run offline after setup. Web tools and remote integrations need a connection.</p>
</section>

<div class="actions">
  <button class="ghost" onclick={onmodel}>Model settings</button>
  {#if ready}<button class="ghost" onclick={skip}>Done</button>{/if}
</div>

<style>
  .progress { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
  .steps { flex: 1 0 min(100%, 230px); display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 0; padding: 0; list-style: none; }
  .steps li { padding: 8px 0 9px; border-bottom: 2px solid var(--line); font-size: 13px; color: var(--muted); }
  .steps .current { border-color: var(--gold); color: var(--navy); font-weight: 700; }
  .intro { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: clamp(8px, 2.4cqi, 26px); padding: clamp(8px, 2cqi, 18px) 0; }
  .intro h2 { margin: 0; font-size: clamp(23px, 5.4cqi, 38px); line-height: 1.06; letter-spacing: -.035em; color: var(--navy); text-wrap: balance; }
  .intro h2[tabindex="-1"]:focus { outline: none; }
  .intro p { margin: 9px 0 0; max-width: 55ch; font-size: 14px; line-height: 1.55; color: var(--muted); }
  .intro img { width: clamp(62px, 20cqi, 120px); height: auto; image-rendering: pixelated; }
  .ready { background: var(--cream); padding-inline: clamp(12px, 3cqi, 24px); }
  .try { display: grid; gap: 2px; margin: 14px 0 10px; }
  .try span { font-size: 12px; color: var(--muted); }
  .try q { color: var(--navy); font-weight: 650; }
  .intro .chat-error { color: var(--dest); }
  .guide { padding: 12px 0 0; }
  .guide h2 { margin: 0; color: var(--navy); font-size: 16px; }
  .guide dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 18px; margin: 9px 0 0; }
  .guide dl div { border-top: 1px solid var(--line); padding: 9px 0 0; }
  .guide dt { display: flex; gap: 7px; align-items: center; color: var(--navy); font-weight: 650; font-size: 13px; }
  .guide dd, .guide p { margin: 4px 0 0; font-size: 13px; line-height: 1.45; color: var(--muted); }
  .guide p { margin-top: 12px; }
  kbd { font: inherit; color: var(--navy); white-space: nowrap; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  @container page (max-width: 470px) {
    .guide dl { grid-template-columns: 1fr; }
  }
</style>
