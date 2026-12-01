<script lang="ts">
  // The right-click menu on the character. The window closes it and runs the chosen action.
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
  <button role="menuitem" onclick={onchat}><Icon name="chat" size={12} />{chatOpen ? "Hide chat" : "Open chat"}</button>
  <button role="menuitem" onclick={onsleep} disabled={!canSleep}><Icon name="moon" size={12} />Sleep now</button>
  <button role="menuitem" onclick={onsettings}><Icon name="gear" size={12} />Settings</button>
  <button role="menuitem" class="bad" onclick={onquit}><Icon name="close" size={12} />Quit SPA</button>
</div>

<style>
  .menu {
    position: absolute; z-index: 6; top: 6px; left: 8px; right: 8px; display: flex; flex-direction: column;
    background: var(--paper); border: 2px solid var(--navy); box-shadow: 3px 3px 0 rgba(18, 26, 44, 0.35); padding: 3px;
  }
  .menu button { border: 0; background: transparent; justify-content: flex-start; display: flex; gap: 8px; align-items: center; padding: 6px 8px; text-align: left; font-weight: 600; }
  .menu button:hover:not(:disabled) { background: var(--gold-soft); }
  .menu .bad { color: var(--dest); }
</style>
