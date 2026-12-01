<script lang="ts">
  // Settings: only the user changes these, here (ADR-0012 §7). Saved by the core.
  import { onMount } from "svelte";
  import { core } from "./lib/core.svelte";

  type Tab = "model" | "folders" | "tools" | "mcp" | "memory" | "activity" | "about";
  const TABS: [Tab, string][] = [
    ["model", "Model"], ["folders", "Allowed folders"], ["tools", "Tools & permissions"],
    ["mcp", "MCP servers"], ["memory", "Memory"], ["activity", "Activity log"], ["about", "About"],
  ];
  const PRESETS = [
    { alias: "qwen3.5-4b", file: "Qwen3.5-4B-Q4_K_M.gguf", tier: "T2 · best at tasks" },
    { alias: "gemma-4-e4b", file: "gemma-4-E4B-it-Q4_0.gguf", tier: "T2 · most careful" },
    { alias: "qwen3.5-2b", file: "Qwen3.5-2B-Q4_K_M.gguf", tier: "T1 · light, CPU" },
    { alias: "gemma-4-e2b", file: "gemma-4-E2B-it-Q4_0.gguf", tier: "T1 · light, CPU" },
    { alias: "qwen3.5-9b", file: "Qwen3.5-9B-Q4_K_M.gguf", tier: "T3 · large GPU" },
  ];
  const RISKS = ["read_only", "reversible", "sensitive", "destructive", "unknown"];

  let tab = $state<Tab>("model");
  let s = $state<any>(null);
  let tools = $state<any[]>([]);
  let notes = $state<any[]>([]);
  let audit = $state<any[]>([]);
  let saved = $state("");
  let newFolder = $state("");
  let core_state = $state<any>(null);

  onMount(() => {
    core.start();
    const off = core.onEvent((m) => {
      if (m === "mcp.connected" || m === "settings.changed") loadTools();
    });
    return off;
  });

  $effect(() => {
    if (core.connected && !s) load();
  });

  async function load() {
    s = await core.request("settings.get");
    core_state = await core.request("state.get");
    await loadTools();
  }
  async function loadTools() {
    tools = (await core.request("tools.list")).tools;
  }
  async function save() {
    try {
      s = await core.request("settings.set", { settings: $state.snapshot(s) });
      saved = "Saved";
      await loadTools();
    } catch (e) {
      saved = String((e as Error).message);
    }
    setTimeout(() => (saved = ""), 2500);
  }

  function preset(p: (typeof PRESETS)[number]) {
    s.model.alias = p.alias;
    const dir = s.model.gguf_path.replace(/[\\/][^\\/]*$/, "");
    if (dir) s.model.gguf_path = `${dir}\\${p.file}`;
    s.model.gpu_layers = p.tier.startsWith("T1") ? 0 : 99;
    s.model.threads = p.tier.startsWith("T1") ? 4 : null;
  }

  function setRisk(name: string, risk: string) {
    const t = tools.find((x) => x.name === name);
    if (risk === t?.spa.risk) delete s.risk_overrides[name];
    else s.risk_overrides[name] = risk;
  }
  function toggleTool(name: string, on: boolean) {
    s.disabled_tools = on ? s.disabled_tools.filter((n: string) => n !== name) : [...s.disabled_tools, name];
  }
  function toggleAlways(name: string, on: boolean) {
    s.always_allow = on ? [...s.always_allow, name] : s.always_allow.filter((n: string) => n !== name);
  }

  $effect(() => {
    if (!core.connected) return;
    if (tab === "memory") core.request("memory.list").then((r) => (notes = r.notes));
    if (tab === "activity") core.request("audit.tail", { n: 200 }).then((r) => (audit = r.entries.reverse()));
  });
</script>

<div class="settings">
  <nav>
    <div class="brand">SPA</div>
    {#each TABS as [id, label]}
      <button class:active={tab === id} onclick={() => (tab = id)}>{label}</button>
    {/each}
    <div class="grow"></div>
    <div class="conn">{core.connected ? `Core connected · ${core.model.state}` : "Connecting to the core…"}</div>
  </nav>

  <section>
    {#if !s}
      <p class="muted">{core.error || "Loading…"}</p>
    {:else if tab === "model"}
      <h2>Model</h2>
      <p class="muted">Runs locally with llama.cpp. Nothing is sent off this computer.</p>
      <div class="presets">
        {#each PRESETS as p}
          <button class:active={s.model.alias === p.alias} onclick={() => preset(p)}>
            <b>{p.alias}</b><small>{p.tier}</small>
          </button>
        {/each}
      </div>
      <label>Model file (.gguf)<input bind:value={s.model.gguf_path} placeholder="D:\models\Qwen3.5-4B-Q4_K_M.gguf" /></label>
      <label>llama-server program<input bind:value={s.model.llama_server} placeholder="C:\llama.cpp\llama-server.exe" /></label>
      <div class="row">
        <label>Alias<input bind:value={s.model.alias} /></label>
        <label>GPU layers (0 = CPU only)<input type="number" bind:value={s.model.gpu_layers} /></label>
        <label>Context<input type="number" bind:value={s.model.context} /></label>
        <label>Max tokens per turn<input type="number" bind:value={s.model.max_tokens} /></label>
      </div>
      <label class="check"><input type="checkbox" bind:checked={s.model.reasoning} /> Reasoning (slower, sometimes better)</label>
      <label>Max steps per task<input type="number" bind:value={s.max_steps} /></label>
      <p class="muted">Status: {core.model.state} {core.model.detail ? `· ${core.model.detail}` : ""}</p>
    {:else if tab === "folders"}
      <h2>Allowed folders</h2>
      <p class="muted">SPA may create, move and write files here without asking. Anywhere else it asks first. Deleting or overwriting always asks. System folders are always off-limits.</p>
      <ul class="list">
        {#each s.allowed_folders as f, i}
          <li><code>{f}</code><button onclick={() => s.allowed_folders.splice(i, 1)}>Remove</button></li>
        {/each}
      </ul>
      <div class="row">
        <input bind:value={newFolder} placeholder="C:\Users\you\Documents\SPA" />
        <button onclick={() => { if (newFolder.trim()) { s.allowed_folders.push(newFolder.trim()); newFolder = ""; } }}>Add</button>
      </div>
    {:else if tab === "tools"}
      <h2>Tools &amp; permissions</h2>
      <p class="muted">Read-only tools run automatically. Others ask according to their risk. “Always allow” is never available for actions that cannot be undone.</p>
      <table>
        <thead><tr><th>On</th><th>Tool</th><th>Source</th><th>Risk</th><th>Always allow</th></tr></thead>
        <tbody>
          {#each tools as t (t.name)}
            {@const risk = s.risk_overrides[t.name] ?? t.spa.risk}
            <tr>
              <td><input type="checkbox" checked={!s.disabled_tools.includes(t.name)} onchange={(e) => toggleTool(t.name, e.currentTarget.checked)} /></td>
              <td><b>{t.name}</b><br /><small class="muted">{t.description}</small></td>
              <td>{t.spa.source}</td>
              <td>
                <select value={risk} onchange={(e) => setRisk(t.name, e.currentTarget.value)}>
                  {#each RISKS as r}<option value={r}>{r}</option>{/each}
                </select>
              </td>
              <td>
                {#if risk !== "read_only" && risk !== "destructive"}
                  <input type="checkbox" checked={s.always_allow.includes(t.name)} onchange={(e) => toggleAlways(t.name, e.currentTarget.checked)} />
                {:else}<small class="muted">—</small>{/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else if tab === "mcp"}
      <h2>MCP servers</h2>
      <p class="muted">Their tools start with “unknown risk”, so SPA asks before each use until you set a risk under Tools. Their descriptions are never trusted to grant anything.</p>
      {#each s.mcp_servers as m, i}
        <div class="card">
          <div class="row">
            <label>Name<input bind:value={m.name} /></label>
            <label class="check"><input type="checkbox" bind:checked={m.enabled} /> Enabled</label>
            <button onclick={() => s.mcp_servers.splice(i, 1)}>Remove</button>
          </div>
          <label>Command (stdio)<input bind:value={m.command} placeholder="npx" /></label>
          <label>Arguments (one per line)
            <textarea rows="2" value={m.args.join("\n")} oninput={(e) => (m.args = e.currentTarget.value.split("\n").filter(Boolean))}></textarea></label>
          <label>…or URL (streamable HTTP)<input bind:value={m.url} placeholder="http://127.0.0.1:3000/mcp" /></label>
          <small class="muted">{core_state?.mcp?.[m.name]?.state ?? ""} {core_state?.mcp?.[m.name]?.detail ?? ""}</small>
        </div>
      {/each}
      <button onclick={() => s.mcp_servers.push({ name: `server${s.mcp_servers.length + 1}`, command: "", args: [], url: "", enabled: true })}>Add server</button>
    {:else if tab === "memory"}
      <h2>Memory</h2>
      <p class="muted">Notes SPA saved because you asked it to remember something. Stored only on this computer. Secrets are never stored.</p>
      <ul class="list">
        {#each notes as n (n.id)}
          <li><span>{n.text}</span><small class="muted">{n.created}</small>
            <button onclick={async () => { await core.request("memory.delete", { id: n.id }); notes = notes.filter((x) => x.id !== n.id); }}>Delete</button></li>
        {:else}<li class="muted">Nothing remembered yet.</li>{/each}
      </ul>
    {:else if tab === "activity"}
      <h2>Activity log</h2>
      <p class="muted">Every action, check and approval, newest first. Stored in <code>{core_state?.data_dir}\audit.jsonl</code>.</p>
      <div class="audit">
        {#each audit as e}
          <div class="entry"><span class="muted">{e.time}</span> <b>{e.kind}</b>
            {#if e.tool} · {e.tool}{/if}{#if e.decision} · {e.decision}{/if}{#if e.answer} · {e.answer}{/if}
            {#if e.text}<div>{e.text}</div>{/if}{#if e.reason}<div class="muted">{e.reason}</div>{/if}
            {#if e.result}<div class="muted mono">{String(e.result).slice(0, 200)}</div>{/if}
          </div>
        {/each}
      </div>
    {:else if tab === "about"}
      <h2>About</h2>
      <label>Your name (optional)<input bind:value={s.user_name} /></label>
      <p>SPA {core_state?.version} · first preview. Local-first, no telemetry. Data folder: <code>{core_state?.data_dir}</code></p>
      <p class="muted">Kill switch: Ctrl+Alt+Shift+K, the ■ button, or the tray menu.</p>
      <button onclick={() => core.request("chat.clear")}>Forget this conversation</button>
    {/if}
  </section>

  {#if s && tab !== "memory" && tab !== "activity"}
    <footer><span>{saved}</span><button class="primary" onclick={save}>Save</button></footer>
  {/if}
</div>

<style>
  .settings { display: grid; grid-template-columns: 190px 1fr; grid-template-rows: 1fr auto; height: 100vh; background: var(--paper); }
  nav { grid-row: 1 / 3; background: var(--navy); color: var(--cream); display: flex; flex-direction: column; padding: 12px 8px; gap: 2px; }
  .brand { font-weight: bold; font-size: 18px; padding: 4px 8px 12px; color: var(--gold); letter-spacing: 2px; }
  nav button { background: none; border: none; color: var(--cream); text-align: left; padding: 8px; border-radius: 4px; cursor: pointer; }
  nav button.active { background: rgba(244, 236, 216, 0.15); color: var(--gold); }
  .grow { flex: 1; }
  .conn { font-size: 11px; opacity: 0.7; padding: 8px; }
  section { padding: 18px 24px; overflow-y: auto; }
  h2 { margin: 0 0 4px; color: var(--navy); }
  .muted { color: var(--muted); }
  .mono { font-family: ui-monospace, Consolas, monospace; font-size: 11px; }
  label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--muted); margin: 8px 0; }
  label.check { flex-direction: row; align-items: center; }
  label input, label textarea { font-size: 13px; color: var(--ink); }
  .row { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
  .row > label { flex: 1; min-width: 120px; }
  .presets { display: flex; gap: 8px; flex-wrap: wrap; margin: 10px 0; }
  .presets button { display: flex; flex-direction: column; align-items: flex-start; padding: 8px 10px; }
  .presets button.active { border-color: var(--gold); background: var(--gold-soft); }
  .presets small { color: var(--muted); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; color: var(--muted); font-weight: normal; border-bottom: 2px solid var(--line); padding: 4px; }
  td { border-bottom: 1px solid var(--line); padding: 6px 4px; vertical-align: top; }
  .list { list-style: none; padding: 0; }
  .list li { display: flex; gap: 8px; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--line); }
  .list li > :first-child { flex: 1; }
  .card { border: 1px solid var(--line); border-radius: 6px; padding: 8px 12px; margin: 8px 0; background: #fff; }
  .audit .entry { border-bottom: 1px solid var(--line); padding: 4px 0; font-size: 12px; }
  footer { display: flex; justify-content: flex-end; align-items: center; gap: 12px; padding: 10px 24px; border-top: 1px solid var(--line); }
</style>
