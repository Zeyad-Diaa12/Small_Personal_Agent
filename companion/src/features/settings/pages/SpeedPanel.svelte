<script lang="ts">
  // Speed on this computer (ADR-0033): SPA measures each setup it can run (CPU, GPU) with the
  // model in use and keeps the fastest. Measuring only reads; the GPU runtime downloads only
  // from its own button.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  type Result = {
    label: string; device: string; gpu_layers: number; cache_type: string; threads: number | null;
    prompt_tps: number; generate_tps: number; ok: boolean; error: string;
  };
  type Status = { state: string; step?: string; index?: number; total?: number; detail?: string; chosen?: string };
  type Performance = {
    measured: { measured: string; model: string; context: number; chosen: string; results: Result[] } | null;
    stale: boolean; status: Status; can_measure: boolean; gpu_runtime: boolean;
    gpu_runtime_bytes: number; min_generate: number;
  };

  let { store }: { store: SettingsStore } = $props();
  let perf = $state<Performance>();
  let status = $state<Status>({ state: "idle" });
  let error = $state("");
  let fetching = $state<{ done: number; total: number } | null>(null);

  const measuring = $derived(status.state === "measuring");
  const results = $derived(perf?.measured?.results ?? []);
  const fastest = $derived(Math.max(1, ...results.filter((r) => r.ok).map((r) => r.generate_tps)));
  const chosen = $derived(results.find((r) => r.label === perf?.measured?.chosen));
  const slow = $derived(chosen && perf && chosen.generate_tps < perf.min_generate);
  const mb = (bytes: number) => `${Math.round(bytes / 1_000_000)} MB`;
  const rate = (n: number) => (n >= 100 ? Math.round(n).toString() : n.toFixed(1));

  async function refresh() {
    try {
      perf = await core.request<Performance>("model.performance");
      status = perf.status;
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function measure() {
    error = "";
    try {
      const r = await core.request("model.measure");
      if (!r.started) error = "A measurement is already running.";
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function getRuntime() {
    error = "";
    try {
      const r = await core.request("model.fetch_gpu_runtime");
      if (r.started) fetching = { done: 0, total: perf?.gpu_runtime_bytes ?? 1 };
      else error = "Another download is in progress. Try again when it has finished.";
    } catch (e) {
      error = (e as Error).message;
    }
  }

  $effect(() => {
    if (core.connected) void refresh();
  });

  onMount(() => core.onEvent((m, p: any) => {
    if (m === "model.measure_changed") {
      status = p as Status;
      if (p.state !== "measuring") {
        void refresh();
        void store.loadHardware();
      }
    } else if (m === "runtime.download") {
      if (p.state === "downloading") fetching = { done: p.done, total: p.total };
      else {
        fetching = null;
        if (p.state === "failed") error = p.error;
        void refresh();
        void store.loadHardware();
      }
    }
  }));
</script>

<section class="panel speed" aria-labelledby="speed-title">
  <div class="panel-top">
    <h2 id="speed-title"><Icon name="bolt" size={14} /> Speed on this computer</h2>
    {#if !measuring}
      <button class="ghost" onclick={measure} disabled={!perf?.can_measure || !core.connected || store.dirty || Boolean(fetching)}>
        <Icon name="refresh" size={12} /> {results.length ? "Measure again" : "Measure speed"}
      </button>
    {/if}
  </div>

  {#if measuring}
    <div class="run" role="status">
      <div class="run-head">
        <b>{status.total ? `Measuring ${status.step}` : status.step ?? "Measuring"}</b>
        {#if status.total}<span>{(status.index ?? 0) + 1} of {status.total}</span>{/if}
      </div>
      <progress aria-label="Speed test in progress"></progress>
      <small>The model pauses while SPA reads a short text and writes a reply with each setup. About a minute in all.</small>
      <button class="ghost" onclick={() => core.request("model.measure_cancel")}>Skip</button>
    </div>
  {:else if results.length}
    <ul class="results">
      {#each results as r (r.label)}
        <li class:chosen={r.label === perf?.measured?.chosen} class:failed={!r.ok}>
          <span class="who">
            <b>{r.label}{#if r.label === perf?.measured?.chosen}<span class="tag">In use</span>{/if}</b>
            <small>{r.ok
              ? `${r.gpu_layers ? `${r.gpu_layers} layers on the GPU` : `${r.threads ?? "auto"} CPU threads`} · reads ${rate(r.prompt_tps)} tokens/s`
              : `Did not work: ${r.error || "no reply"}`}</small>
          </span>
          {#if r.ok}
            <span class="meter" title="Writing speed">
              <i style:width="{Math.max(4, (100 * r.generate_tps) / fastest)}%"></i>
              <small>{rate(r.generate_tps)} tokens/s</small>
            </span>
          {/if}
        </li>
      {/each}
    </ul>
    <p class="note">Measured {perf?.measured?.measured} with {perf?.measured?.model} at {(perf?.measured?.context ?? 0) / 1024}k context. Writing speed decides; reading speed breaks a close tie.</p>
    {#if perf?.stale}<p class="note attn">This computer, the model or its context changed since then. Measure again to pick the fastest setup.</p>{/if}
    {#if slow}<p class="note attn">Even the fastest setup writes under {perf?.min_generate} tokens a second. The Light profile will feel quicker.</p>{/if}
  {:else}
    <p class="note">SPA can run the model on the CPU and on the GPU, measure each, and use the fastest. It takes about a minute, and nothing leaves this computer.</p>
  {/if}

  {#if status.state === "error"}<p class="note err" role="alert">{status.detail}</p>{/if}
  {#if status.state === "skipped"}<p class="note">Skipped. SPA uses the setup sized from the model file.</p>{/if}
  {#if error}<p class="note err" role="alert">{error}</p>{/if}
  {#if perf && !perf.can_measure}<p class="note">Set up a model on this computer to measure it.</p>{/if}

  {#if perf && !perf.gpu_runtime && !measuring}
    <div class="runtime">
      <span><b>GPU runtime not installed.</b> llama.cpp's Vulkan build runs the model on NVIDIA, AMD and Intel graphics.</span>
      {#if fetching}
        <progress aria-label="GPU runtime download" max={fetching.total} value={fetching.done}></progress>
      {:else}
        <button class="ghost" onclick={getRuntime} disabled={!core.connected}>Download · {mb(perf.gpu_runtime_bytes)} from GitHub</button>
      {/if}
    </div>
  {/if}
</section>

<style>
  .speed .panel-top button { display: inline-flex; align-items: center; gap: 6px; }
  .run { display: grid; justify-items: start; gap: 8px; margin-top: 10px; padding: 12px 14px; background: var(--navy); color: var(--cream); }
  .run-head { display: flex; justify-content: space-between; gap: 10px; width: 100%; font-variant-numeric: tabular-nums; }
  .run-head span { color: var(--gold-soft); font-weight: 650; }
  .run progress { width: 100%; height: 12px; accent-color: var(--gold); }
  .run small { color: #e6dbbf; line-height: 1.45; }
  .run button.ghost { color: var(--cream); border-color: #a79b82; }
  .run button.ghost:hover:not(:disabled) { color: var(--navy); }
  .results { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 6px; }
  .results li { display: grid; grid-template-columns: minmax(0, 1fr) minmax(150px, 38%); align-items: center; gap: 6px 14px; padding: 9px 12px; background: var(--paper); border: 2px solid var(--cream); }
  .results li.chosen { border-color: var(--navy); background: var(--gold-soft); box-shadow: 3px 3px 0 var(--navy); }
  .results li.failed { grid-template-columns: minmax(0, 1fr); }
  .who { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .who b { font-size: 13.5px; color: var(--navy); display: flex; align-items: center; gap: 6px; overflow-wrap: anywhere; }
  .who small { color: var(--muted); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
  .failed .who small { color: var(--dest); }
  .tag { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 1px 5px; background: var(--navy); color: var(--cream); }
  .meter { position: relative; height: 20px; background: #fff; border: 2px solid var(--navy); }
  .meter i { display: block; height: 100%; background: var(--gold); }
  .meter small { position: absolute; inset: 0; display: grid; place-items: center; font-size: 11px; font-weight: 700; color: var(--navy); font-variant-numeric: tabular-nums; }
  .note.attn { color: #6e4a00; font-weight: 600; }
  .note.err { color: var(--dest); }
  .runtime { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 14px; margin-top: 10px; padding: 10px 12px; border: 2px dashed var(--line); font-size: 12.5px; line-height: 1.45; }
  .runtime progress { width: 160px; height: 12px; accent-color: var(--navy); }
  @container page (max-width: 600px) {
    .results li, .runtime { grid-template-columns: minmax(0, 1fr); }
  }
</style>
