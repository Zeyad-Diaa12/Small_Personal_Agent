<script lang="ts">
  // The right-click menu on the character. The window closes it and runs the chosen action.
  // Icons are drawn at exactly twice their 11-pixel grid (22px) so every pixel stays sharp.
  import Icon from "../../ui/Icon.svelte";

  let {
    chatOpen,
    canSleep,
    onchat,
    onsleep,
    onsettings,
    onquit,
  }: {
    chatOpen: boolean;
    canSleep: boolean;
    onchat: () => void;
    onsleep: () => void;
    onsettings: () => void;
    onquit: () => void;
  } = $props();
</script>

<div class="menu" role="menu">
  <button role="menuitem" onclick={onchat}>
    <span class="ic"><Icon name="bubble" size={22} /></span>{chatOpen ? "Hide chat" : "Open chat"}
  </button>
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
    background: var(--paper); border: 2px solid var(--navy); box-shadow: 3px 3px 0 rgba(18, 26, 44, 0.4); padding: 4px;
  }
  .menu button {
    display: flex; align-items: center; gap: 9px; width: 100%; min-height: 30px; padding: 3px 8px 3px 4px;
    border: 0; background: transparent; color: var(--navy); font-size: 13px; font-weight: 600; text-align: left;
  }
  .ic { display: grid; place-items: center; width: 22px; height: 22px; color: var(--navy); }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--navy); color: var(--cream); outline: none; }
  .menu button:hover:not(:disabled) .ic, .menu button:focus-visible .ic { color: var(--gold); }
  .menu button:active:not(:disabled) { transform: none; }
  .menu button:disabled { opacity: 0.4; }
  .menu .bad, .menu .bad .ic { color: var(--dest); }
  .menu .bad:hover:not(:disabled), .menu .bad:focus-visible { background: var(--dest); color: #fff; }
  .menu .bad:hover:not(:disabled) .ic, .menu .bad:focus-visible .ic { color: #fff; }
  hr { margin: 1px 4px; border: 0; border-top: 2px dotted var(--line); }
</style>
