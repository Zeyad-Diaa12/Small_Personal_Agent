<script lang="ts">
  // The chat's title bar: who SPA is and what it is doing, Chat | Inbox tabs, Undo Drawer,
  // width toggle (360px / 480px), past chats, new chat, settings, hide and quit.
  import { core } from "../../core/client.svelte";
  import { openSettings, quitApp } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import Sprite from "../character/Sprite.svelte";

  let {
    confirmQuit = $bindable(false),
    activeTab = "chat",
    ontab,
    undoOpen = false,
    onundo,
    wide = false,
    onwidth,
    onnew,
    onhistory,
    historyOpen = false,
    pendingActions = 0,
    onclose,
  }: {
    confirmQuit?: boolean;
    activeTab?: "chat" | "inbox";
    ontab?: (tab: "chat" | "inbox") => void;
    undoOpen?: boolean;
    onundo?: () => void;
    wide?: boolean;
    onwidth?: () => void;
    onnew: () => void;
    onhistory: () => void;
    historyOpen?: boolean;
    pendingActions?: number;
    onclose: () => void;
  } = $props();

  const inboxTotal = $derived(core.unreadNotices + pendingActions);
  const inboxLabel = $derived.by(() => {
    const parts: string[] = [];
    if (pendingActions > 0) parts.push(`${pendingActions} pending action${pendingActions === 1 ? "" : "s"}`);
    if (core.unreadNotices > 0) parts.push(`${core.unreadNotices} unread notice${core.unreadNotices === 1 ? "" : "s"}`);
    return parts.join(", ");
  });

  const connecting = $derived(!core.connected);
  const ready = $derived(core.connected && core.model.state === "ready");
  const modelLine = $derived(
    connecting ? "waking up"
    : core.model.state === "ready" ? (core.model.alias ?? "ready")
    : core.model.state === "standby" ? "Standby (RAM freed)"
    : core.model.state === "warming" ? "Warming local model…"
    : core.model.state === "starting" ? `loading ${core.model.alias ?? "the model"}`
    : core.model.state === "measuring" ? "measuring speed"
    : core.model.state === "missing" ? "no model set up"
    : core.model.state === "error" ? "model problem" : core.model.state,
  );
  // How full the model's memory is (ADR-0037), with the summary point as a tick.
  const ctx = $derived(core.context);
  const fill = $derived(ctx ? Math.min(1, ctx.tokens / ctx.window) : 0);
  const pastPoint = $derived(!!ctx && ctx.tokens > ctx.point);
  const n = (v: number) => v.toLocaleString("en-US");
  const meterTitle = $derived(ctx
    ? `Model memory: ${ctx.estimated ? "about " : ""}${n(ctx.tokens)} of ${n(ctx.window)} tokens. Older messages are summarized past ${n(ctx.point)}.`
    : "");
  // A cloud model is always labelled as one (ADR-0043): "Cloud · OpenRouter · model".
  const idleLine = $derived(ready ? (core.model.label || `${modelLine} · local`) : modelLine);
  const statusLine = $derived(
    core.stopped ? "Stopped"
    : core.approvals.length || core.waiting !== null ? "Waiting for you"
    : core.busy ? (core.status || "Working")
    : idleLine,
  );
</script>

<header data-tauri-drag-region>
  <span class="avatar" aria-hidden="true"><Sprite anim={core.anim} scale={1} frame="portrait" /></span>
  <span class="who" data-tauri-drag-region>
    <b data-tauri-drag-region>SPA <span class="dot" class:ready class:busy={core.busy} class:off={connecting || core.stopped || core.standby}></span></b>
    <small data-tauri-drag-region title={core.model.detail ? `${statusLine} · ${core.model.detail}` : statusLine}>{statusLine}</small>
  </span>
  <span class="tools">
    {#if onundo}
      <button class="ic" class:on={undoOpen} title="Undo recent file changes" aria-label="Undo drawer" aria-pressed={undoOpen} onclick={onundo}>
        <Icon name="undo" size={13} />
      </button>
    {/if}
    {#if onwidth}
      <button class="ic" class:on={wide} title={wide ? "Narrow chat (360px)" : "Wide chat (480px)"} aria-label={wide ? "Switch to narrow width" : "Switch to wide width"} aria-pressed={wide} onclick={onwidth}>
        <Icon name="expand" size={13} />
      </button>
    {/if}
    <button class="ic" class:on={historyOpen} title="Chats" aria-label="Chats" aria-pressed={historyOpen} onclick={onhistory}><Icon name="list" size={14} /></button>
    <button class="ic" title="New chat" aria-label="New chat" onclick={onnew} disabled={core.busy}><Icon name="plus" size={14} /></button>
    <button class="ic" title="Settings" aria-label="Settings" onclick={() => openSettings()}><Icon name="gear" size={14} /></button>
    <button class="ic" title="Hide chat (Esc)" aria-label="Hide chat" onclick={onclose}><Icon name="minus" size={14} /></button>
    <button class="ic" title="Quit SPA" aria-label="Quit SPA" onclick={() => (confirmQuit = true)}><Icon name="close" size={14} /></button>
  </span>
</header>

{#if ontab}
  <div class="tabs" role="tablist" aria-label="Chat and proactive inbox">
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === "chat"}
      class:on={activeTab === "chat"}
      onclick={() => ontab("chat")}
    >
      <Icon name="chat" size={11} /> Chat
    </button>
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === "inbox"}
      class:on={activeTab === "inbox"}
      title={inboxLabel ? `Inbox (${inboxLabel})` : "Inbox"}
      onclick={() => ontab("inbox")}
    >
      <Icon name="bell" size={11} /> Inbox
      {#if inboxTotal > 0}
        <span class="pip" aria-label={inboxLabel || `${inboxTotal} unread`}>{inboxTotal > 9 ? "9+" : inboxTotal}</span>
      {/if}
    </button>
  </div>
{/if}

{#if ctx && activeTab === "chat"}
  <div class="meter" class:past={pastPoint} role="meter" aria-label="Model memory" aria-valuemin={0}
    aria-valuemax={ctx.window} aria-valuenow={ctx.tokens} aria-valuetext={meterTitle} title={meterTitle}>
    <span class="fill" style="width:{fill * 100}%"></span>
    <span class="tick" style="left:{Math.min(1, ctx.point / ctx.window) * 100}%"></span>
  </div>
{/if}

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
    display: flex; align-items: center; gap: 8px; height: 50px; padding: 0 6px 0 10px; flex: none;
    background: var(--navy); color: var(--cream);
  }
  .avatar { width: 32px; height: 32px; flex: none; overflow: hidden; background: var(--navy-2); border: 2px solid var(--navy-border); display: flex; align-items: flex-start; justify-content: center; }
  .avatar :global(canvas) { flex: none; margin-top: -1px; }
  .who { display: flex; flex-direction: column; min-width: 0; flex: 1; line-height: 1.25; gap: 1px; }
  .who b { font-size: 13.5px; letter-spacing: 0.06em; display: flex; align-items: center; gap: 6px; }
  .who small { font-size: 11px; color: #cbc2af; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 7px; height: 7px; background: var(--gold); flex: none; }
  .dot.ready { background: var(--ok-bright); }
  .dot.busy { background: var(--gold); animation: blink 1s steps(2) infinite; }
  .dot.off { background: var(--placeholder); }
  @keyframes blink { 50% { opacity: 0.35; } }
  .tools { display: flex; gap: 1px; flex: none; }
  .ic { width: 27px; height: 27px; padding: 0; display: grid; place-items: center; border: 0; background: transparent; color: var(--cream); box-shadow: none; }
  .ic:hover:not(:disabled) { background: rgba(244, 236, 216, 0.16); box-shadow: none; }
  .ic:active:not(:disabled) { transform: none; }
  .ic:disabled { opacity: 0.35; }
  .ic.on { background: rgba(244, 236, 216, 0.22); color: var(--gold); }

  .tabs {
    display: grid; grid-template-columns: 1fr 1fr; flex: none;
    background: var(--navy-2); border-top: 1px solid var(--navy-border); border-bottom: 2px solid var(--navy);
  }
  .tabs button {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    min-height: 30px; padding: 4px 10px; border: 0; border-bottom: 3px solid transparent;
    background: transparent; color: #cbc2af; font-size: 12px; font-weight: 700; box-shadow: none;
  }
  .tabs button:hover:not(.on) { background: rgba(244, 236, 216, 0.08); color: var(--cream); box-shadow: none; }
  .tabs button.on { background: var(--paper); color: var(--navy); border-bottom-color: var(--gold); }
  .pip {
    min-width: 16px; height: 16px; padding: 0 4px; font-size: 10px; font-weight: 800; line-height: 16px;
    background: var(--gold); color: var(--navy); text-align: center; font-variant-numeric: tabular-nums;
  }

  .meter { position: relative; height: 5px; flex: none; background: var(--navy-2); }
  .meter .fill { position: absolute; inset: 0 auto 0 0; background: var(--ok-bright); transition: width 300ms ease-out; }
  .meter.past .fill { background: var(--gold); }
  .meter .tick { position: absolute; top: 0; bottom: 0; width: 2px; margin-left: -1px; background: var(--cream); opacity: 0.8; }
  .quit {
    display: flex; flex-direction: column; gap: 8px; padding: 10px 14px; font-size: 12.5px;
    background: var(--dest-soft); border-bottom: 2px solid var(--dest); color: var(--dest-ink);
  }
  .row { display: flex; gap: 8px; justify-content: flex-end; }

  @media (prefers-reduced-motion: reduce) {
    .dot.busy { animation: none !important; }
    .meter .fill { transition: none; }
  }
</style>
