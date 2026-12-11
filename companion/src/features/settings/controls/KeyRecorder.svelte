<script lang="ts">
  // The keycap that records a shortcut (ADR-0062, spec §4.4). Click, Enter or Space starts
  // recording; the first real key press ends it. Esc cancels, Tab moves on as usual (never
  // traps focus), Backspace or Delete turns the action off. It only captures keys: the page
  // checks and saves them.
  import {
    displayCombo,
    isModifierCode,
    previewMods,
    recordFromEvent,
    type Recorded,
  } from "../../../platform/shortcuts.svelte";

  let {
    label,
    value,
    recording,
    disabled = false,
    describedby,
    onstart,
    oncancel,
    onrecorded,
    onclear,
    onstall,
  }: {
    /** The action's name, for the screen reader label. */
    label: string;
    /** The saved keys ("" = not set). */
    value: string;
    recording: boolean;
    disabled?: boolean;
    describedby?: string;
    onstart: () => void;
    oncancel: () => void;
    onrecorded: (r: Recorded) => void;
    onclear: () => void;
    /** Modifiers were held for 3s and no key arrived: another app probably took the press. */
    onstall: () => void;
  } = $props();

  let cap: HTMLButtonElement | undefined = $state();
  let preview = $state("");
  let stallTimer: ReturnType<typeof setTimeout> | null = null;

  const shown = $derived(value ? displayCombo(value) : "Not set");
  const aria = $derived(
    recording ? `Recording keys for ${label}.` : `${label}: ${value ? displayCombo(value) : "Not set"}. Press Enter to change.`,
  );

  function clearStall(): void {
    if (stallTimer) clearTimeout(stallTimer);
    stallTimer = null;
  }

  $effect(() => {
    if (!recording) {
      preview = "";
      clearStall();
    }
  });

  $effect(() => {
    if (!recording) return;
    // A window switch cancels, like a blur.
    const away = () => oncancel();
    addEventListener("blur", away);
    return () => removeEventListener("blur", away);
  });

  $effect(() => () => clearStall());

  function onKeyDown(e: KeyboardEvent): void {
    if (!recording) return; // Enter and Space click the button, which starts recording
    const plain = !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey;
    if (e.code === "Tab" && !e.ctrlKey && !e.altKey && !e.metaKey) {
      oncancel(); // focus moves on as usual
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    if (e.isComposing || e.repeat) return;
    if (isModifierCode(e.code)) {
      preview = previewMods(e);
      clearStall();
      stallTimer = setTimeout(() => onstall(), 3000);
      return;
    }
    clearStall();
    if (plain && e.code === "Escape") {
      oncancel();
      return;
    }
    if (plain && (e.code === "Backspace" || e.code === "Delete")) {
      onclear();
      return;
    }
    onrecorded(recordFromEvent(e));
  }

  function onKeyUp(e: KeyboardEvent): void {
    if (!recording) return;
    e.preventDefault();
    if (isModifierCode(e.code)) {
      preview = previewMods(e);
      clearStall();
      if (preview) stallTimer = setTimeout(() => onstall(), 3000);
    }
  }

  /** Focus the keycap (deep links and cancelling put focus back here). */
  export function focus(): void {
    cap?.focus();
  }
</script>

<button
  bind:this={cap}
  type="button"
  class="keycap"
  class:notset={!value && !recording}
  class:rec={recording}
  aria-label={aria}
  aria-describedby={describedby}
  {disabled}
  data-focus
  onclick={() => (recording ? null : onstart())}
  onkeydown={onKeyDown}
  onkeyup={onKeyUp}
  onblur={() => recording && oncancel()}
>
  {#if recording}
    <span class="caret" aria-hidden="true"></span><span class="txt">{preview}</span>
  {:else}
    <span class="txt">{shown}</span>
  {/if}
</button>
