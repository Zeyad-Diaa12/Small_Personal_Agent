<script lang="ts">
  // The audit log, newest first, with a filter.
  import { core } from "../../../core/client.svelte";
  import { when } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const coreState = $derived(store.coreState);

  let audit = $state<any[]>([]);
  let filter = $state("");
  $effect(() => {
    if (core.connected) core.request("audit.tail", { n: 300 }).then((r) => (audit = r.entries.reverse()));
  });
  const shownAudit = $derived(
    filter.trim()
      ? audit.filter((e) => JSON.stringify(e).toLowerCase().includes(filter.trim().toLowerCase()))
      : audit,
  );
  const kindTone = (k: string) =>
    /fail|blocked|kill|invalid/.test(k) ? "bad" : /approval|check/.test(k) ? "ask" : /completed|result/.test(k) ? "ok" : "";
</script>

<div class="filter"><input bind:value={filter} placeholder="Filter, e.g. delete_file or approval" aria-label="Filter the log" /><small>{shownAudit.length} entries · {coreState?.data_dir}\audit.jsonl</small></div>
<section class="panel flush">
  <ol class="audit">
    {#each shownAudit as e}
      <li>
        <span class="time">{when(e.time)}</span>
        <span class="kind {kindTone(e.kind)}">{e.kind.replaceAll("_", " ")}</span>
        <div class="what">
          {#if e.tool}<b>{e.tool}</b>{/if}{#if e.decision} · {e.decision}{/if}{#if e.answer && e.kind !== "task_completed"} · {e.answer}{/if}
          {#if e.text}<div>{e.text}</div>{/if}
          {#if e.kind === "task_completed" && e.answer}<div class="answer">{String(e.answer).slice(0, 300)}</div>{/if}
          {#if e.reason}<div class="muted">{e.reason}</div>{/if}
          {#if e.error}<div class="muted">{String(e.error).slice(0, 240)}</div>{/if}
          {#if e.result}<div class="mono">{String(e.result).slice(0, 200)}</div>{/if}
        </div>
      </li>
    {:else}
      <li class="empty">Nothing logged yet.</li>
    {/each}
  </ol>
</section>

<style>
  .filter { display: flex; align-items: center; gap: 12px; }
  .filter input { flex: 1; max-width: 360px; }
  .filter small { color: var(--muted); font-size: 11.5px; }
  .audit { list-style: none; margin: 0; padding: 0; }
  .audit li { display: grid; grid-template-columns: 150px 130px 1fr; gap: 12px; padding: 9px 18px; border-top: 2px solid var(--cream); font-size: 12.5px; align-items: baseline; }
  .audit li:first-child { border-top: 0; }
  .audit li.empty { display: block; color: var(--muted); }
  .time { color: var(--muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
  .kind { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--navy); }
  .kind.bad { color: var(--dest); } .kind.ask { color: var(--sens); } .kind.ok { color: var(--ok); }
  .answer { color: var(--ink); white-space: pre-line; }
  .what { min-width: 0; overflow-wrap: anywhere; line-height: 1.45; }
</style>
