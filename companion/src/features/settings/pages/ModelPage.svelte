<script lang="ts">
  // The Model page: the model in use, every model SPA can run, its speed and its vision.
  // Choosing a model, its chat memory or its vision applies at once: the core sizes the model
  // for this computer, saves the settings and starts it (ADR-0033). Only Long chats and
  // Advanced need Save.
  import { onMount, tick } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import CloudPanel from "./CloudPanel.svelte";
  import SpeedPanel from "./SpeedPanel.svelte";
  import type { SettingsStore } from "../store.svelte";

  type Runs = "gpu" | "partial" | "cpu" | "too_big";
  type Row = {
    alias: string; label: string; blurb: string; family: string; license: string; bytes: number;
    path: string; on_disk: boolean; current: boolean; runs: Runs; gpu_layers: number;
    layers_total: number; context: number; memory_gb: number; vision: boolean; recommended: boolean;
    better: "" | "gpu" | "partial"; // the model in use runs on the CPU, but the GPU could take it
    own_bytes: number; // what SPA downloaded for a model not in use: deleting it frees this
  };
  type Setup = { state: string; alias?: string; file?: string; done?: number; total?: number; detail?: string };
  type Catalog = {
    models: Row[]; contexts: number[]; hardware: any; gpu_runtime: boolean; gpu_runtime_bytes: number;
    extra_bytes: number; runtime_missing: boolean; setup: Setup;
    step_up: string | null; // the model SPA loads when a step is too hard for the one in use
  };
  type VisionRow = {
    alias: string; current: boolean; on: boolean; file: string; size: number; extra_gb: number;
    have: boolean; can_download: boolean; fits: boolean | null;
  };
  type Transfer = { done: number; total: number };

  let { store, guided = false }: { store: SettingsStore; guided?: boolean } = $props();
  const s = $derived(store.s);

  let cat = $state<Catalog>();
  let setupState = $state<Setup>({ state: "idle" });
  let visionRows = $state<VisionRow[]>([]);
  let projector = $state<Transfer | null>(null);
  let gpuFetch = $state<Transfer | null>(null);
  let switching = $state("");
  let error = $state("");
  let asking = $state(""); // the model whose delete question is open
  let deleting = $state(false);
  let deleteError = $state("");
  let advanced = $state<HTMLDetailsElement>();
  let turnOnAfter = false;

  const current = $derived(cat?.models.find((m) => m.current));
  // One "Best fit" badge: for the family in use (Qwen until a model is chosen).
  const bestFit = (m: Row) => m.recommended && !m.current && m.family === (current?.family ?? "qwen");
  const sight = $derived(visionRows.find((r) => r.current));
  const downloading = $derived(["downloading", "verifying", "configuring"].includes(setupState.state));
  const measuring = $derived(core.model.state === "measuring");
  const blocked = $derived(!core.connected || measuring || switching !== "");

  const WHERE: Record<Runs, string> = { gpu: "on the GPU", partial: "partly on the GPU", cpu: "on the CPU", too_big: "on the CPU" };
  const RUNS: Record<Runs, string> = { gpu: "Runs on the GPU", partial: "Partly on the GPU", cpu: "Runs on the CPU", too_big: "Too big for this computer" };
  const runsText = (m: Row) => m.runs === "partial" && m.layers_total
    ? `Partly on the GPU · ${m.gpu_layers} of ${m.layers_total} layers` : RUNS[m.runs];
  const size = (bytes: number) => bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
  const pct = (t: Transfer) => Math.floor((100 * t.done) / Math.max(t.total, 1));

  const stateLine = $derived.by(() => {
    if (!core.connected) return "Waiting for SPA's core to start.";
    const where = current ? ` ${current.runs === "partial" && current.layers_total
      ? `partly on the GPU (${current.gpu_layers} of ${current.layers_total} layers)` : WHERE[current.runs]}` : "";
    switch (core.model.state) {
      // A note from the core wins: the GPU failed and the model runs on the processor.
      case "ready": return core.model.detail ? `Ready. ${core.model.detail}` : where ? `Ready, running${where}.` : "Ready.";
      case "starting": return `Loading${where ? `, to run${where}` : ""}…`;
      case "measuring": return "Paused while SPA measures its speed.";
      case "missing": return s?.model?.gguf_path ? core.model.detail : "Choose a model below to get started.";
      default: return core.model.detail || "The model is not running.";
    }
  });

  // One clear fix when the model cannot start.
  const fix = $derived.by(() => {
    if (core.model.state !== "missing" || !cat) return null;
    if (current && !current.on_disk) return { label: `Download · ${size(current.bytes)}`, run: () => use(current) };
    if (current && cat.runtime_missing) return { label: `Install llama.cpp · ${size(cat.extra_bytes)}`, run: () => use(current) };
    if (s?.model?.gguf_path && !current) return { label: "Check the file path", run: openAdvanced };
    return null;
  });

  async function load(): Promise<void> {
    try {
      cat = await core.request<Catalog>("model.catalog");
      setupState = cat.setup;
    } catch (e) {
      error = (e as Error).message;
    }
    try {
      visionRows = (await core.request("model.vision")).models ?? [];
    } catch {
      visionRows = [];
    }
  }

  async function use(m: Row, context?: number): Promise<void> {
    error = "";
    switching = m.alias;
    try {
      const r = await core.request("model.use", { model: m.alias, ...(context ? { context } : {}) });
      if (r.downloading && !r.started) error = "Another download is in progress. Wait for it to finish.";
    } catch (e) {
      error = (e as Error).message;
    } finally {
      switching = "";
      await load();
    }
  }

  function askDelete(alias: string): void {
    asking = alias;
    deleteError = "";
  }

  async function deleteModel(m: Row): Promise<void> {
    deleting = true;
    deleteError = "";
    try {
      await core.request("model.delete", { model: m.alias });
      asking = "";
    } catch (e) {
      deleteError = (e as Error).message;
    } finally {
      deleting = false;
      await load();
    }
  }

  async function setVision(on: boolean): Promise<void> {
    if (!sight) return;
    error = "";
    try {
      await core.request("model.set_vision", { alias: sight.alias, on });
    } catch (e) {
      error = (e as Error).message;
    }
    await load();
  }

  async function getProjector(): Promise<void> {
    if (!sight) return;
    error = "";
    try {
      const r = await core.request("model.download_projector", { alias: sight.alias });
      if (r?.started) {
        projector = { done: 0, total: sight.size };
        turnOnAfter = true;
      } else error = "Another download is in progress. Wait for it to finish.";
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function getGpuRuntime(): Promise<void> {
    error = "";
    try {
      const r = await core.request("model.fetch_gpu_runtime");
      if (r.started) gpuFetch = { done: 0, total: cat?.gpu_runtime_bytes ?? 1 };
      else error = "Another download is in progress. Wait for it to finish.";
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function openAdvanced(): Promise<void> {
    await tick();
    if (!advanced) return;
    advanced.open = true;
    advanced.scrollIntoView({ block: "start" });
    advanced.querySelector("input")?.focus({ preventScroll: true });
  }

  $effect(() => {
    if (core.connected) void load();
  });

  onMount(() => core.onEvent((m, p: any) => {
    if (m === "model.setup_changed") {
      setupState = p as Setup;
      if (!["downloading", "verifying"].includes(p.state)) void load();
    } else if (m === "settings.changed" || m === "model.measure_changed") {
      if (m === "settings.changed" || p.state !== "measuring") void load();
    } else if (m === "download.progress" && p.alias === sight?.alias) {
      projector = { done: p.done, total: p.total };
    } else if (m === "download.finished") {
      projector = null;
      void load().then(() => { if (turnOnAfter) { turnOnAfter = false; void setVision(true); } });
    } else if (m === "download.failed") {
      projector = null;
      turnOnAfter = false;
      error = p.error;
    } else if (m === "runtime.download") {
      if (p.state === "downloading") gpuFetch = { done: p.done, total: p.total };
      else {
        gpuFetch = null;
        if (p.state === "failed") error = p.error;
        void load();
      }
    }
  }));

  // Long chats (ADR-0028): past this many tokens, older turns are summarized. The core clamps
  // it again, leaving room for the tool definitions too.
  const COMPACT_MIN = 2048;
  const compactTop = $derived(Math.max(COMPACT_MIN, s.model.context - s.model.max_tokens - 384));
  const compactAuto = $derived(Math.round(compactTop * 0.6));
  const compactOn = $derived(s.model.compact_at > 0);
  function setCompact(v: number) {
    s.model.compact_at = Math.max(COMPACT_MIN, Math.min(compactTop, Math.round(v / 256) * 256));
  }

  // While a cloud model is in use (ADR-0043) the local model is stopped, so its settings wait.
  const cloudOn = $derived(!!s.cloud?.provider);
</script>

{#if !guided}<CloudPanel {store} />{/if}

{#if !cloudOn}
<!-- The model in use: its state, one fix when it cannot start, and its settings that apply at once. -->
<section class="panel now" aria-labelledby="now-title">
  <div class="now-head">
    <span class="led" class:ok={core.model.state === "ready"} class:wait={core.model.state === "starting" || measuring}></span>
    <div class="lbl">
      <h2 id="now-title">{current?.label ?? (s.model.gguf_path ? s.model.alias : "No model yet")}</h2>
      <small role="status">{stateLine}</small>
    </div>
    {#if fix}
      <button class="primary" onclick={fix.run} disabled={blocked || downloading}>{fix.label}</button>
    {:else if core.model.state === "error" || (!guided && core.model.state === "ready")}
      <button class="ghost" onclick={() => core.request("model.restart")} disabled={blocked}><Icon name="refresh" size={12} /> Restart</button>
    {/if}
  </div>

  {#if current?.better && core.model.state !== "missing"}
    <div class="tip">
      <span><b>Your GPU can run {current.better === "partial" ? "part of this model" : "this model"}.</b> Switching restarts the model. Use the speed test below to compare performance.</span>
      <button class="primary" onclick={() => current && use(current)} disabled={blocked || downloading}>Use the GPU</button>
    </div>
  {/if}

  {#if current?.on_disk && cat}
    <div class="field">
      <div class="lbl">
        <b>Chat memory</b>
        <small>How much of the conversation the model keeps in mind at once. More remembers longer chats and needs more memory: about {current.memory_gb} GB now.</small>
      </div>
      <div class="seg small" role="radiogroup" aria-label="Chat memory">
        {#each cat.contexts as c (c)}
          <button role="radio" aria-checked={current.context === c} class:on={current.context === c}
            disabled={blocked || downloading} onclick={() => current && current.context !== c && use(current, c)}>{c / 1024}k tokens</button>
        {/each}
      </div>
    </div>
  {/if}

  {#if current?.on_disk && sight?.file}
    <div class="field">
      <div class="lbl">
        <b>See the screen</b>
        <small>{sight.on ? "On." : "Off."} When reading a window as text is not enough, the model can look at a screenshot. You can open what it saw in the step. Screenshots are never saved: they stay in memory until SPA closes. Needs about {sight.extra_gb.toFixed(1)} GB more memory{sight.fits === false ? ", which may not fit this computer" : ""}.</small>
      </div>
      {#if projector}
        <div class="bar" role="progressbar" aria-label="Downloading the vision file" aria-valuemin="0" aria-valuemax="100" aria-valuenow={pct(projector)}>
          <i style:width="{pct(projector)}%"></i><small>{pct(projector)}%</small>
        </div>
      {:else if !sight.have}
        <button onclick={getProjector} disabled={blocked || !sight.can_download}>Download · {size(sight.size)}</button>
      {:else}
        <Switch on={sight.on} set={setVision} label="See the screen" disabled={blocked} />
      {/if}
    </div>
  {/if}

  {#if error}<p class="note err" role="alert">{error}</p>{/if}
</section>

{#if cat?.models.some((m) => m.current && m.on_disk)}
  <SpeedPanel {store} onchange={load} />
{/if}

<!-- Every model SPA can run: choose one and it is sized, saved and started in one step. -->
<section class="panel" aria-labelledby="models-title">
  <h2 id="models-title"><Icon name="cpu" size={14} /> {current ? "Switch model" : "Choose a model"}</h2>
  {#if cat?.hardware}
    <p class="note top">
      This computer: {cat.hardware.ram_gb} GB memory · {cat.hardware.cpu_cores || cat.hardware.cpu_threads} {cat.hardware.cpu_cores ? "cores" : "threads"} ·
      {cat.hardware.gpu_name ? `${cat.hardware.gpu_name}${cat.hardware.vram_gb ? `, ${cat.hardware.vram_gb} GB` : ""}` : "no dedicated GPU found"}.
      SPA sizes each model for it.
    </p>
  {/if}

  {#if cat && !cat.gpu_runtime}
    <div class="tip">
      <span><b>Your graphics card is not used yet.</b> The GPU runtime (llama.cpp for Vulkan) runs models several times faster on NVIDIA, AMD and Intel graphics.</span>
      {#if gpuFetch}
        <div class="bar" role="progressbar" aria-label="Downloading the GPU runtime" aria-valuemin="0" aria-valuemax="100" aria-valuenow={pct(gpuFetch)}>
          <i style:width="{pct(gpuFetch)}%"></i><small>{pct(gpuFetch)}%</small>
        </div>
      {:else}
        <button onclick={getGpuRuntime} disabled={!core.connected || downloading}>Download · {size(cat.gpu_runtime_bytes)}</button>
      {/if}
    </div>
  {/if}

  {#if cat}
    <ul class="models">
      {#each cat.models as m (m.alias)}
        {@const mine = setupState.alias === m.alias}
        <li class:current={m.current} class:best={bestFit(m)}>
          <div class="mname">
            <b>{m.label}</b>
            {#if m.current}<span class="tag">{m.on_disk && core.model.state === "ready" ? "In use" : "Chosen"}</span>{:else if bestFit(m)}<span class="tag gold">Best fit</span>{/if}
          </div>
          <p>{m.blurb}</p>
          <div class="facts">
            <span class="fact runs {m.runs}">{runsText(m)}</span>
            <span class="fact">≈ {m.memory_gb} GB memory</span>
            <span class="fact">{m.on_disk ? "On this computer" : `${size(m.bytes)} download`}</span>
          </div>
          <div class="act">
            {#if mine && downloading}
              <div class="bar" role="progressbar" aria-label={`Downloading ${m.label}`} aria-valuemin="0" aria-valuemax="100"
                aria-valuenow={setupState.total ? pct({ done: setupState.done ?? 0, total: setupState.total }) : 0}>
                <i style:width="{setupState.total ? pct({ done: setupState.done ?? 0, total: setupState.total }) : 0}%"></i>
                <small>{setupState.state === "verifying" ? "Checking…" : setupState.state === "configuring" ? "Setting up…"
                  : setupState.total ? `${pct({ done: setupState.done ?? 0, total: setupState.total })}%` : "Starting…"}</small>
              </div>
              {#if setupState.state === "downloading"}<button class="ghost" onclick={() => core.request("model.download_cancel")}>Pause</button>{/if}
            {:else if !m.current}
              <button class:primary={bestFit(m)} disabled={blocked || downloading || m.runs === "too_big"} onclick={() => use(m)}>
                {switching === m.alias ? "Switching…" : m.on_disk ? "Use" : mine && setupState.state === "paused" ? "Resume download"
                  : `Download · ${size(m.bytes)}`}
              </button>
              {#if !guided && m.own_bytes > 0 && asking !== m.alias}
                <button class="ghost" aria-label={`Delete the files of ${m.label}`} disabled={blocked || downloading || deleting}
                  onclick={() => askDelete(m.alias)}><Icon name="trash" size={12} /> Delete</button>
              {/if}
            {/if}
          </div>
          {#if asking === m.alias && m.own_bytes > 0}
            <div class="confirm-rm" role="alert">
              <span><b>Delete the files SPA downloaded for {m.label}?</b> This frees {size(m.own_bytes)}. You can download them again later.{cat.step_up === m.alias ? " SPA loads this model when a step is too hard for the one in use." : ""}</span>
              <div class="rm-actions">
                <button class="ghost" disabled={deleting} onclick={() => askDelete("")}>Cancel</button>
                <button class="danger" aria-label={`Confirm deleting the files of ${m.label}`} disabled={blocked || downloading || deleting} onclick={() => deleteModel(m)}>{deleting ? "Deleting…" : "Delete"}</button>
              </div>
              {#if deleteError}<small class="err">{deleteError}</small>{/if}
            </div>
          {/if}
          {#if mine && setupState.state === "paused"}<small class="sub">Download paused. Your progress is saved.</small>{/if}
          {#if mine && setupState.state === "error"}<small class="sub err">{setupState.detail}</small>{/if}
        </li>
      {/each}
    </ul>
    <p class="note">From Hugging Face under Apache-2.0, checked against its SHA-256 before use.{cat.extra_bytes ? ` The first download also adds llama.cpp (${size(cat.extra_bytes)}).` : ""}</p>
  {:else if !error}
    <p class="note">Looking at the models on this computer…</p>
  {/if}
</section>

{#if !guided}
<section class="panel">
  <h2><Icon name="list" size={14} /> Long chats</h2>
  <p class="note top">When a chat grows past this size, SPA summarizes its older messages with the local model and keeps the last two exchanges word for word, so it never runs out of memory.</p>
  <div class="field">
    <div class="lbl">
      <b>Summarize at {(compactOn ? s.model.compact_at : compactAuto).toLocaleString()} tokens</b>
      <small>{compactOn ? `Your choice, between ${COMPACT_MIN.toLocaleString()} and ${compactTop.toLocaleString()} for this chat memory.` : `Automatic: 60% of what fits next to the answer (${compactTop.toLocaleString()} tokens).`}</small>
    </div>
    <div class="seg small" role="radiogroup" aria-label="Summarize long chats">
      <button role="radio" aria-checked={!compactOn} class:on={!compactOn} onclick={() => (s.model.compact_at = 0)}>Automatic</button>
      <button role="radio" aria-checked={compactOn} class:on={compactOn} onclick={() => setCompact(compactAuto)}>Custom</button>
    </div>
  </div>
  {#if compactOn}
    <div class="slider">
      <input type="range" min={COMPACT_MIN} max={compactTop} step="256" value={s.model.compact_at}
        oninput={(e) => setCompact(Number(e.currentTarget.value))} aria-label="Summarize at, in tokens" />
      <span class="ticks"><small>{COMPACT_MIN.toLocaleString()}</small><small>{compactTop.toLocaleString()}</small></span>
    </div>
  {/if}
  <p class="note">Changes here apply when you save.</p>
</section>
{/if}

<section class="panel">
  <details class="advanced" bind:this={advanced}>
    <summary><Icon name="chevron" size={12} /> {guided ? "Use model files you already have" : "Advanced"}</summary>
    <p class="note">{guided ? "Point SPA at a .gguf model file and, if you have one, your own llama-server. Then choose Save changes."
      : "For your own model files and fine-tuning. Changes here apply when you save; choosing a model above sets most of them for you."}</p>
    <div class="grid">
      <label class="span2">Model file (.gguf)<input bind:value={s.model.gguf_path} placeholder="D:\models\Qwen3.5-4B-Q4_K_M.gguf" /></label>
      <label class="span2">llama-server program <small>Leave blank to use SPA's runtime.</small><input bind:value={s.model.llama_server} placeholder="C:\llama.cpp\llama-server.exe" /></label>
      {#if !guided}
        <label class="span2">Vision file for {s.model.alias} (.gguf) <small>optional</small><input value={s.model.projectors?.[s.model.alias] ?? ""} oninput={(e) => (s.model.projectors = { ...s.model.projectors, [s.model.alias]: e.currentTarget.value })} placeholder="D:\models\Qwen3.5-4B-mmproj-F16.gguf" /></label>
        <label>Name<input bind:value={s.model.alias} /></label>
        <label>GPU layers <small>0 = CPU only</small><input type="number" min="0" bind:value={s.model.gpu_layers} /></label>
        <label>GPU <small>blank = llama.cpp picks</small><input bind:value={s.model.device} placeholder="Vulkan1" /></label>
        <label>CPU threads <small>blank = automatic</small><input type="number" min="1" value={s.model.threads ?? ""} oninput={(e) => (s.model.threads = e.currentTarget.value ? Number(e.currentTarget.value) : null)} /></label>
        <label>Chat memory <small>tokens</small><input type="number" min="2048" step="1024" bind:value={s.model.context} /></label>
        <label>Answer length <small>max tokens</small><input type="number" min="128" bind:value={s.model.max_tokens} /></label>
        <label>Most steps per task <small>a ceiling; loops stop on their own</small><input type="number" min="1" max="200" bind:value={s.max_steps} /></label>
        <div class="inline"><Switch on={s.model.reasoning} set={(v) => (s.model.reasoning = v)} label="Reasoning" /><span>Reasoning <small>slower, sometimes better</small></span></div>
        <div class="inline"><Switch on={s.outcome_check !== false} set={(v) => (s.outcome_check = v)} label="Check finished tasks" /><span>Check finished tasks <small>says when it is not sure a task worked</small></span></div>
      {/if}
    </div>
  </details>
</section>
{/if}

<style>
  .now-head { display: flex; align-items: center; gap: 12px; }
  .now-head .lbl { flex: 1; }
  .now-head h2 { margin: 0; font-size: 18px; }
  .now-head .led { width: 10px; height: 10px; align-self: center; }
  .now-head + .field { margin-top: 10px; }
  .now .seg button:disabled { opacity: .55; }
  .tip { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 14px; margin-top: 10px; padding: 10px 12px; background: var(--gold-soft); border: 2px solid var(--navy); font-size: 12.5px; line-height: 1.45; }
  .models { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 8px; }
  .models li { display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "name act" "blurb act" "chips act" "sub sub"; gap: 4px 16px; align-items: center; padding: 11px 13px; background: var(--paper); border: 2px solid var(--cream); }
  .models li.current { border-color: var(--navy); background: var(--surface-raised); box-shadow: var(--shadow-card); }
  .models li.best { border-color: var(--gold); }
  .mname { grid-area: name; display: flex; align-items: center; gap: 8px; }
  .mname b { font-size: 14.5px; color: var(--navy); }
  .models p { grid-area: blurb; margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.4; }
  .facts { grid-area: chips; display: flex; flex-wrap: wrap; gap: 4px; margin-top: 3px; }
  .fact { font-size: 11px; font-weight: 600; padding: 2px 6px; background: var(--surface-raised); border: 1px solid var(--line); color: var(--ink); }
  .fact.runs.gpu { background: var(--ok-soft); border-color: var(--ok); color: var(--ok); }
  .fact.runs.partial { background: var(--gold-soft); border-color: var(--gold); color: var(--warn-ink); }
  .fact.runs.too_big { background: var(--dest-soft); border-color: var(--dest); color: var(--dest-ink); }
  .act { grid-area: act; display: flex; align-items: center; gap: 8px; justify-self: end; }
  .sub { grid-area: sub; color: var(--muted); font-size: 12px; }
  .sub.err { color: var(--dest); }
  .confirm-rm { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 14px; margin-top: 6px; padding: 8px 10px; border: 2px solid var(--dest); background: var(--dest-soft); font-size: 12.5px; line-height: 1.45; color: var(--dest-ink); }
  .confirm-rm span { flex: 1 1 260px; }
  .confirm-rm .err { flex-basis: 100%; font-weight: 600; }
  .rm-actions { display: flex; gap: 8px; }
  .tag { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 1px 5px; background: var(--navy); color: var(--cream); }
  .tag.gold { background: var(--gold); color: var(--navy); }
  .bar { position: relative; width: 150px; height: 20px; background: var(--surface-raised); border: 2px solid var(--navy); }
  .bar i { display: block; height: 100%; background: var(--gold); }
  .bar small { position: absolute; inset: 0; display: grid; place-items: center; font-size: 10.5px; font-weight: 700; color: var(--navy); font-variant-numeric: tabular-nums; }
  .note.err { color: var(--dest); }
  .slider { padding: 2px 0 4px; }
  .slider input { width: 100%; accent-color: var(--navy); }
  .ticks { display: flex; justify-content: space-between; color: var(--muted); }
  .advanced summary { display: flex; gap: 6px; align-items: center; cursor: pointer; font-weight: 700; font-size: 13px; color: var(--navy); width: max-content; list-style: none; }
  .advanced summary::-webkit-details-marker { display: none; }
  .advanced[open] summary :global(svg) { rotate: 180deg; }
  @container page (max-width: 600px) {
    .models li { grid-template-columns: minmax(0, 1fr); grid-template-areas: "name" "blurb" "chips" "act" "sub"; }
    .act { justify-self: start; margin-top: 4px; }
    .tip { grid-template-columns: minmax(0, 1fr); }
    .now-head { flex-wrap: wrap; }
  }
</style>
