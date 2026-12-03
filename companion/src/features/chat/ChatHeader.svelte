<script lang="ts">
  // The chat's title bar: who SPA is and what it is doing, plus past chats, new chat,
  // settings, hide and quit (with a confirm). Dragging the bar moves the window.
  import { core } from "../../core/client.svelte";
  import { openSettings, quitApp } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import Sprite from "../character/Sprite.svelte";

  let {
    confirmQuit = $bindable(false),
    onnew,
    onhistory,
    historyOpen = false,
    onclose,
  }: { confirmQuit?: boolean; onnew: () => void; onhistory: () => void; historyOpen?: boolean; onclose: () => void } = $props();

  const connecting = $derived(!core.connected);
  const ready = $derived(core.connected && core.model.state === "ready");
  const modelLine = $derived(
    connecting ? "waking up"
    : core.model.state === "ready" ? (core.model.alias ?? "ready")
    : core.model.state === "starting" ? `loading ${core.model.alias ?? "the model"}`
    : core.model.state === "measuring" ? "measuring speed"
    : core.model.state === "missing" ? "no model set up"
    : core.model.state === "error" ? "model problem" : core.model.state,
  );
  const statusLine = $derived(
    core.stopped ? "Stopped" : core.approvals.length ? "Waiting for you" : core.busy ? (core.status || "Working") : `${modelLine} · local`,
  );
</script>

<header data-tauri-drag-region>
  <span class="avatar" aria-hidden="true"><Sprite anim={core.anim} scale={1} /></span>
  <span class="who" data-tauri-drag-region>
    <b data-tauri-drag-region>SPA <span class="dot" class:ready class:busy={core.busy} class:off={connecting || core.stopped}></span></b>
    <small data-tauri-drag-region title={core.model.detail ? `${statusLine} · ${core.model.detail}` : statusLine}>{statusLine}</small>
  </span>
  <span class="tools">
    <button class="ic" class:on={historyOpen} title="Chats" aria-label="Chats" aria-pressed={historyOpen} onclick={onhistory}><Icon name="list" size={14} /></button>
    <button class="ic" title="New chat" aria-label="New chat" onclick={onnew} disabled={core.busy}><Icon name="plus" size={14} /></button>
    <button class="ic" title="Settings" aria-label="Settings" onclick={() => openSettings()}><Icon name="gear" size={14} /></button>
    <button class="ic" title="Hide chat (Esc)" aria-label="Hide chat" onclick={onclose}><Icon name="minus" size={14} /></button>
    <button class="ic" title="Quit SPA" aria-label="Quit SPA" onclick={() => (confirmQuit = true)}><Icon name="close" size={14} /></button>
  </span>
</header>

{#if confirmQuit}
  <div class="quit" role="alertdialog" aria-label="Quit SPA?">
    <span>Quit SPA? The agent and the model stop too.</span>
    <span class="row">
      <button class="ghost" onclick={() => (confirmQuit = false)}>Stay</button>
      <button class="danger" onclick={() => quitApp()}>Quit</button>
    </span>
  </div>
{/if}

<style>
  header {
    display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 6px 0 10px; flex: none;
    background: var(--navy); color: var(--cream);
  }
  .avatar { width: 34px; height: 34px; flex: none; overflow: hidden; background: #2c3b5e; box-shadow: inset 0 0 0 2px #3b4c74; position: relative; }
  .avatar :global(canvas) { position: absolute; left: -7px; top: -24px; }
  .who { display: flex; flex-direction: column; min-width: 0; flex: 1; line-height: 1.25; gap: 1px; }
  .who b { font-size: 14px; letter-spacing: 0.06em; display: flex; align-items: center; gap: 7px; }
  .who small { font-size: 11.5px; color: #b9b1a0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 7px; height: 7px; background: var(--gold); flex: none; }
  .dot.ready { background: #8fd18f; }
  .dot.busy { background: var(--gold); animation: blink 1s steps(2) infinite; }
  .dot.off { background: #8a826f; }
  @keyframes blink { 50% { opacity: 0.35; } }
  .tools { display: flex; gap: 2px; }
  .ic { width: 30px; height: 30px; padding: 0; display: grid; place-items: center; border: 0; background: transparent; color: var(--cream); }
  .ic:hover:not(:disabled) { background: rgba(244, 236, 216, 0.14); }
  .ic:disabled { opacity: 0.35; }
  .ic.on { background: rgba(244, 236, 216, 0.2); color: var(--gold); }

  .quit {
    display: flex; flex-direction: column; gap: 8px; padding: 10px 14px; font-size: 12.5px;
    background: #fbe9e5; border-bottom: 2px solid var(--dest); color: #6e2a1f;
  }
  .row { display: flex; gap: 8px; justify-content: flex-end; }

  @media (prefers-reduced-motion: reduce) {
    .dot.busy { animation: none !important; }
  }
</style>
