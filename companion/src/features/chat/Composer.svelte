<script lang="ts">
  // The message box. Enter sends, Shift+Enter adds a line; it grows up to 120px.
  import { tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";

  let text = $state("");
  let input: HTMLTextAreaElement | undefined = $state();

  const ready = $derived(core.connected && core.model.state === "ready");
  const placeholder = $derived(
    core.stopped ? "Stopped" : core.busy ? "Working on it…" : !ready ? "Waiting for the model…" : "Ask SPA anything",
  );

  export function focus() {
    input?.focus();
  }

  /** Send ``value`` (the box's text by default) as a new instruction. */
  export async function send(value = text) {
    const t = value.trim();
    if (!t || core.busy || !core.connected) return;
    text = "";
    await tick();
    autosize();
    await core.submit(t);
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    }
  }

  function autosize() {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
  }
</script>

<div class="foot">
  <form class="composer" class:disabled={!ready || core.busy} onsubmit={(e) => { e.preventDefault(); send(); }}>
    <textarea
      bind:this={input}
      bind:value={text}
      rows="1"
      {placeholder}
      aria-label="Message to SPA"
      disabled={!ready || core.busy}
      onkeydown={onKey}
      oninput={autosize}
    ></textarea>
    <button class="send" aria-label="Send" disabled={!ready || core.busy || !text.trim()}>
      <Icon name="send" size={14} />
    </button>
  </form>
  <p class="keys"><kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>Esc</kbd> hide</p>
</div>

<style>
  .foot { flex: none; padding: 10px 12px 8px; border-top: 2px solid var(--cream); background: var(--paper); }
  .composer { display: flex; align-items: flex-end; border: 2px solid var(--navy); background: #fff; }
  .composer.disabled { border-color: var(--line); }
  .composer:focus-within { box-shadow: 3px 3px 0 var(--gold-soft); }
  textarea {
    flex: 1; resize: none; border: 0; background: transparent; padding: 10px; font-size: 13px;
    line-height: 1.4; max-height: 120px; outline: none;
  }
  textarea:focus { outline: none; }
  .send { width: 36px; height: 36px; padding: 0; display: grid; place-items: center; border: 0; background: var(--navy); color: var(--cream); margin: 2px; flex: none; }
  .send:hover:not(:disabled) { background: #2c3b5e; }
  .send:disabled { background: var(--line); color: #fff; opacity: 1; }
  .keys { margin: 6px 2px 0; font-size: 10.5px; color: #9a927f; display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
  .keys kbd { font: inherit; font-weight: 700; color: var(--muted); padding: 0 4px; background: var(--cream); }
</style>
