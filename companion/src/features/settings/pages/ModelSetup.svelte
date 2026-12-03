<script lang="ts">
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  type Family = "qwen" | "gemma";
  type Choice = { family: Family; bytes: number; cached: boolean; partial: number };
  type SetupStatus = { state: string; family?: Family; detail?: string; file?: string; done?: number; total?: number };
  type SetupPlan = {
    supported: boolean; runtime_bytes: number; runtime_partial: number; free_bytes: number;
    choices: Choice[]; status: SetupStatus;
  };

  let { store, guided, onexisting }: { store: SettingsStore; guided: boolean; onexisting: () => void } = $props();
  const labels = { qwen: "Qwen 3.5 · 2B", gemma: "Gemma 4 · E2B" };
  const summaries = { qwen: "Smaller download for everyday chat and writing.", gemma: "An alternative for local chat and drafting." };
  const formatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
  const size = (bytes: number) => bytes < 100_000_000
    ? `${formatter.format(bytes / 1_000_000)} MB`
    : `${formatter.format(bytes / 1_000_000_000)} GB`;
  const megabytes = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
  const transferred = (bytes: number) => megabytes.format(bytes / 1_000_000);
  let plan = $state<SetupPlan>();
  let status = $state<SetupStatus>();
  let error = $state("");
  let requesting = $state(false);
  let pausing = $state(false);
  let expanded = $state(false);
  let updates = 0;
  const choice = $derived(plan?.choices.find((item) => item.family === store.family));
  // The confirmed setup ends with the speed test (ADR-0033), shown here until it finishes.
  let measure = $state<{ state: string; step?: string; index?: number; total?: number }>({ state: "idle" });
  // Outside the guided first run, the Speed card on the same page shows it instead.
  const measuring = $derived(guided && measure.state === "measuring");
  const active = $derived(status?.state === "downloading" || status?.state === "verifying" || status?.state === "configuring" || measuring);
  // A model paused for the speed test is set up; the Speed card shows the measuring.
  const needsSetup = $derived(guided || !["ready", "measuring"].includes(core.model.state) || active || expanded);
  const remaining = $derived(plan && choice
    ? (choice.cached ? 0 : choice.bytes - choice.partial) + plan.runtime_bytes - plan.runtime_partial
    : 0);
  const noSpace = $derived(plan && remaining > plan.free_bytes);
  const percent = $derived(status?.total ? Math.floor(100 * (status.done ?? 0) / status.total) : 0);
  const startingModel = $derived(core.connected && core.model.state === "starting" && Boolean(store.s.model.gguf_path));
  const action = $derived(choice?.cached && !plan?.runtime_bytes ? "Use saved model"
    : (choice?.partial || plan?.runtime_partial) ? "Resume setup"
    : status?.state === "error" && status.family === store.family ? "Retry setup" : "Download and set up");

  async function refresh() {
    const version = updates;
    try {
      const next = await core.request<SetupPlan>("model.setup", { family: store.family });
      plan = next;
      if (updates === version) status = next.status;
    } catch (e) {
      error = (e as Error).message;
    }
  }

  $effect(() => {
    if (core.connected) void refresh();
  });

  $effect(() => {
    if (core.connected) core.request("model.performance").then((p) => (measure = p.status)).catch(() => {});
  });

  onMount(() => core.onEvent((method, params) => {
    if (method === "model.measure_changed") measure = params as typeof measure;
    if (method !== "model.setup_changed") return;
    updates += 1;
    status = params as SetupStatus;
    if (["paused", "error", "configured"].includes(params.state)) {
      pausing = false;
      void refresh();
    }
  }));

  async function begin() {
    requesting = true;
    error = "";
    try {
      const result = await core.request("model.setup_start", { family: store.family });
      if (!result.started) error = "Another setup is in progress. Wait for it to finish.";
      await refresh();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      requesting = false;
    }
  }

  async function pause() {
    pausing = true;
    try {
      await core.request("model.download_cancel");
    } catch (e) {
      pausing = false;
      error = (e as Error).message;
    }
  }
</script>

{#if !needsSetup}
  <section class="panel ready-row" aria-labelledby="installed-model">
    <div>
      <h2 id="installed-model"><Icon name="cpu" size={15} /> {core.model.alias || "Local model"}</h2>
      <p>{core.model.state === "measuring" ? "Paused while SPA measures its speed." : "Ready to use on this computer."}</p>
    </div>
    <button class="ghost" onclick={() => (expanded = true)}>Install or switch model</button>
  </section>
{:else}
  <section class="setup" aria-labelledby="setup-title">
    <header>
      <span class="symbol"><Icon name="cpu" size={19} /></span>
      <div>
        <h2 id="setup-title">Set up your local model</h2>
        <p>Choose a model. SPA handles the files and starts it on this computer.</p>
      </div>
      {#if !guided && core.model.state === "ready" && !active}
        <button class="ghost toggle" onclick={() => (expanded = false)}>Hide</button>
      {/if}
    </header>

    {#if measuring}
      <div class="transfer">
        <div class="transfer-head" role="status">
          <b>Finding the fastest setup{measure.total ? ` · ${measure.step}` : ""}</b>
          {#if measure.total}<b>{(measure.index ?? 0) + 1} of {measure.total}</b>{/if}
        </div>
        <progress aria-label="Speed test in progress"></progress>
        <small>SPA runs the model on the CPU and on the GPU and keeps the fastest. About a minute; nothing leaves this computer.</small>
        <button class="ghost" onclick={() => core.request("model.measure_cancel")}>Skip</button>
      </div>
    {:else if active || startingModel}
      <div class="transfer">
        <div class="transfer-head" role="status">
          <b>{status?.state === "verifying" ? "Verifying files" : status?.state === "configuring" || startingModel
            ? "Starting the model" : "Downloading " + (status?.file?.startsWith("llama-") ? "llama.cpp" : status?.family ? labels[status.family] : "model files")}</b>
          {#if status?.state === "downloading" && status.total}<b>{percent}%</b>{/if}
        </div>
        {#if status?.state === "downloading" && status.total}
          <progress aria-label="Model download" max={status.total} value={status.done ?? 0}></progress>
          <small>{transferred(status.done ?? 0)} of {transferred(status.total)} MB</small>
        {:else}
          <progress aria-label="Setup in progress"></progress>
          <small>{status?.state === "verifying" ? "Checking the file against the expected checksum." : "This may take a moment."}</small>
        {/if}
        {#if status?.state === "downloading" || status?.state === "verifying"}
          <button class="ghost" onclick={pause} disabled={pausing}>{pausing ? "Pausing…" : "Pause download"}</button>
          <small>Progress is saved. You can resume after closing SPA.</small>
        {/if}
      </div>
    {:else if plan?.supported}
      <fieldset>
        <legend>Choose a starter model</legend>
        {#each plan.choices as model (model.family)}
          <label class="model-choice" class:chosen={store.family === model.family}>
            <input type="radio" name="starter" value={model.family} checked={store.family === model.family}
              onchange={() => store.setFamily(model.family)} />
            <span class="model-copy"><b>{labels[model.family]}</b><small>{summaries[model.family]}</small></span>
            <span class="model-size">{model.cached ? "Saved on this PC" : model.partial ? size(model.bytes - model.partial) + " left" : size(model.bytes)}</span>
          </label>
        {/each}
      </fieldset>
      {#if status?.state === "paused"}<p class="note" role="status">Download paused. Your progress is saved.</p>{/if}
      {#if error || status?.state === "error"}<p class="failure" role="alert">{error || status?.detail}</p>{/if}
      {#if noSpace}<p class="failure" role="alert">Free more disk space to continue. Setup needs {size(remaining)} and this drive has {size(plan.free_bytes)} free.</p>{/if}
      <div class="actions">
        <button class="download-button" disabled={store.dirty || requesting || !core.connected || noSpace || !choice} onclick={begin}>
          {requesting ? "Starting…" : action}
        </button>
        <button class="ghost" onclick={onexisting}>Use existing files</button>
      </div>
      <p class="note">{remaining ? `${size(remaining)} ${action === "Resume setup" ? "remaining" : "to download"}` : "Files saved on this PC"} · Hugging Face model · Apache-2.0{plan.runtime_bytes ? " · llama.cpp from GitHub" : ""}</p>
      {#if store.dirty}<p class="note">Save or discard your Settings changes before starting setup.</p>{/if}
    {:else}
      {#if error}
        <p class="failure" role="alert">{error}</p>
      {:else}
        <p class="note" role="status">{plan ? "Use a compatible local model and llama.cpp runtime on this platform." : "Checking available models…"}</p>
      {/if}
      <div class="actions">
        {#if error}<button class="ghost" onclick={() => { error = ""; void refresh(); }}>Retry</button>{/if}
        <button class="ghost" onclick={onexisting}>Use existing files</button>
      </div>
    {/if}
  </section>
{/if}

<style>
  .setup { padding: clamp(14px, 3cqi, 22px); background: var(--navy); color: var(--cream); }
  header { display: flex; gap: 11px; align-items: center; }
  header h2 { margin: 0; font-size: 19px; letter-spacing: -.02em; }
  header p, .ready-row p { margin: 4px 0 0; font-size: 13px; line-height: 1.45; }
  header p, small, .note { color: #e6dbbf; }
  .symbol { display: grid; place-items: center; background: #394762; color: var(--gold-soft); inline-size: 33px; block-size: 33px; flex: none; }
  fieldset { margin: 16px 0 12px; padding: 0; border: 0; min-width: 0; }
  legend { font-weight: 650; margin-bottom: 6px; }
  .model-choice { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 6px 10px; background: #2a3752; border: 1px solid #63718b; color: var(--cream); padding: 8px 10px; cursor: pointer; }
  .model-choice + .model-choice { margin-top: 5px; }
  .model-choice input { accent-color: var(--gold-soft); inline-size: 15px; block-size: 15px; margin: 0; }
  .model-choice.chosen { border-color: var(--gold-soft); background: #37415a; }
  .model-copy { display: grid; gap: 2px; }
  .model-copy small { color: #e6dbbf; line-height: 1.35; }
  .model-size { font-size: 12px; font-weight: 650; color: var(--gold-soft); font-variant-numeric: tabular-nums; }
  .note { margin: 8px 0 0; font-size: 12px; line-height: 1.45; }
  .failure { background: #613c3b; padding: 8px 10px; color: #fff0d7; font-size: 13px; overflow-wrap: anywhere; }
  .actions { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }
  .setup button.ghost { color: var(--cream); border-color: #a79b82; }
  .setup button.ghost:hover:not(:disabled) { color: var(--navy); }
  .toggle { margin-left: auto; }
  .download-button { color: var(--night); border-color: var(--gold-soft); background: var(--gold-soft); }
  .download-button:hover:not(:disabled) { background: var(--gold); }
  .transfer { margin-top: 15px; display: grid; justify-items: start; gap: 8px; }
  .transfer-head { display: flex; justify-content: space-between; width: 100%; gap: 10px; font-variant-numeric: tabular-nums; }
  .transfer progress { width: 100%; height: 12px; accent-color: var(--gold); }
  .ready-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; }
  .ready-row p { color: var(--muted); }
  @container page (max-width: 360px) {
    .model-size { grid-column: 2; }
  }
</style>
