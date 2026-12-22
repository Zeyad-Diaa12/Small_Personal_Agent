<script lang="ts">
  // The audit log, newest first, with retention and clear controls (ADR-0073).
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import {
    LOG_DAY_OPTIONS,
    answerSummary,
    argSummaryRows,
    entryTone,
    errorSummary,
    formatSent,
    hasLogDays,
    resultSummary,
  } from "../activityFormat";
  import { when } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const coreState = $derived(store.coreState);
  const s = $derived(store.s);
  const showLogDays = $derived(hasLogDays(s));

  let audit = $state<any[]>([]);
  let filter = $state("");
  let confirmClear = $state(false);
  let cancelBtn = $state<HTMLButtonElement>();
  let clearing = $state(false);
  let error = $state("");
  let status = $state("");

  async function loadAudit(): Promise<void> {
    if (!core.connected) return;
    const r = await core.request("audit.tail", { n: 300 });
    audit = Array.isArray(r?.entries) ? [...r.entries].reverse() : [];
  }

  $effect(() => {
    if (core.connected) {
      void loadAudit().catch((e) => (error = String((e as Error).message ?? e)));
    }
  });

  async function setLogDays(days: number): Promise<void> {
    if (!showLogDays || s.log_days === days || store.saving) return;
    error = "";
    await store.patch({ log_days: days }, "Activity retention saved");
  }

  async function clearActivity(): Promise<void> {
    if (clearing || !core.connected) return;
    clearing = true;
    error = "";
    status = "";
    try {
      await core.request("audit.clear");
      confirmClear = false;
      await loadAudit();
      status = "Activity log cleared.";
      store.flash("Activity log cleared");
    } catch (e) {
      confirmClear = false;
      error = String((e as Error).message ?? e);
    } finally {
      clearing = false;
    }
  }

  function onConfirmKey(e: KeyboardEvent): void {
    if (e.key === "Escape") {
      confirmClear = false;
    }
  }

  $effect(() => {
    if (confirmClear) cancelBtn?.focus();
  });

  const shownAudit = $derived.by(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return audit;
    return audit.filter((e) => {
      const sent = formatSent(e.sent) ?? "";
      return `${JSON.stringify(e)} ${sent}`.toLowerCase().includes(q);
    });
  });
</script>

<section class="panel" aria-label="Activity log settings">
  {#if showLogDays}
    <div class="field">
      <div class="lbl">
        <b id="keep-activity-label">Keep activity for</b>
        <small>Older entries are removed automatically.</small>
      </div>
      <div class="seg small" role="radiogroup" aria-labelledby="keep-activity-label">
        {#each LOG_DAY_OPTIONS as opt (opt.value)}
          <button
            type="button"
            role="radio"
            aria-checked={s.log_days === opt.value}
            class:on={s.log_days === opt.value}
            disabled={store.saving || !core.connected}
            onclick={() => setLogDays(opt.value)}
          >
            {opt.label}
          </button>
        {/each}
      </div>
    </div>
  {/if}
  <div class="field">
    <div class="lbl">
      <b>Clear activity</b>
      <small>Text from files, pages, commands and connected services is not kept.</small>
    </div>
    {#if confirmClear}
      <div class="confirm" role="group" aria-label="Confirm clearing activity log">
        <button
          bind:this={cancelBtn}
          type="button"
          class="ghost"
          disabled={clearing}
          onkeydown={onConfirmKey}
          onclick={() => (confirmClear = false)}
        >Cancel</button>
        <button
          type="button"
          class="danger"
          disabled={clearing}
          onkeydown={onConfirmKey}
          onclick={clearActivity}
        >
          {clearing ? "Clearing…" : "Clear"}
        </button>
      </div>
    {:else}
      <button
        type="button"
        class="ghost"
        disabled={clearing || !core.connected}
        onclick={() => {
          error = "";
          status = "";
          confirmClear = true;
        }}
      >
        <Icon name="trash" size={12} /> Clear activity
      </button>
    {/if}
  </div>
  {#if confirmClear}
    <p class="note warn" role="note">This deletes every entry in the activity log for good.</p>
  {/if}
  {#if status}
    <p class="note ok" role="status">{status}</p>
  {/if}
  {#if error}
    <p class="note err" role="alert">{error}</p>
  {/if}
</section>

<div class="filter">
  <input bind:value={filter} placeholder="Filter, e.g. delete_file or approval" aria-label="Filter the log" />
  <small>{shownAudit.length} {shownAudit.length === 1 ? "entry" : "entries"}{#if coreState?.data_dir} · {coreState.data_dir}\audit.jsonl{/if}</small>
</div>

<section class="panel flush">
  <ol class="audit" aria-label="Activity entries">
    {#each shownAudit as e}
      {@const res = resultSummary(e)}
      {@const err = errorSummary(e)}
      {@const sentText = formatSent(e.sent)}
      {@const args = argSummaryRows(e.arguments)}
      <li>
        <span class="time">{when(e.time)}</span>
        <span class="kind {entryTone(e)}">{String(e.kind ?? "").replaceAll("_", " ")}</span>
        <div class="what">
          <div class="head-line">
            {#if e.tool}<b>{e.tool}</b>{/if}{#if e.decision} · {e.decision}{/if}{#if e.answer && e.kind !== "task_completed"} · {e.answer}{/if}
            {#if sentText}<span class="sent-badge">{sentText}</span>{/if}
          </div>
          {#if e.text}<div>{e.text}</div>{/if}
          {#if e.kind === "task_completed" && e.answer}<div class="answer">{answerSummary(e.answer)}</div>{/if}
          {#if e.reason}<div class="muted">{e.reason}</div>{/if}
          {#if args.length}
            <div class="args mono">
              {#each args as row}<span class="arg-item" title={row.title}>{row.key}: {row.value}</span>{/each}
            </div>
          {/if}
          {#if err}
            <div class="err-line">
              {#if err.category}<span class="err-cat">{err.category}</span>{/if}
              {#if err.text}<span class="muted">{err.text}</span>{/if}
            </div>
          {/if}
          {#if res}
            <div class="mono">
              {#if res.text}
                {res.text}
              {:else}
                {res.size}{#if res.hash} · {res.hash}{/if}
              {/if}
            </div>
          {/if}
        </div>
      </li>
    {:else}
      <li class="empty">Nothing logged yet.</li>
    {/each}
  </ol>
</section>

<style>
  .confirm { display: flex; gap: 6px; flex-wrap: wrap; }
  .note.warn { color: var(--dest-ink); }
  .note.ok { color: var(--ok-ink); }
  .note.err { color: var(--dest); }
  .filter { display: flex; align-items: center; flex-wrap: wrap; gap: 10px 12px; }
  .filter input { flex: 1; min-width: 220px; max-width: 380px; }
  .filter small { color: var(--muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
  .audit { list-style: none; margin: 0; padding: 0; }
  .audit li { display: grid; grid-template-columns: 150px 136px 1fr; gap: 12px; padding: 10px 18px; border-top: 2px solid var(--cream); font-size: 12.5px; align-items: baseline; transition: background-color 110ms ease-out; }
  .audit li:not(.empty):hover { background: rgba(244, 236, 216, 0.38); }
  .audit li:first-child { border-top: 0; }
  .audit li.empty { display: block; color: var(--muted); padding: 18px; text-align: center; }
  .time { color: var(--muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
  .kind { font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em; color: var(--navy); padding: 1px 6px; background: var(--cream); width: max-content; }
  .kind.bad { color: var(--dest-ink); background: var(--dest-soft); }
  .kind.ask { color: var(--warn-ink); background: var(--warn-soft); }
  .kind.ok { color: var(--ok); background: var(--ok-soft); }
  .head-line { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; }
  .sent-badge {
    display: inline-block; font-size: 10.5px; font-weight: 700; color: var(--warn-ink);
    background: var(--warn-soft); border: 1px solid var(--gold); padding: 0 6px; line-height: 1.5;
  }
  .args { display: flex; flex-wrap: wrap; gap: 2px 12px; margin-top: 2px; }
  .arg-item { max-width: 100%; overflow-wrap: anywhere; }
  .err-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; margin-top: 2px; }
  .err-cat {
    font-size: 10.5px; font-weight: 700; color: var(--dest-ink);
    background: var(--dest-soft); border: 1px solid var(--dest); padding: 0 5px; line-height: 1.45;
  }
  .answer { color: var(--ink); white-space: pre-line; }
  .what { min-width: 0; overflow-wrap: anywhere; line-height: 1.45; }

  @container page (max-width: 560px) {
    .audit li { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 10px; }
    .audit li .time { grid-column: 1; }
    .audit li .kind { grid-column: 2; justify-self: end; }
    .audit li .what { grid-column: 1 / -1; }
  }
</style>
