<script lang="ts">
  // The right-click menu on the character. The window closes it and runs the chosen action.
  // Icons are drawn at exactly twice their 11-pixel grid (22px) so every pixel stays sharp.
  // The top line says what SPA is doing now, from the core's real state (ADR-0021).
  import { shortcutLabel } from "../../platform/shortcuts.svelte";
  import Icon from "../../ui/Icon.svelte";

  let {
    chatOpen,
    canSleep,
    status,
    tone,
    busy,
    modelLabel = null,
    isCloud = false,
    standby = false,
    watchesActive = null,
    onToggleWatches = null,
    onchat,
    onsleep,
    onstop,
    onsettings,
    onquit,
  }: {
    chatOpen: boolean;
    canSleep: boolean;
    status: string;
    tone: "ok" | "work" | "ask" | "notice" | "error" | "off";
    busy: boolean;
    modelLabel?: string | null;
    isCloud?: boolean;
    standby?: boolean;
    watchesActive?: boolean | null;
    onToggleWatches?: (() => void) | null;
    onchat: () => void;
    onsleep: () => void;
    onstop: () => void;
    onsettings: () => void;
    onquit: () => void;
  } = $props();

  const modelSummary = $derived(
    isCloud
      ? `Cloud · ${modelLabel || "Cloud model"}`
      : standby
        ? "Standby (RAM freed)"
        : modelLabel
          ? `Local · ${modelLabel}`
          : null,
  );
</script>

<div class="menu" role="menu" aria-label="SPA">
  <p class="state" role="presentation"><span class="led {tone}"></span><b>SPA</b><span class="what">{status}</span></p>
  {#if modelSummary}
    <p class="model-line" class:cloud={isCloud} class:standby={standby && !isCloud} role="presentation" title={modelSummary}>
      <span class="led" class:cloud={isCloud} class:standby={standby && !isCloud} class:local={!isCloud && !standby}></span>
      <span class="what">{modelSummary}</span>
    </p>
  {/if}
  <button role="menuitem" onclick={onchat}>
    <span class="ic"><Icon name="bubble" size={22} /></span>{chatOpen ? "Hide chat" : "Open chat"}
  </button>
  {#if busy}
    <button role="menuitem" class="bad" onclick={onstop} title={shortcutLabel("stop_all") || undefined}>
      <span class="ic"><Icon name="stop" size={22} /></span>Stop all
    </button>
  {/if}
  {#if onToggleWatches && watchesActive !== null}
    <button role="menuitem" onclick={onToggleWatches}>
      <span class="ic"><Icon name={watchesActive ? "pause" : "play"} size={22} /></span>{watchesActive ? "Pause watches" : "Resume watches"}
    </button>
  {/if}
  <button role="menuitem" onclick={onsleep} disabled={!canSleep} title={canSleep ? undefined : "Busy right now"}>
    <span class="ic"><Icon name="sleep" size={22} /></span>Sleep now
  </button>
  <button role="menuitem" onclick={onsettings}>
    <span class="ic"><Icon name="gear" size={22} /></span>Settings
  </button>
  <hr />
  <button role="menuitem" class="bad" onclick={onquit}>
    <span class="ic"><Icon name="power" size={22} /></span>Quit SPA
  </button>
</div>

<style>
  .menu {
    position: absolute; z-index: 6; top: 6px; left: 6px; right: 6px; display: flex; flex-direction: column; gap: 2px;
    background: var(--paper); border: 2px solid var(--navy); box-shadow: 3px 3px 0 rgba(18, 26, 44, 0.4); padding: 0 4px 4px;
  }
  .state {
    display: flex; align-items: center; gap: 7px; margin: 0 -4px 3px; padding: 6px 10px;
    background: var(--navy); color: var(--cream); font-size: 11.5px; min-width: 0;
  }
  .state b { font-size: 12px; letter-spacing: 0.04em; color: var(--gold); }
  .model-line {
    display: flex; align-items: center; gap: 7px; margin: -3px -4px 3px; padding: 4px 10px;
    background: var(--navy-2); color: var(--cream); font-size: 11px; font-weight: 600; min-width: 0;
    border-top: 1px solid var(--navy-border);
  }
  .model-line.cloud { background: #1d3c68; color: #eef6ff; }
  .model-line.standby { color: var(--line); }
  .what { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; color: inherit; }
  .led { width: 8px; height: 8px; flex: none; background: #8a826f; }
  .led.ok, .led.local { background: #8fd18f; }
  .led.work { background: var(--gold); animation: blink 1s steps(2) infinite; }
  .led.ask { background: #ff9b6a; }
  .led.notice { background: #6aa8e8; }
  .led.error { background: #e0605a; }
  .led.cloud { background: #6aa8e8; box-shadow: 0 0 0 1px #eef6ff; }
  .led.standby { background: #8a826f; }
  @keyframes blink { 50% { opacity: 0.35; } }
  .menu button {
    display: flex; align-items: center; justify-content: flex-start; gap: 9px; width: 100%; min-height: 32px; padding: 3px 8px 3px 4px;
    border: 0; background: transparent; color: var(--navy); font-size: 13px; font-weight: 600; text-align: left; box-shadow: none;
  }
  .ic { display: grid; place-items: center; width: 22px; height: 22px; color: var(--navy); }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--navy); color: var(--cream); outline: none; box-shadow: none; }
  .menu button:hover:not(:disabled) .ic, .menu button:focus-visible .ic { color: var(--gold); }
  .menu button:active:not(:disabled) { transform: none; }
  .menu button:disabled { opacity: 0.4; }
  .menu .bad, .menu .bad .ic { color: var(--dest); }
  .menu .bad:hover:not(:disabled), .menu .bad:focus-visible { background: var(--dest); color: #fff; }
  .menu .bad:hover:not(:disabled) .ic, .menu .bad:focus-visible .ic { color: #fff; }
  hr { margin: 1px 4px; border: 0; border-top: 2px dotted var(--line); }
  @media (prefers-reduced-motion: reduce) {
    .led.work { animation: none; }
  }
</style>
