<script lang="ts">
  // Settings: only the user changes these, here (ADR-0012 §7). Saved by the core.
  import { emit } from "@tauri-apps/api/event";
  import { onMount } from "svelte";
  import Icon from "./lib/Icon.svelte";
  import Sprite from "./lib/Sprite.svelte";
  import { core } from "./lib/core.svelte";

  type Tab = "companion" | "model" | "folders" | "tools" | "mcp" | "memory" | "activity" | "about";
  const NAV: { group: string; items: [Tab, string, string][] }[] = [
    { group: "", items: [["companion", "Companion", "face"], ["model", "Model", "cpu"]] },
    { group: "Permissions", items: [["folders", "Allowed folders", "folder"], ["tools", "Tools", "tools"]] },
    { group: "Connections", items: [["mcp", "MCP servers", "plug"]] },
    { group: "Your data", items: [["memory", "Memory", "brain"], ["activity", "Activity log", "list"]] },
    { group: "", items: [["about", "About", "info"]] },
  ];
  const TITLES: Record<Tab, [string, string]> = {
    companion: ["Companion", "How the character behaves on your desktop."],
    model: ["Model", "The language model SPA thinks with. It runs on this computer; nothing is sent anywhere."],
    folders: ["Allowed folders", "SPA may create, move and write files here without asking. Anywhere else it asks first."],
    tools: ["Tools", "What SPA can use, and when it has to ask you first."],
    mcp: ["MCP servers", "Extra tools from MCP servers. They always start as unknown risk, so SPA asks before each use."],
    memory: ["Memory", "Notes SPA saved because you asked it to remember something. Stored only on this computer."],
    activity: ["Activity log", "Every action, check and approval, newest first."],
    about: ["About", "SPA, your small personal agent."],
  };
  const RISKS: [string, string][] = [
    ["read_only", "Read-only"], ["reversible", "Can be undone"], ["sensitive", "Sends data out"],
    ["destructive", "Cannot be undone"], ["unknown", "Unknown"],
  ];
  const SLEEP = [0, 1, 2, 5, 10, 15, 30];
  const CORNERS: [string, string][] = [
    ["top-left", "Top left"], ["top-right", "Top right"], ["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"],
  ];
  const TIER: Record<string, string> = { T1: "Light machine", T2: "Standard machine", T3: "Enhanced machine" };

  let tab = $state<Tab>("companion");
  let s = $state<any>(null);
  let original = $state("");
  let tools = $state<any[]>([]);
  let notes = $state<any[]>([]);
  let audit = $state<any[]>([]);
  let filter = $state("");
  let toast = $state("");
  let saving = $state(false);
  let newFolder = $state("");
  let coreState = $state<any>(null);
  let hw = $state<any>(null);
  let family = $state<"qwen" | "gemma">("qwen");
  let customSleep = $state(false);

  const dirty = $derived(s !== null && JSON.stringify(s) !== original);

  onMount(() => {
    core.start();
    return core.onEvent((m) => {
      if (m === "mcp.connected" || m === "settings.changed") loadTools();
    });
  });

  $effect(() => {
    if (core.connected && !s) load();
  });

  async function load() {
    const got = await core.request("settings.get");
    s = got;
    original = JSON.stringify(got);
    family = String(got.model.alias).startsWith("gemma") ? "gemma" : "qwen";
    customSleep = !SLEEP.includes(got.companion.sleep_after_minutes);
    coreState = await core.request("state.get");
    await Promise.all([loadTools(), loadHardware()]);
  }
  async function loadTools() {
    tools = (await core.request("tools.list")).tools;
  }
  async function loadHardware() {
    hw = await core.request("system.profiles", { family }).catch(() => null);
  }
  async function save() {
    saving = true;
    try {
      const got = await core.request("settings.set", { settings: $state.snapshot(s) });
      s = got;
      original = JSON.stringify(got);
      flash("Saved");
      await loadTools();
    } catch (e) {
      flash(String((e as Error).message));
    } finally {
      saving = false;
    }
  }
  function discard() {
    s = JSON.parse(original);
  }
  function flash(t: string) {
    toast = t;
    setTimeout(() => (toast = ""), 2400);
  }

  // ---- model setups ---------------------------------------------------------------------
  function applyProfile(p: any) {
    const dir = s.model.gguf_path.replace(/[\\/][^\\/]*$/, "");
    Object.assign(s.model, {
      alias: p.alias, gpu_layers: p.gpu_layers, context: p.context, threads: p.threads,
      max_tokens: p.max_tokens, reasoning: p.reasoning,
    });
    if (dir) s.model.gguf_path = `${dir}\\${p.file}`;
  }
  const isCurrent = (p: any) =>
    s && s.model.alias === p.alias && s.model.context === p.context && s.model.gpu_layers === p.gpu_layers;
  const matched = $derived(hw?.profiles?.some(isCurrent) ?? false);
  async function setFamily(f: "qwen" | "gemma") {
    family = f;
    await loadHardware();
  }

  // ---- tools ----------------------------------------------------------------------------
  function setRisk(name: string, risk: string) {
    const t = tools.find((x) => x.name === name);
    if (risk === t?.spa.risk) delete s.risk_overrides[name];
    else s.risk_overrides[name] = risk;
    if (risk === "destructive" || risk === "read_only") toggleAlways(name, false);
  }
  function toggleTool(name: string, on: boolean) {
    s.disabled_tools = on ? s.disabled_tools.filter((n: string) => n !== name) : [...s.disabled_tools, name];
  }
  function toggleAlways(name: string, on: boolean) {
    const rest = s.always_allow.filter((n: string) => n !== name);
    s.always_allow = on ? [...rest, name] : rest;
  }
  const groups = $derived.by(() => {
    const out = new Map<string, any[]>();
    for (const t of tools) {
      const key = t.spa.source === "builtin" ? "Built in" : `MCP · ${t.spa.source}`;
      out.set(key, [...(out.get(key) ?? []), t]);
    }
    return [...out.entries()];
  });

  $effect(() => {
    if (!core.connected) return;
    if (tab === "memory") core.request("memory.list").then((r) => (notes = r.notes));
    if (tab === "activity") core.request("audit.tail", { n: 300 }).then((r) => (audit = r.entries.reverse()));
  });
  const shownAudit = $derived(
    filter.trim()
      ? audit.filter((e) => JSON.stringify(e).toLowerCase().includes(filter.trim().toLowerCase()))
      : audit,
  );
  const when = (t: string) => {
    const d = new Date(t);
    return isNaN(+d) ? t : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  };
  const kindTone = (k: string) =>
    /fail|blocked|kill|invalid/.test(k) ? "bad" : /approval|check/.test(k) ? "ask" : /completed|result/.test(k) ? "ok" : "";
</script>

{#snippet toggle(on: boolean, set: (v: boolean) => void, labelText: string, disabled = false)}
  <button class="switch" class:on role="switch" aria-checked={on} aria-label={labelText} {disabled} onclick={() => set(!on)}>
    <span class="knob"></span>
  </button>
{/snippet}

<div class="settings">
  <nav aria-label="Settings sections">
    <div class="brand">
      <div class="mascot"><Sprite anim="idle" scale={1} /></div>
      <div><b>SPA</b><small>Settings</small></div>
    </div>
    {#each NAV as g}
      {#if g.group}<div class="group">{g.group}</div>{/if}
      {#each g.items as [id, label, icon]}
        <button class="nav" class:active={tab === id} aria-current={tab === id ? "page" : undefined} onclick={() => (tab = id)}>
          <Icon name={icon} size={16} /><span>{label}</span>
        </button>
      {/each}
    {/each}
    <div class="grow"></div>
    <div class="conn" class:ok={core.connected}>
      <span class="led"></span>
      {core.connected ? `Connected · model ${core.model.state}` : "Connecting to the core…"}
    </div>
  </nav>

  <main>
    <header class="head">
      <h1>{TITLES[tab][0]}</h1>
      <p>{TITLES[tab][1]}</p>
    </header>

    <div class="body">
      {#if !s}
        <p class="muted">{core.error || "Loading…"}</p>
      {:else if tab === "companion"}
        <section class="panel">
          <h2><Icon name="moon" size={14} /> Sleep</h2>
          <div class="field stack">
            <div class="lbl"><b>Go to sleep after</b><small>When you haven't touched SPA for this long. It never sleeps while working or waiting for your approval.</small></div>
            <div class="seg" role="radiogroup" aria-label="Go to sleep after">
              {#each SLEEP as m}
                <button role="radio" aria-checked={!customSleep && s.companion.sleep_after_minutes === m} class:on={!customSleep && s.companion.sleep_after_minutes === m}
                  onclick={() => { customSleep = false; s.companion.sleep_after_minutes = m; }}>{m === 0 ? "Never" : `${m} min`}</button>
              {/each}
              <button role="radio" aria-checked={customSleep} class:on={customSleep} onclick={() => (customSleep = true)}>Custom</button>
            </div>
            {#if customSleep}
              <label class="custom">
                <input type="number" min="1" max="240" step="1" bind:value={s.companion.sleep_after_minutes} aria-label="Minutes before sleeping" />
                <span>minutes <small>(1 to 240)</small></span>
              </label>
            {/if}
          </div>
          <div class="field">
            <div class="lbl"><b>Where it sleeps</b><small>It walks there, climbs into its bed with a goodnight word and dims a little. In a bottom corner the bed stands on the taskbar. Click it to wake it.</small></div>
            <div class="screen" role="radiogroup" aria-label="Where it sleeps">
              <div class="display">
                {#each CORNERS as [id, name]}
                  <button class="corner {id}" role="radio" aria-checked={s.companion.sleep_corner === id} aria-label={name} title={name}
                    class:on={s.companion.sleep_corner === id} onclick={() => (s.companion.sleep_corner = id)}><i></i></button>
                {/each}
                <button class="stay" role="radio" aria-checked={s.companion.sleep_corner === "stay"} class:on={s.companion.sleep_corner === "stay"}
                  onclick={() => (s.companion.sleep_corner = "stay")}>Stay where it is</button>
                <span class="taskbar"></span>
              </div>
              <span class="stand"></span>
            </div>
          </div>
          <div class="field">
            <div class="lbl"><b>Try it</b><small>{dirty ? "Save first, then try it." : "Sends the character to sleep now."}</small></div>
            <button disabled={dirty} onclick={() => emit("sleep-now")}><Icon name="moon" size={12} /> Sleep now</button>
          </div>
        </section>

        <section class="panel">
          <h2><Icon name="face" size={14} /> Character</h2>
          <div class="field">
            <div class="lbl"><b>Size</b><small>Pixel art is shown at whole sizes so it stays crisp.</small></div>
            <div class="seg" role="radiogroup" aria-label="Size">
              {#each [2, 3] as k}
                <button role="radio" aria-checked={s.companion.scale === k} class:on={s.companion.scale === k} onclick={() => (s.companion.scale = k)}>{k === 2 ? "Small" : "Large"}</button>
              {/each}
            </div>
          </div>
        </section>

        <section class="panel">
          <h2><Icon name="info" size={14} /> Playing with it</h2>
          <ul class="gestures">
            <li><kbd>Click</kbd><span>pokes it, or makes it giggle</span></li>
            <li><kbd>Double-click</kbd><span>opens or closes the chat</span></li>
            <li><kbd>Three quick clicks</kbd><span>a pat on the head</span></li>
            <li><kbd>Lots of clicks</kbd><span>makes it dizzy</span></li>
            <li><kbd>Drag</kbd><span>picks it up (it kicks and flails until you let go); the chat follows to the side facing the middle of the screen</span></li>
            <li><kbd>Right-click</kbd><span>menu: chat, sleep, settings, quit</span></li>
            <li><kbd>Esc</kbd><span>hides the chat</span></li>
          </ul>
          <p class="note">These only answer your mouse. What the character does on its own always shows what the agent is really doing.</p>
        </section>
      {:else if tab === "model"}
        <section class="panel">
          <h2><Icon name="cpu" size={14} /> This computer</h2>
          {#if hw}
            <div class="specs">
              <div><small>Memory</small><b>{hw.hardware.ram_gb} GB</b></div>
              <div><small>CPU threads</small><b>{hw.hardware.cpu_threads}</b></div>
              <div class="wide"><small>Graphics</small><b>{hw.hardware.gpu_name ?? "No dedicated GPU found"}{hw.hardware.vram_gb ? ` · ${hw.hardware.vram_gb} GB` : ""}</b></div>
              <div><small>Class</small><b>{TIER[hw.hardware.tier]}</b></div>
            </div>
          {:else}
            <p class="muted">Checking the hardware…</p>
          {/if}
        </section>

        <section class="panel">
          <div class="panel-top">
            <h2><Icon name="bolt" size={14} /> Choose a setup</h2>
            <div class="seg small" role="radiogroup" aria-label="Model family">
              <button role="radio" aria-checked={family === "qwen"} class:on={family === "qwen"} onclick={() => setFamily("qwen")}>Qwen 3.5 · best at tasks</button>
              <button role="radio" aria-checked={family === "gemma"} class:on={family === "gemma"} onclick={() => setFamily("gemma")}>Gemma 4 · most careful</button>
            </div>
          </div>
          <p class="note">Picked for this computer, like an effort level: more effort gives better answers and takes more memory and time.</p>
          <div class="profiles">
            {#each hw?.profiles ?? [] as p, i}
              <button class="profile" class:on={isCurrent(p)} onclick={() => applyProfile(p)} aria-pressed={isCurrent(p)}>
                <span class="ptop">
                  <span class="bars" aria-hidden="true">{#each [0, 1, 2] as b}<i class:lit={b <= i}></i>{/each}</span>
                  <b>{p.label}</b>
                  {#if p.recommended}<span class="badge">Recommended</span>{/if}
                </span>
                <span class="pdesc">{p.summary}</span>
                <span class="pmeta">
                  <span>{p.alias}</span><span>{p.context / 1024}k context</span><span>{p.gpu_layers ? "GPU" : "CPU"}</span>
                </span>
                {#if !p.available}<span class="warn">Model file not found in the model folder</span>{/if}
              </button>
            {/each}
          </div>
          {#if hw && !matched}<p class="note">Your current settings are custom (see Advanced).</p>{/if}
        </section>

        <section class="panel">
          <div class="status-row">
            <span class="led" class:ok={core.model.state === "ready"} class:wait={core.model.state === "starting"}></span>
            <div class="lbl"><b>Model {core.model.state}</b><small>{core.model.detail || s.model.alias}</small></div>
            <button onclick={() => core.request("model.restart")} disabled={dirty} title={dirty ? "Save first" : ""}><Icon name="refresh" size={12} /> Restart model</button>
          </div>
          <details class="advanced">
            <summary><Icon name="chevron" size={12} /> Advanced</summary>
            <div class="grid">
              <label class="span2">Model file (.gguf)<input bind:value={s.model.gguf_path} placeholder="D:\models\Qwen3.5-4B-Q4_K_M.gguf" /></label>
              <label class="span2">llama-server program<input bind:value={s.model.llama_server} placeholder="C:\llama.cpp\llama-server.exe" /></label>
              <label>Name<input bind:value={s.model.alias} /></label>
              <label>GPU layers <small>0 = CPU only</small><input type="number" min="0" bind:value={s.model.gpu_layers} /></label>
              <label>Context <small>tokens</small><input type="number" min="2048" step="1024" bind:value={s.model.context} /></label>
              <label>Answer length <small>max tokens</small><input type="number" min="128" bind:value={s.model.max_tokens} /></label>
              <label>Steps per task<input type="number" min="1" max="50" bind:value={s.max_steps} /></label>
              <div class="inline">{@render toggle(s.model.reasoning, (v) => (s.model.reasoning = v), "Reasoning")}<span>Reasoning <small>slower, sometimes better</small></span></div>
            </div>
          </details>
        </section>
      {:else if tab === "folders"}
        <section class="panel">
          <ul class="rows">
            {#each s.allowed_folders as f, i}
              <li><Icon name="folder" size={14} /><code>{f}</code><button class="ghost" onclick={() => s.allowed_folders.splice(i, 1)}>Remove</button></li>
            {:else}
              <li class="empty">No folders yet. SPA will ask before changing any file.</li>
            {/each}
          </ul>
          <form class="add" onsubmit={(e) => { e.preventDefault(); if (newFolder.trim()) { s.allowed_folders.push(newFolder.trim()); newFolder = ""; } }}>
            <input bind:value={newFolder} placeholder="C:\Users\you\Documents\SPA" aria-label="Folder to allow" />
            <button class="primary" disabled={!newFolder.trim()}>Add folder</button>
          </form>
        </section>
        <p class="note">Deleting or overwriting always asks, even in these folders. System folders and secret files (keys, browser profiles) are always off-limits.</p>
      {:else if tab === "tools"}
        <p class="note top">Read-only tools run on their own. Others ask according to their risk. “Always allow” is never offered for actions that cannot be undone.</p>
        {#each groups as [name, list]}
          <section class="panel flush">
            <h2 class="pad">{name}</h2>
            <ul class="tools">
              {#each list as t (t.name)}
                {@const risk = s.risk_overrides[t.name] ?? t.spa.risk}
                {@const on = !s.disabled_tools.includes(t.name)}
                <li class:off={!on}>
                  {@render toggle(on, (v) => toggleTool(t.name, v), `Use ${t.name}`)}
                  <div class="tinfo"><b>{t.name.replace(/^[^_]+__/, "").replaceAll("_", " ")}</b><small>{t.description}</small></div>
                  <select class="risk r-{risk}" value={risk} onchange={(e) => setRisk(t.name, e.currentTarget.value)} aria-label="Risk of {t.name}">
                    {#each RISKS as [r, label]}<option value={r}>{label}</option>{/each}
                  </select>
                  <div class="always" title={risk === "destructive" ? "Never for actions that cannot be undone" : risk === "read_only" ? "Read-only tools never ask" : "Don't ask again"}>
                    {@render toggle(s.always_allow.includes(t.name), (v) => toggleAlways(t.name, v), `Always allow ${t.name}`, risk === "read_only" || risk === "destructive")}
                    <small>Always</small>
                  </div>
                </li>
              {/each}
            </ul>
          </section>
        {/each}
      {:else if tab === "mcp"}
        {#each s.mcp_servers as m, i}
          {@const st = coreState?.mcp?.[m.name]}
          <section class="panel">
            <div class="panel-top">
              <h2><Icon name="plug" size={14} /> {m.name || "New server"}</h2>
              <span class="chip {st?.state ?? 'idle'}">{st?.state ?? "not started"}</span>
            </div>
            <div class="grid">
              <label>Name<input bind:value={m.name} /></label>
              <div class="inline">{@render toggle(m.enabled, (v) => (m.enabled = v), "Enabled")}<span>Enabled</span></div>
              <label class="span2">Command (stdio)<input bind:value={m.command} placeholder="npx" /></label>
              <label class="span2">Arguments <small>one per line</small>
                <textarea rows="2" value={m.args.join("\n")} oninput={(e) => (m.args = e.currentTarget.value.split("\n").filter(Boolean))}></textarea></label>
              <label class="span2">…or URL <small>streamable HTTP on this computer</small><input bind:value={m.url} placeholder="http://127.0.0.1:3000/mcp" /></label>
            </div>
            {#if st?.detail}<p class="note">{st.detail}</p>{/if}
            <div class="row-end"><button class="ghost" onclick={() => s.mcp_servers.splice(i, 1)}><Icon name="trash" size={12} /> Remove</button></div>
          </section>
        {:else}
          <section class="panel empty">No MCP servers yet.</section>
        {/each}
        <button onclick={() => s.mcp_servers.push({ name: `server${s.mcp_servers.length + 1}`, command: "", args: [], url: "", enabled: true })}><Icon name="plus" size={12} /> Add server</button>
      {:else if tab === "memory"}
        <section class="panel flush">
          <ul class="rows">
            {#each notes as n (n.id)}
              <li><span class="mtext">{n.text}<small>{when(n.created)}</small></span>
                <button class="ghost" onclick={async () => { await core.request("memory.delete", { id: n.id }); notes = notes.filter((x) => x.id !== n.id); }}><Icon name="trash" size={12} /> Delete</button></li>
            {:else}
              <li class="empty">Nothing remembered yet. Ask SPA to “remember that…”, and it will ask you before saving. Secrets are never stored.</li>
            {/each}
          </ul>
        </section>
      {:else if tab === "activity"}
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
      {:else if tab === "about"}
        <section class="panel">
          <div class="field">
            <div class="lbl"><b>Your name</b><small>Optional. SPA uses it to address you.</small></div>
            <input class="short" bind:value={s.user_name} placeholder="Your name" />
          </div>
          <div class="field">
            <div class="lbl"><b>Kill switch</b><small>Stops everything at once: the shortcut, the Stop all button, or the tray menu.</small></div>
            <kbd>Ctrl + Alt + Shift + K</kbd>
          </div>
          <div class="field">
            <div class="lbl"><b>Conversation</b><small>Forget what was said in the current chat.</small></div>
            <button class="ghost" onclick={async () => { await core.request("chat.clear"); flash("Conversation forgotten"); }}>Forget conversation</button>
          </div>
        </section>
        <p class="note">SPA {coreState?.version} · first preview · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>
      {/if}
    </div>

    {#if dirty}
      <div class="savebar" role="region" aria-label="Unsaved changes">
        <span>You have unsaved changes</span>
        <button class="ghost" onclick={discard} disabled={saving}>Discard</button>
        <button class="primary" onclick={save} disabled={saving}>{saving ? "Saving…" : "Save changes"}</button>
      </div>
    {/if}
    {#if toast}<div class="toast" role="status">{toast}</div>{/if}
  </main>
</div>

<style>
  .settings { display: grid; grid-template-columns: 232px 1fr; height: 100vh; background: var(--paper); }

  /* ---- sidebar ----------------------------------------------------------------------------- */
  nav { background: var(--navy); color: var(--cream); display: flex; flex-direction: column; padding: 14px 10px; gap: 2px; overflow-y: auto; }
  .brand { display: flex; align-items: center; gap: 10px; padding: 0 6px 14px; margin-bottom: 6px; border-bottom: 2px solid rgba(244, 236, 216, 0.12); }
  .mascot { width: 48px; height: 48px; overflow: hidden; flex: none; background: rgba(244, 236, 216, 0.06); }
  .mascot :global(canvas) { margin-top: -24px; }
  .brand b { display: block; color: var(--gold); font-size: 18px; letter-spacing: 0.12em; }
  .brand small { color: #b9b1a0; font-size: 12px; }
  .group { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.1em; color: #8f8878; padding: 14px 10px 4px; }
  .nav {
    display: flex; align-items: center; gap: 10px; width: 100%; background: none; border: 0; color: var(--cream);
    text-align: left; padding: 9px 10px; font-size: 13px; font-weight: 500; position: relative;
    justify-content: flex-start;
  }
  .nav:hover:not(.active) { background: rgba(244, 236, 216, 0.08); }
  .nav.active { background: var(--cream); color: var(--navy); font-weight: 700; }
  .nav.active::before { content: ""; position: absolute; left: -10px; top: 0; bottom: 0; width: 4px; background: var(--gold); }
  .grow { flex: 1; }
  .conn { display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: #b9b1a0; padding: 10px; }
  .led { width: 8px; height: 8px; background: #8a826f; flex: none; }
  .conn.ok .led, .led.ok { background: #8fd18f; }
  .led.wait { background: var(--gold); animation: blink 1s steps(2) infinite; }
  @keyframes blink { 50% { opacity: 0.3; } }

  /* ---- content ------------------------------------------------------------------------------ */
  main { position: relative; display: flex; flex-direction: column; min-width: 0; overflow: hidden; }
  .head { padding: 26px 36px 18px; border-bottom: 2px solid var(--line); background: var(--paper); }
  h1 { margin: 0; font-size: 22px; color: var(--navy); letter-spacing: -0.01em; }
  .head p { margin: 6px 0 0; color: var(--muted); font-size: 13.5px; line-height: 1.5; max-width: 68ch; }
  .body { flex: 1; overflow-y: auto; padding: 22px 36px 96px; display: flex; flex-direction: column; gap: 16px; max-width: 920px; }

  .panel { background: #fff; border: 2px solid var(--line); box-shadow: 4px 4px 0 rgba(217, 204, 171, 0.55); padding: 16px 18px; }
  .panel.flush { padding: 0; }
  .panel.empty { color: var(--muted); font-size: 13px; }
  .panel h2 { display: flex; align-items: center; gap: 8px; margin: 0 0 6px; font-size: 13px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--navy); }
  .panel h2.pad { padding: 14px 18px 8px; margin: 0; border-bottom: 2px solid var(--cream); }
  .panel-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 4px; }
  .panel-top h2 { margin: 0; }
  .note { margin: 6px 0 0; color: var(--muted); font-size: 12.5px; line-height: 1.5; max-width: 72ch; }
  .note.top { margin: 0; }
  .muted { color: var(--muted); }
  .mono { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; color: var(--muted); }

  .field { display: grid; grid-template-columns: minmax(220px, 1fr) auto; gap: 18px; align-items: center; padding: 14px 0; border-top: 2px solid var(--cream); }
  .panel h2 + .field { border-top: 0; }
  .field.stack { grid-template-columns: 1fr; gap: 10px; }
  .field.stack .seg { justify-self: start; }
  label.custom { flex-direction: row; align-items: center; gap: 10px; font-weight: 600; }
  label.custom input { width: 90px; }
  .lbl { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .lbl b { font-size: 13.5px; color: var(--ink); }
  .lbl small { color: var(--muted); font-size: 12px; line-height: 1.45; max-width: 52ch; }

  /* segmented control */
  .seg { display: inline-flex; flex-wrap: nowrap; border: 2px solid var(--navy); background: var(--paper); }
  .seg button { border: 0; border-right: 2px solid var(--line); background: transparent; padding: 6px 11px; font-weight: 600; }
  .seg button:last-child { border-right: 0; }
  .seg button.on { background: var(--navy); color: var(--cream); }
  .seg button:hover:not(.on) { background: var(--gold-soft); }
  .seg.small button { font-size: 11.5px; padding: 5px 9px; }

  /* the corner picker: a tiny pixel monitor */
  .screen { display: flex; flex-direction: column; align-items: center; }
  .display { position: relative; width: 236px; height: 140px; background: #2a3858; border: 4px solid var(--navy); box-shadow: inset 0 0 0 2px #3b4c74; }
  .taskbar { position: absolute; left: 0; right: 0; bottom: 0; height: 12px; background: var(--night); }
  .stand { width: 46px; height: 10px; background: var(--navy); box-shadow: 0 6px 0 -2px var(--navy); }
  .corner { position: absolute; width: 42px; height: 34px; padding: 0; border: 2px dashed rgba(244, 236, 216, 0.35); background: transparent; }
  .corner i { position: absolute; inset: 9px 13px; background: rgba(244, 236, 216, 0.3); }
  .corner:hover:not(.on) { border-color: var(--gold-soft); }
  .corner.on { border: 2px solid var(--gold); background: rgba(227, 168, 50, 0.18); }
  .corner.on i { background: var(--gold); }
  .top-left { top: 6px; left: 6px; } .top-right { top: 6px; right: 6px; }
  .bottom-left { bottom: 14px; left: 6px; } .bottom-right { bottom: 14px; right: 6px; }
  .bottom-left i, .bottom-right i { inset: 14px 13px 4px; }
  .stay { position: absolute; left: 50%; top: 50%; translate: -50% -60%; font-size: 11px; padding: 4px 8px; background: transparent; color: var(--cream); border: 2px dashed rgba(244, 236, 216, 0.35); }
  .stay.on { border: 2px solid var(--gold); color: var(--gold); background: rgba(227, 168, 50, 0.18); }
  .stay:hover:not(.on) { background: rgba(244, 236, 216, 0.08); }

  .gestures { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 8px; }
  .gestures li { display: grid; grid-template-columns: 150px 1fr; gap: 12px; align-items: baseline; font-size: 13px; }
  kbd { font: inherit; font-size: 11.5px; font-weight: 700; padding: 2px 8px; background: var(--cream); border: 2px solid var(--line); border-bottom-width: 3px; width: max-content; color: var(--navy); }

  /* hardware */
  .specs { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-top: 8px; }
  .specs > div { background: var(--paper); border: 2px solid var(--cream); padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .specs .wide { grid-column: span 2; }
  .specs small { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
  .specs b { font-size: 13.5px; overflow-wrap: anywhere; }

  .profiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 12px; }
  .profile {
    display: flex; flex-direction: column; align-items: stretch; gap: 8px; text-align: left; padding: 14px;
    background: var(--paper); border: 2px solid var(--line); font-weight: 400; min-height: 150px; position: relative;
  }
  .profile:hover:not(.on) { border-color: var(--navy); background: #fff; }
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
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; margin-top: 12px; }
  .span2 { grid-column: span 2; }
  label { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; font-weight: 600; color: var(--ink); }
  label small, .inline small { font-weight: 400; color: var(--muted); }
  .inline { display: flex; align-items: center; gap: 10px; font-size: 12.5px; font-weight: 600; }
  input.short { width: 240px; }

  /* pixel switch */
  .switch { width: 40px; height: 22px; padding: 0; position: relative; flex: none; border: 2px solid var(--navy); background: var(--line); }
  .switch .knob { position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; background: #fff; box-shadow: inset 0 -2px 0 rgba(0, 0, 0, 0.15); transition: translate 140ms ease-out; }
  .switch.on { background: var(--ok); }
  .switch.on .knob { translate: 18px 0; }
  .switch:hover:not(:disabled) { background: #c9bb95; }
  .switch.on:hover:not(:disabled) { background: #356a3f; }
  .switch:disabled { opacity: 0.35; }

  /* lists */
  .rows { list-style: none; margin: 0; padding: 0; }
  .rows li { display: flex; align-items: center; gap: 10px; padding: 10px 18px; border-top: 2px solid var(--cream); font-size: 13px; }
  .panel:not(.flush) .rows li { padding: 10px 0; }
  .rows li:first-child { border-top: 0; }
  .rows li code { flex: 1; overflow-wrap: anywhere; }
  .rows li.empty { color: var(--muted); }
  .mtext { flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .mtext small { color: var(--muted); font-size: 11px; }
  .add { display: flex; gap: 8px; margin-top: 12px; }
  .add input { flex: 1; }
  .row-end { display: flex; justify-content: flex-end; margin-top: 10px; }

  .tools { list-style: none; margin: 0; padding: 0; }
  .tools li { display: grid; grid-template-columns: auto 1fr 150px 72px; gap: 14px; align-items: center; padding: 12px 18px; border-top: 2px solid var(--cream); }
  .tools li:first-child { border-top: 0; }
  .tools li.off .tinfo { opacity: 0.5; }
  .tinfo { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .tinfo b { font-size: 13px; text-transform: capitalize; }
  .tinfo small { color: var(--muted); font-size: 12px; line-height: 1.4; }
  select.risk { font-size: 12px; font-weight: 600; padding: 5px 6px; border-width: 2px; }
  .r-read_only { border-color: var(--ok); color: var(--ok); }
  .r-reversible { border-color: var(--rev); color: var(--rev); }
  .r-sensitive { border-color: var(--sens); color: var(--sens); }
  .r-destructive { border-color: var(--dest); color: var(--dest); }
  .r-unknown { border-color: var(--unk); color: var(--unk); }
  .always { display: flex; flex-direction: column; align-items: center; gap: 3px; }
  .always small { font-size: 10.5px; color: var(--muted); }

  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); }
  .chip.connected { background: #e3f1e5; color: var(--ok); }
  .chip.error { background: #fbe9e5; color: var(--dest); }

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

  button.ghost { background: transparent; border-color: var(--line); display: inline-flex; gap: 6px; align-items: center; }
  button.ghost:hover:not(:disabled) { border-color: var(--navy); background: var(--gold-soft); }
  button { display: inline-flex; gap: 6px; align-items: center; justify-content: center; }

  .savebar {
    position: absolute; left: 36px; right: 36px; bottom: 18px; max-width: 848px; display: flex; align-items: center; gap: 10px;
    padding: 10px 12px 10px 16px; background: var(--navy); color: var(--cream); box-shadow: 4px 4px 0 rgba(18, 26, 44, 0.3);
    animation: rise 180ms cubic-bezier(0.16, 1, 0.3, 1) both; font-size: 13px;
  }
  .savebar span { flex: 1; }
  .savebar .ghost { color: var(--cream); border-color: rgba(244, 236, 216, 0.35); }
  .savebar .ghost:hover:not(:disabled) { color: var(--navy); }
  .savebar .primary { background: var(--gold); color: var(--navy); border-color: var(--gold); }
  .savebar .primary:hover:not(:disabled) { background: #f0bb4d; }
  @keyframes rise { from { opacity: 0; translate: 0 8px; } }
  .toast { position: absolute; right: 36px; top: 22px; background: var(--ok); color: #fff; font-size: 12.5px; font-weight: 600; padding: 6px 12px; }

  @media (max-width: 860px) {
    .profiles { grid-template-columns: 1fr; }
    .specs { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .seg { flex-wrap: wrap; }
    .field { grid-template-columns: 1fr; }
    .tools li { grid-template-columns: auto 1fr; }
    .tools li select, .tools li .always { grid-column: 2; justify-self: start; }
  }
  @media (prefers-reduced-motion: reduce) {
    .savebar, .led.wait { animation: none; }
    .switch .knob { transition: none; }
  }
</style>
