<script lang="ts">
  // Client secret input kept strictly local to the open form (ADR-0078).
  // Shows "Saved" with Replace and Remove when stored in Windows encryption.
  let {
    id,
    label = "Client secret",
    required = false,
    hasSaved = false,
    canSaveDirectly = false,
    value = $bindable(""),
    onSaveDirect,
    onDeleteDirect,
  }: {
    id: string;
    label?: string;
    required?: boolean;
    hasSaved?: boolean;
    canSaveDirectly?: boolean;
    value?: string;
    onSaveDirect?: (secret: string) => Promise<boolean>;
    onDeleteDirect?: () => Promise<void>;
  } = $props();

  let replacing = $state(false);
  let confirmingRemove = $state(false);
  let busy = $state(false);
  let error = $state("");

  async function saveDirect(): Promise<void> {
    if (!onSaveDirect || !value.trim()) return;
    const typed = value;
    value = ""; // cleared as soon as it is sent
    busy = true;
    error = "";
    try {
      const ok = await onSaveDirect(typed);
      if (ok) {
        replacing = false;
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function confirmDelete(): Promise<void> {
    if (!onDeleteDirect) return;
    busy = true;
    error = "";
    try {
      await onDeleteDirect();
      confirmingRemove = false;
      replacing = false;
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }
</script>

<div class="secret-field">
  <div class="secret-head">
    {#if hasSaved && !replacing}
      <span class="secret-title">
        {label}
        <small>{required ? "required" : "optional"}</small>
      </span>
      <span class="chip ok">Saved</span>
    {:else}
      <label for={id}>
        {label}
        <small>{required ? "required" : "optional"}</small>
      </label>
    {/if}
  </div>

  {#if hasSaved && !replacing}
    {#if confirmingRemove}
      <div class="confirm-rm" role="alert">
        <span>Remove the saved {label.toLowerCase()}?</span>
        <div class="rm-actions">
          <button type="button" class="ghost" disabled={busy} onclick={() => (confirmingRemove = false)}>Cancel</button>
          <button type="button" class="danger" aria-label={`Confirm remove ${label.toLowerCase()}`} disabled={busy} onclick={confirmDelete}>{busy ? "Removing…" : "Remove"}</button>
        </div>
      </div>
    {:else}
      <div class="saved-actions">
        <button type="button" class="ghost" aria-label={`Replace ${label.toLowerCase()}`} disabled={busy} onclick={() => { value = ""; replacing = true; }}>Replace</button>
        {#if onDeleteDirect}
          <button type="button" class="ghost" aria-label={`Remove ${label.toLowerCase()}`} disabled={busy} onclick={() => (confirmingRemove = true)}>Remove</button>
        {/if}
      </div>
    {/if}
  {:else}
    <div class="input-row">
      <input
        {id}
        type="password"
        autocomplete="off"
        placeholder={hasSaved ? "Paste new client secret" : `Paste ${label.toLowerCase()}`}
        bind:value
      />
      {#if canSaveDirectly && onSaveDirect}
        <button type="button" class="ghost" disabled={busy || !value.trim()} onclick={saveDirect}>
          {busy ? "Saving…" : "Save"}
        </button>
      {/if}
      {#if hasSaved && replacing}
        <button type="button" class="ghost" disabled={busy} onclick={() => { value = ""; replacing = false; error = ""; }}>Cancel</button>
      {/if}
    </div>
    <small class="muted">Stored encrypted for your Windows account and never shown again.</small>
  {/if}
  {#if error}<small class="err" role="alert">{error}</small>{/if}
</div>

<style>
  .secret-field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .secret-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .secret-head label, .secret-title { display: flex; flex-direction: row; align-items: baseline; gap: 6px; font-size: 12px; font-weight: 700; color: var(--ink); }
  .secret-head label small, .secret-title small { font-weight: 400; color: var(--muted); font-size: 12px; }
  .input-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .input-row input { flex: 1 1 200px; min-width: 0; }
  .saved-actions { display: flex; flex-wrap: wrap; gap: 8px; }
  .confirm-rm {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 10px; border: 2px solid var(--dest); background: var(--dest-soft);
    font-size: 12px; color: var(--dest-ink);
  }
  .rm-actions { display: flex; gap: 8px; }
  small { font-size: 12px; line-height: 1.45; }
  .err { color: var(--dest); }
</style>
