<script lang="ts">
  // Every tool: on or off, and whether SPA asks before using it. Each row answers that one
  // question; the risk level is a tag, changed only under "Edit risk levels". The old rows had
  // two switches and a coloured risk menu each, and were hard to read (2026-12-05).
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import { MODE_TEXT } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  let query = $state("");
  let editRisk = $state(false);

  const RISKS: [string, string][] = [
    ["read_only", "Only reads"], ["reversible", "Changes things"], ["sensitive", "Sensitive"],
    ["destructive", "Can't be undone"], ["unknown", "Unknown"],
  ];
  const riskName = (r: string, onApps: boolean) =>
    r === "sensitive" && onApps ? "Acts on apps" : (RISKS.find(([k]) => k === r)?.[1] ?? "Unknown");

  function setRisk(key: string, risk: string) {
    const t = store.tools.find((x) => x.spa.permission_key === key);
    if (risk === t?.spa.risk) delete s.risk_overrides[key];
    else s.risk_overrides[key] = risk;
    if (risk === "destructive" || risk === "read_only") setAlways(key, false);
  }
  function toggleTool(name: string, on: boolean) {
    s.disabled_tools = on ? s.disabled_tools.filter((n: string) => n !== name) : [...s.disabled_tools, name];
  }
  function setAlways(key: string, on: boolean) {
    const rest = s.always_allow.filter((n: string) => n !== key);
    s.always_allow = on ? [...rest, key] : rest;
  }

  // What SPA does before using the tool, from the same rules as the core's policy
  // (policy/engine.py may_always_allow): only "ask" rows have a choice.
  type Asks = "never" | "every" | "task" | "ask";
  function asks(t: any, risk: string): Asks {
    if (risk === "read_only") return "never";
    if (risk === "destructive" || t.spa.always_ask || t.spa.side_effects.includes("money")) return "every";
    if (t.spa.side_effects.includes("computer")) return "task";
    return "ask";
  }
  const FIXED: Record<Exclude<Asks, "ask">, [string, string]> = {
    never: ["Never asks", "It only reads, so it runs on its own."],
    every: ["Asks every time", "It can't be undone or can run code, so it always asks."],
    task: ["Asks, or once per task", "Clicks and typing in apps can be allowed for one task at most."],
  };

  const pretty = (name: string) => name.replace(/^[^_]+__/, "").replaceAll("_", " ");
  const groups = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const out = new Map<string, any[]>();
    for (const t of store.tools) {
      if (q && !`${pretty(t.name)} ${t.description}`.toLowerCase().includes(q)) continue;
      const key = t.spa.source === "builtin" ? "Built in" : t.spa.source === "computer" ? "Computer use" : `MCP · ${t.spa.source}`;
      out.set(key, [...(out.get(key) ?? []), t]);
    }
    return [...out.entries()];
  });
  const total = (list: any[]) => `${list.filter((t) => !s.disabled_tools.includes(t.name)).length} of ${list.length} on`;
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Approvals</b>
      <small>
        {s.approval_mode === "auto"
          ? `Auto: ${MODE_TEXT.auto} The choices below apply in Manual mode.`
          : "Manual: SPA asks before anything risky, as each tool below says. Changes inside your allowed folders never ask."}
      </small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Approvals">
      <button role="radio" aria-checked={s.approval_mode === "manual"} class:on={s.approval_mode === "manual"} onclick={() => (s.approval_mode = "manual")}>Manual</button>
      <button role="radio" aria-checked={s.approval_mode === "auto"} class:on={s.approval_mode === "auto"} onclick={() => (s.approval_mode = "auto")}>Auto</button>
    </div>
  </div>
</section>

<div class="bar">
  <label class="search">
    <Icon name="search" size={11} />
    <input type="search" placeholder="Find a tool" aria-label="Find a tool" bind:value={query} />
  </label>
  <div class="inline adv">
    <Switch on={editRisk} set={(v) => (editRisk = v)} label="Edit risk levels" />
    <span>Edit risk levels</span>
  </div>
</div>

{#each groups as [name, list]}
  <section class="panel flush">
    <h2 class="pad">{name}<span class="count">{total(list)}</span></h2>
    <ul class="tools">
      {#each list as t (t.name)}
        {@const risk = s.risk_overrides[t.spa.permission_key] ?? t.spa.risk}
        {@const on = !s.disabled_tools.includes(t.name)}
        {@const onApps = t.spa.side_effects.includes("computer")}
        {@const how = asks(t, risk)}
        <li class:off={!on}>
          <Switch {on} set={(v) => toggleTool(t.name, v)} label={`Use ${pretty(t.name)}`} />
          <div class="tinfo">
            <b>{pretty(t.name)} <span class="tag r-{risk}">{riskName(risk, onApps)}</span></b>
            <small>{t.description}</small>
            {#if editRisk}
              <label class="riskedit">Risk
                <select value={risk} onchange={(e) => setRisk(t.spa.permission_key, e.currentTarget.value)} aria-label="Risk of {pretty(t.name)}">
                  {#each RISKS as [r]}<option value={r}>{riskName(r, onApps)}</option>{/each}
                </select>
              </label>
            {/if}
          </div>
          {#if how === "ask"}
            {@const free = s.always_allow.includes(t.spa.permission_key)}
            <div class="asks">
              <div class="seg small" role="radiogroup" aria-label="Before using {pretty(t.name)}">
                <button role="radio" aria-checked={!free} class:on={!free} onclick={() => setAlways(t.spa.permission_key, false)} disabled={!on}>Ask first</button>
                <button role="radio" aria-checked={free} class:on={free} onclick={() => setAlways(t.spa.permission_key, true)} disabled={!on}>Don't ask</button>
              </div>
              {#if risk === "reversible"}<small>for files outside allowed folders</small>{/if}
            </div>
          {:else}
            <p class="fixed" title={FIXED[how][1]}>{FIXED[how][0]}</p>
          {/if}
        </li>
      {/each}
    </ul>
  </section>
{:else}
  <section class="panel empty">No tool matches “{query}”.</section>
{/each}

<style>
  .bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .search { flex-direction: row !important; align-items: center; gap: 8px !important; flex: 1; max-width: 320px; padding-left: 10px; border: 2px solid var(--line); background: #fff; color: var(--muted); }
  .search:focus-within { border-color: var(--navy); }
  .search input { flex: 1; border: 0; padding-left: 0; background: transparent; }
  .search input:focus-visible { outline: none; }
  .adv span { color: var(--ink); }
  h2 .count { margin-left: auto; font-size: 12px; font-weight: 600; color: var(--muted); font-variant-numeric: tabular-nums; }
  .tools { list-style: none; margin: 0; padding: 0; }
  .tools li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 14px; align-items: center; padding: 12px 18px; border-top: 2px solid var(--cream); }
  .tools li:first-child { border-top: 0; }
  .tools li.off .tinfo { opacity: 0.55; }
  .tinfo { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .tinfo b { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; text-transform: capitalize; }
  .tinfo small { color: var(--muted); font-size: 12px; line-height: 1.4; }
  .tag { font-size: 10.5px; font-weight: 700; text-transform: none; padding: 1px 6px; color: #fff; }
  .r-read_only { background: var(--ok); }
  .r-reversible { background: var(--rev); }
  .r-sensitive { background: var(--sens); }
  .r-destructive { background: var(--dest); }
  .r-unknown { background: var(--unk); }
  .riskedit { flex-direction: row !important; align-items: center; gap: 8px !important; margin-top: 4px; font-size: 12px !important; }
  .riskedit select { font-size: 12px; padding: 3px 6px; min-height: 28px !important; }
  .asks { display: flex; flex-direction: column; align-items: center; gap: 4px; }
  .asks button { min-width: 74px; }
  .asks small { font-size: 11px; color: var(--muted); }
  .fixed { margin: 0; font-size: 12px; font-weight: 600; color: var(--muted); white-space: nowrap; min-width: 152px; text-align: center; }
  @container page (max-width: 600px) {
    .tools li { grid-template-columns: auto minmax(0, 1fr); row-gap: 8px; }
    .tools li .asks, .tools li .fixed { grid-column: 2; justify-self: start; align-items: flex-start; text-align: left; min-width: 0; }
  }
</style>
