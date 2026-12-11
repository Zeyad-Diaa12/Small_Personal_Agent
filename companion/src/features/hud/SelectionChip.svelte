<script lang="ts">
  // Removable chip for ephemeral selected text captured via the opt-in Summon hotkey (ADR-0059).
  import type { SelectionAttachment } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";

  let {
    selection,
    onremove,
  }: {
    selection: SelectionAttachment;
    onremove: () => void;
  } = $props();

  const appLabel = $derived(
    selection.app ? selection.app.replace(/\.exe$/i, "") : null,
  );
  const chars = $derived(selection.text.length);
  const preview = $derived(
    selection.text.length > 140 ? `${selection.text.slice(0, 137)}…` : selection.text,
  );
</script>

<div class="sel-chip" title={preview} role="group" aria-label="Attached selected text">
  <Icon name="copy" size={11} />
  <span class="sel-text">
    <b>Selected text</b> · {chars.toLocaleString("en-US")} {chars === 1 ? "char" : "chars"}{#if appLabel} · {appLabel}{/if}
  </span>
  <button
    type="button"
    class="sel-x"
    aria-label="Remove selected text"
    title="Remove selected text"
    onclick={onremove}
  >
    <Icon name="close" size={9} />
  </button>
</div>

<style>
  .sel-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    max-width: 100%;
    min-width: 0;
    padding: 3px 4px 3px 8px;
    background: var(--gold-soft);
    border: 2px solid var(--navy);
    color: var(--navy);
    font-size: 11.5px;
    line-height: 1.25;
  }
  .sel-chip :global(svg) {
    flex: none;
    color: var(--brown);
  }
  .sel-text {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .sel-text b {
    font-weight: 750;
  }
  .sel-x {
    width: 18px;
    height: 18px;
    min-height: 18px;
    padding: 0;
    flex: none;
    display: grid;
    place-items: center;
    border: 0;
    background: transparent;
    color: var(--navy);
    box-shadow: none;
  }
  .sel-x:hover,
  .sel-x:focus-visible {
    background: var(--navy);
    color: var(--cream);
    box-shadow: none;
  }
</style>
