<script lang="ts">
  // One-permission-per-line editor with clickable server-offered scope chips (ADR-0078).
  import {
    addScopeToText,
    filterOfferedScopes,
    MAX_OFFERED_BEFORE_FILTER,
    parseScopes,
  } from "./ownApp";

  let {
    id,
    value,
    offered = [],
    label = "Permissions",
    hint = "One per line. Leave empty if the service sets them in its app page.",
    onChange,
  }: {
    id: string;
    value: string;
    offered?: readonly string[];
    label?: string;
    hint?: string;
    onChange: (next: string) => void;
  } = $props();

  let offeredFilter = $state("");

  const parsed = $derived(parseScopes(value));
  const selectedSet = $derived(new Set(parsed.scopes));
  const filteredOffered = $derived(filterOfferedScopes(offered, offeredFilter));
  const showFilter = $derived(offered.length > MAX_OFFERED_BEFORE_FILTER);
</script>

<div class="scopes">
  <label for={id}>{label} <small>{hint}</small></label>
  <textarea
    {id}
    rows={Math.min(6, Math.max(2, value.split(/\r?\n/).filter(Boolean).length))}
    {value}
    autocomplete="off"
    spellcheck="false"
    placeholder="One permission name per line"
    aria-invalid={parsed.invalid.length > 0}
    oninput={(e) => onChange(e.currentTarget.value)}
  ></textarea>
  {#if parsed.invalid.length > 0}
    <p class="scope-err" role="alert">
      Each permission is one word without spaces or quotes: {parsed.invalid.join(", ")}
    </p>
  {/if}

  {#if offered.length > 0}
    <div class="offered">
      <div class="offered-head">
        <span class="offered-lbl">Offered by this server ({offered.length})</span>
        {#if showFilter}
          <input
            type="search"
            class="offered-filter"
            placeholder="Filter permissions…"
            aria-label="Filter offered permissions"
            value={offeredFilter}
            oninput={(e) => (offeredFilter = e.currentTarget.value)}
          />
        {/if}
      </div>
      {#if filteredOffered.length === 0}
        <small class="muted">No offered permission matches “{offeredFilter.trim()}”.</small>
      {:else}
        <div class="offered-list" role="group" aria-label="Permissions offered by this server">
          {#each filteredOffered as scope (scope)}
            {@const added = selectedSet.has(scope)}
            <button
              type="button"
              class="scope-chip"
              class:added
              disabled={added}
              title={added ? "Already added" : `Add ${scope}`}
              onclick={() => onChange(addScopeToText(value, scope))}
            >
              <span>{added ? "✓ " : "+ "}{scope}</span>
            </button>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .scopes { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .scopes label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; font-weight: 700; color: var(--ink); }
  .scopes label small { font-weight: 400; color: var(--muted); font-size: 12px; line-height: 1.45; }
  small.muted { font-size: 12px; line-height: 1.45; }
  .scopes textarea {
    width: 100%; font-family: "Cascadia Mono", Consolas, monospace; font-size: 11.5px;
    line-height: 1.45; resize: vertical; overflow-wrap: anywhere;
  }
  .scope-err { margin: 0; font-size: 12px; color: var(--dest); line-height: 1.4; }
  .offered {
    display: flex; flex-direction: column; gap: 6px;
    padding: 8px 10px; border: 2px solid var(--cream); background: var(--paper);
    min-width: 0;
  }
  .offered-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
  .offered-lbl { font-size: 11.5px; font-weight: 700; color: var(--muted); }
  .offered-filter { flex: 0 1 200px; min-height: 28px !important; font-size: 12px; padding: 3px 8px; }
  .offered-list {
    display: flex; flex-wrap: wrap; gap: 6px;
    max-height: 180px; overflow-y: auto; padding-right: 2px; min-width: 0;
  }
  .scope-chip {
    min-height: 24px !important; max-width: 100%; padding: 3px 8px;
    border: 1px solid var(--line-strong); background: var(--surface-raised); color: var(--navy);
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; line-height: 1.35;
    text-align: left; white-space: normal; overflow-wrap: anywhere; box-shadow: none;
  }
  .scope-chip:hover:not(:disabled) { border-color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .scope-chip.added {
    background: var(--ok-soft); border-color: var(--ok); color: var(--ok-ink);
    cursor: default;
  }
</style>
