<script lang="ts">
  // The model setup: this computer's hardware, the suggested setups, status and advanced options.
  import { onMount, tick } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import ModelSetup from "./ModelSetup.svelte";
  import SpeedPanel from "./SpeedPanel.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store, guided = false }: { store: SettingsStore; guided?: boolean } = $props();
  const s = $derived(store.s);
  const dirty = $derived(store.dirty);
  const hw = $derived(store.hw);
  const family = $derived(store.family);
  const setFamily = (f: "qwen" | "gemma") => store.setFamily(f);
  let advanced = $state<HTMLDetailsElement>();
  let filesShown = $state(false);

  async function useExistingFiles() {
    filesShown = true;
    await tick();
    if (!advanced) return;
    advanced.open = true;
    advanced.scrollIntoView({ block: "start" });
    advanced.querySelector("input")?.focus({ preventScroll: true });
  }

  const TIER: Record<string, string> = { T1: "Light machine", T2: "Standard machine", T3: "Enhanced machine" };

  function applyProfile(p: any) {
    const dir = s.model.gguf_path.match(/^(.*)[\\/][^\\/]*$/)?.[1];
    Object.assign(s.model, {
      alias: p.alias, gpu_layers: p.gpu_layers, context: p.context, threads: p.threads,
      max_tokens: p.max_tokens, reasoning: p.reasoning,
      // The runtime and GPU the core sized this setup for (ADR-0033).
      llama_server: p.llama_server, device: p.device, cache_type: p.cache_type,
    });
    if (dir && p.available) s.model.gguf_path = `${dir}\\${p.file}`;
  }
  const isCurrent = (p: any) =>
    s && s.model.alias === p.alias && s.model.context === p.context && s.model.gpu_layers === p.gpu_layers
    && (s.model.device ?? "") === p.device;
  const where = (p: any) => !p.gpu_layers ? "CPU"
    : p.layers_total && p.gpu_layers < p.layers_total ? `GPU · ${p.gpu_layers} of ${p.layers_total} layers` : "GPU";
  const matched = $derived(hw?.profiles?.some(isCurrent) ?? false);

  // Seeing the screen (ADR-0030): vision per model. Each projector is downloaded only when the
  // user presses its button, and checked against SPA's catalog before use.
  type VisionRow = {
    alias: string; family: string; current: boolean; on: boolean; file: string; size: number;
    extra_gb: number; path: string; have: boolean; can_download: boolean; fits: boolean | null;
  };
  let rows = $state<VisionRow[]>([]);
  let fetching = $state<Record<string, { done: number; total: number }>>({});
  let turnOnAfter = $state<Record<string, boolean>>({});
  let visionError = $state("");
  const mb = (n: number) => Math.round(n / 1_048_576).toLocaleString();
  const gb = (n: number) => n.toFixed(1);
  const visionOn = (alias: string) => s.model.vision?.[alias] === true;
  const projectorOf = (r: VisionRow) => s.model.projectors?.[r.alias] || (r.have ? r.path : "");
  const inUse = $derived(rows.find((r) => r.current));
  const listed = $derived(rows.filter((r) => r.current || r.family === family));

  async function loadVision(): Promise<void> {
    try {
      const v: any = await core.request("model.vision");
      rows = v.models ?? [];
      const job = v.download;
      const row = job && rows.find((r) => r.file === job.file);
      fetching = row ? { [row.alias]: { done: job.done, total: job.total } } : {};
    } catch {
      rows = [];
    }
  }
  function setVision(r: VisionRow, on: boolean): void {
    s.model.vision = { ...s.model.vision, [r.alias]: on };
    if (on && !s.model.projectors?.[r.alias] && r.have) s.model.projectors = { ...s.model.projectors, [r.alias]: r.path };
    store.loadHardware(); // the setups' memory needs change with vision
  }
  async function download(r: VisionRow, thenTurnOn = false): Promise<void> {
    visionError = "";
    try {
      const got: any = await core.request("model.download_projector", { alias: r.alias });
      if (got?.started) {
        fetching = { ...fetching, [r.alias]: { done: 0, total: r.size } };
        if (thenTurnOn) turnOnAfter = { ...turnOnAfter, [r.alias]: true };
      } else visionError = "Another download is running; wait for it to finish.";
    } catch (e: any) {
      visionError = e?.message ?? "Could not start the download.";
    }
  }
  function downloaded(alias: string, path: string): void {
    const { [alias]: _, ...rest } = fetching;
    fetching = rest;
    // The core saved the path already: record it as saved, so the page is not left "unsaved".
    s.model.projectors = { ...s.model.projectors, [alias]: path };
    const saved = JSON.parse(store.original);
    saved.model.projectors = { ...saved.model.projectors, [alias]: path };
    store.original = JSON.stringify(saved);
    loadVision().then(() => {
      const r = rows.find((x) => x.alias === alias);
      if (r && turnOnAfter[alias]) setVision(r, true);
    });
  }
  onMount(() => {
    if (!guided) loadVision();
    return core.onEvent((m, p: any) => {
      if (guided) return;
      if (m === "download.progress") fetching = { ...fetching, [p.alias]: { done: p.done, total: p.total } };
      else if (m === "download.finished") downloaded(p.alias, p.path);
      else if (m === "download.failed") {
        const { [p.alias]: _, ...rest } = fetching;
        fetching = rest;
        visionError = p.error;
      } else if (m === "settings.changed") loadVision();
    });
  });

  // Long chats (ADR-0028): past this many tokens, older turns are summarized. The core clamps
  // it again, leaving room for the tool definitions too.
  const COMPACT_MIN = 2048;
  const compactTop = $derived(Math.max(COMPACT_MIN, s.model.context - s.model.max_tokens - 384));
  const compactAuto = $derived(Math.round(compactTop * 0.6));
  const compactOn = $derived(s.model.compact_at > 0);
  function setCompact(v: number) {
    s.model.compact_at = Math.max(COMPACT_MIN, Math.min(compactTop, Math.round(v / 256) * 256));
  }
</script>

<ModelSetup {store} {guided} onexisting={useExistingFiles} />

{#if !guided}
<section class="panel">
  <h2><Icon name="cpu" size={14} /> This computer</h2>
  {#if hw?.hardware}
    <div class="specs">
      <div><small>Memory</small><b>{hw.hardware.ram_gb} GB</b></div>
      <div><small>Processor</small><b>{hw.hardware.cpu_cores ? `${hw.hardware.cpu_cores} cores · ${hw.hardware.cpu_threads} threads` : `${hw.hardware.cpu_threads} threads`}</b></div>
      <div class="wide"><small>Graphics</small><b>{hw.hardware.gpu_name ?? "No dedicated GPU found"}{hw.hardware.vram_gb ? ` · ${hw.hardware.vram_gb} GB` : ""}</b></div>
      <div><small>Class</small><b>{TIER[hw.hardware.tier] ?? "Unknown"}</b></div>
    </div>
  {:else if hw}
    <p class="muted">SPA could not read this computer's hardware. The setups below assume a light machine.</p>
  {:else}
    <p class="muted">Checking the hardware…</p>
  {/if}
</section>

<SpeedPanel {store} />

<section class="panel">
  <div class="panel-top">
    <h2><Icon name="bolt" size={14} /> Performance profiles</h2>
    <div class="seg small" role="radiogroup" aria-label="Model family">
      <button role="radio" aria-checked={family === "qwen"} class:on={family === "qwen"} onclick={() => setFamily("qwen")}>Qwen 3.5</button>
      <button role="radio" aria-checked={family === "gemma"} class:on={family === "gemma"} onclick={() => setFamily("gemma")}>Gemma 4</button>
    </div>
  </div>
  <p class="note">Apply a profile for a model you already have. Larger profiles use more memory.</p>
  <div class="profiles">
    {#each hw?.profiles ?? [] as p, i}
      <button class="profile" class:on={isCurrent(p)} onclick={() => applyProfile(p)} disabled={!p.available} aria-pressed={isCurrent(p)}>
        <span class="ptop">
          <span class="bars" aria-hidden="true">{#each [0, 1, 2] as b}<i class:lit={b <= i}></i>{/each}</span>
          <b>{p.label}</b>
          {#if p.recommended}<span class="badge">Recommended</span>{/if}
        </span>
        <span class="pdesc">{p.summary}</span>
        <span class="pmeta">
          <span>{p.alias}</span><span>{p.context / 1024}k context</span><span>{where(p)}</span>
          <span title="Estimated memory this setup takes">≈ {p.memory_gb} GB</span>
          {#if p.vision}<span class="vis" title="Included in the estimate">vision +{p.vision_gb.toFixed(1)} GB</span>{/if}
        </span>
        {#if !p.available}<span class="warn">Model file unavailable</span>{/if}
      </button>
    {/each}
  </div>
  {#if hw && !matched}<p class="note">Your current settings are custom (see Advanced).</p>{/if}
</section>

<section class="panel">
  <h2><Icon name="list" size={14} /> Long chats</h2>
  <p class="note top">When a chat grows past this size, SPA summarizes its older messages with the local model and keeps the last two exchanges word for word, so it never runs out of memory.</p>
  <div class="field">
    <div class="lbl">
      <b>Summarize at {(compactOn ? s.model.compact_at : compactAuto).toLocaleString()} tokens</b>
      <small>{compactOn ? `Your choice, between ${COMPACT_MIN.toLocaleString()} and ${compactTop.toLocaleString()} for this context size.` : `Automatic: 60% of what fits next to the answer (${compactTop.toLocaleString()} tokens).`}</small>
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
</section>

<section class="panel">
  <h2><Icon name="monitor" size={14} /> Seeing the screen</h2>
  <p class="note top">SPA reads windows as text. With vision on, a model can also look at a screenshot when the text is not enough. A screenshot stays in memory for one step and is never saved.</p>
  {#if inUse && inUse.file && !visionOn(inUse.alias)}
    <div class="suggest">
      <span class="badge-r">Recommended</span>
      <div class="lbl">
        <b>Turn on vision for {inUse.alias}</b>
        <small>SPA can then look at the screen to check its work, which gives better results with apps and web pages. It needs about {gb(inUse.extra_gb)} GB more memory{inUse.fits === false ? ", more than this computer may have free" : ""}.</small>
      </div>
      {#if projectorOf(inUse)}
        <button class="primary" onclick={() => setVision(inUse, true)}>Turn on</button>
      {:else if fetching[inUse.alias]}
        <span class="muted">Downloading…</span>
      {:else}
        <button class="primary" onclick={() => download(inUse, true)} disabled={!inUse.can_download}>Download {mb(inUse.size)} MB and turn on</button>
      {/if}
    </div>
  {/if}
  <ul class="vmodels" aria-label="Vision per model">
    {#each listed as r (r.alias)}
      <li class:current={r.current}>
        <div class="vname">
          <b>{r.alias}{#if r.current}<span class="tag">in use</span>{/if}</b>
          <small>
            {#if !r.file}SPA knows no vision projector for this model. Set one in Advanced.
            {:else if projectorOf(r)}Projector ready · about {gb(r.extra_gb)} GB more memory{r.fits === false ? " · may not fit this computer" : ""}
            {:else}Needs {r.file}: {mb(r.size)} MB from huggingface.co, checked before use{/if}
          </small>
        </div>
        {#if fetching[r.alias]}
          <div class="bar" role="progressbar" aria-label={`Downloading the projector for ${r.alias}`} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.floor((fetching[r.alias].done / Math.max(fetching[r.alias].total, 1)) * 100)}>
            <i style:width="{(fetching[r.alias].done / Math.max(fetching[r.alias].total, 1)) * 100}%"></i>
            <small>{mb(fetching[r.alias].done)} / {mb(fetching[r.alias].total)} MB</small>
          </div>
        {:else if r.file && !projectorOf(r)}
          <button onclick={() => download(r)} disabled={!r.can_download} title={r.can_download ? "" : "Set the model file first"}>Download</button>
        {/if}
        <Switch on={visionOn(r.alias)} set={(v) => setVision(r, v)} label={`Vision for ${r.alias}`} disabled={!projectorOf(r) && !visionOn(r.alias)} />
      </li>
    {/each}
  </ul>
  {#if visionError}<p class="note err">{visionError}</p>{/if}
</section>

{/if}

{#if !guided || filesShown || core.model.state === "error" || core.model.state === "starting"}
<section class="panel">
  {#if !guided || core.model.state === "error" || core.model.state === "starting"}
  <div class="status-row" role="status">
    <span class="led" class:ok={core.model.state === "ready"} class:wait={core.model.state === "starting"}></span>
    <div class="lbl"><b>Model {core.model.state}</b><small>{core.model.detail || s.model.alias}</small></div>
    {#if !guided || core.model.state === "error"}
    <button onclick={() => core.request("model.restart")} disabled={dirty || !core.connected} title={dirty ? "Save first" : ""}><Icon name="refresh" size={12} /> Restart model</button>
    {/if}
  </div>
  {/if}
  <details class="advanced" bind:this={advanced}>
    <summary><Icon name="chevron" size={12} /> {guided ? "Local model files" : "Advanced"}</summary>
    <div class="grid">
      <label class="span2">Model file (.gguf)<input bind:value={s.model.gguf_path} placeholder="D:\models\Qwen3.5-4B-Q4_K_M.gguf" /></label>
      <label class="span2">llama-server program <small>Leave blank to use the bundled runtime, if available.</small><input bind:value={s.model.llama_server} placeholder="C:\llama.cpp\llama-server.exe" /></label>
      {#if guided}
        <p class="note span2">Enter the full path to your compatible .gguf file, then choose Save changes.</p>
      {:else}
      <label class="span2">Vision projector for {s.model.alias} (.gguf) <small>optional</small><input value={s.model.projectors?.[s.model.alias] ?? ""} oninput={(e) => (s.model.projectors = { ...s.model.projectors, [s.model.alias]: e.currentTarget.value })} placeholder="D:\models\Qwen3.5-4B-mmproj-F16.gguf" /></label>
      <label>Name<input bind:value={s.model.alias} /></label>
      <label>GPU layers <small>0 = CPU only</small><input type="number" min="0" bind:value={s.model.gpu_layers} /></label>
      <label>Context <small>tokens</small><input type="number" min="2048" step="1024" bind:value={s.model.context} /></label>
      <label>Answer length <small>max tokens</small><input type="number" min="128" bind:value={s.model.max_tokens} /></label>
      <label>Steps per task<input type="number" min="1" max="50" bind:value={s.max_steps} /></label>
      <div class="inline"><Switch on={s.model.reasoning} set={(v) => (s.model.reasoning = v)} label="Reasoning" /><span>Reasoning <small>slower, sometimes better</small></span></div>
      {/if}
    </div>
  </details>
</section>
{/if}

<style>
  .slider { padding: 2px 0 4px; }
  .suggest { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 14px; margin: 10px 0 4px; padding: 14px 14px 12px; background: var(--gold-soft); border: 2px solid var(--navy); box-shadow: 3px 3px 0 var(--navy); }
  .badge-r { position: absolute; top: -10px; left: 10px; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; padding: 2px 6px; background: var(--gold); color: var(--navy); }
  .vmodels { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 6px; }
  .vmodels li { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 6px 12px; padding: 9px 12px; background: var(--paper); border: 2px solid var(--cream); }
  .vmodels li.current { border-color: var(--line); background: #fff; }
  .vname { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .vname b { font-size: 13.5px; color: var(--navy); display: flex; align-items: center; gap: 6px; }
  .vname small { color: var(--muted); overflow-wrap: anywhere; }
  .tag { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 1px 5px; background: var(--navy); color: var(--cream); }
  .bar { position: relative; width: 150px; height: 18px; background: #fff; border: 2px solid var(--navy); }
  .bar i { display: block; height: 100%; background: var(--gold); }
  .bar small { position: absolute; inset: 0; display: grid; place-items: center; font-size: 10.5px; font-weight: 700; color: var(--navy); }
  .pmeta .vis { background: var(--gold-soft); border-color: var(--gold); }
  .note.err { color: var(--dest); }
  .slider input { width: 100%; accent-color: var(--navy); }
  .ticks { display: flex; justify-content: space-between; color: var(--muted); }
  /* hardware */
  .specs { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-top: 8px; }
  .specs > div { background: var(--paper); border: 1px solid var(--cream); padding: 8px 10px; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .specs .wide { grid-column: span 2; }
  .specs small { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
  .specs b { font-size: 13.5px; overflow-wrap: anywhere; }
  .profiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 12px; }
  .profile {
    display: flex; flex-direction: column; align-items: stretch; gap: 8px; text-align: left; padding: 14px;
    background: var(--paper); border: 2px solid var(--line); font-weight: 400; min-height: 150px; position: relative;
  }
  .profile:disabled { opacity: 1; background: transparent; color: var(--muted); }
  .profile:hover:not(.on):not(:disabled) { border-color: var(--navy); background: #fff; }
  .profile.on { border-color: var(--navy); background: var(--gold-soft); box-shadow: 3px 3px 0 var(--navy); }
  .ptop { display: flex; align-items: center; gap: 8px; }
  .ptop b { font-size: 15px; color: var(--navy); }
  .bars { display: inline-flex; gap: 2px; align-items: flex-end; }
  .bars i { width: 5px; background: var(--line); }
  .bars i:nth-child(1) { height: 6px; } .bars i:nth-child(2) { height: 10px; } .bars i:nth-child(3) { height: 14px; }
  .bars i.lit { background: var(--navy); }
  .badge { position: absolute; top: -11px; right: 10px; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; padding: 2px 6px; background: var(--gold); color: var(--navy); }
  .pdesc { font-size: 12.5px; color: var(--muted); line-height: 1.45; flex: 1; }
  .pmeta { display: flex; flex-wrap: wrap; gap: 4px; }
  .pmeta span { font-size: 11px; font-weight: 600; padding: 2px 6px; background: #fff; border: 1px solid var(--line); color: var(--ink); }
  .warn { font-size: 11.5px; color: var(--sens); font-weight: 600; }
  .status-row { display: flex; align-items: center; gap: 12px; }
  .status-row .lbl { flex: 1; }
  .advanced { margin-top: 12px; border-top: 2px solid var(--cream); padding-top: 10px; }
  .advanced summary { display: flex; gap: 6px; align-items: center; cursor: pointer; font-weight: 700; font-size: 13px; color: var(--navy); width: max-content; list-style: none; }
  .advanced summary::-webkit-details-marker { display: none; }
  .advanced[open] summary :global(svg) { rotate: 180deg; }
  @container page (max-width: 600px) {
    .profiles { grid-template-columns: repeat(auto-fit, minmax(min(100%, 158px), 1fr)); }
    .profile { min-height: 0; }
    .suggest { grid-template-columns: minmax(0, 1fr); }
    .vmodels li { grid-template-columns: minmax(0, 1fr) auto; }
    .vmodels li .bar, .vmodels li button { grid-column: 1; grid-row: 2; justify-self: start; }
    .specs { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
