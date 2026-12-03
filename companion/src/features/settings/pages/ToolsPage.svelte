<script lang="ts">
  // Every tool, with its switch, its risk level and "always allow".
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  const RISKS: [string, string][] = [
    ["read_only", "Read-only"], ["reversible", "Reversible"], ["sensitive", "Sensitive"],
    ["destructive", "Cannot be undone"], ["unknown", "Unknown"],
  ];

  function setRisk(name: string, risk: string) {
    const t = store.tools.find((x) => x.spa.permission_key === name);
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
  // Built-in tools first, then computer use and one group per MCP server.
  const groups = $derived.by(() => {
    const out = new Map<string, any[]>();
    for (const t of store.tools) {
      const key = t.spa.source === "builtin" ? "Built in" : t.spa.source === "computer" ? "Computer use" : `MCP · ${t.spa.source}`;
      out.set(key, [...(out.get(key) ?? []), t]);
    }
    return [...out.entries()];
  });
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Approvals</b>
      <small>
        {s.approval_mode === "auto"
          ? "Auto: SPA works without asking. It still asks before running programs or commands and before payments. Once a chat has read web pages, other apps or the clipboard, it also asks before anything that can't be undone or that sends data off this computer. Protected folders stay blocked."
          : "Manual: SPA asks before anything risky, according to the rules below."}
      </small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Approvals">
      <button role="radio" aria-checked={s.approval_mode === "manual"} class:on={s.approval_mode === "manual"} onclick={() => (s.approval_mode = "manual")}>Manual</button>
      <button role="radio" aria-checked={s.approval_mode === "auto"} class:on={s.approval_mode === "auto"} onclick={() => (s.approval_mode = "auto")}>Auto</button>
    </div>
  </div>
</section>

<p class="note top">{s.approval_mode === "auto" ? "In Manual mode, these rules apply. " : ""}Read-only tools run on their own. Others ask according to their risk. “Always allow” is never offered for actions that cannot be undone, or for window actions (those can be allowed for one task).</p>
{#each groups as [name, list]}
  <section class="panel flush">
    <h2 class="pad">{name}</h2>
    <ul class="tools">
      {#each list as t (t.name)}
        {@const risk = s.risk_overrides[t.spa.permission_key] ?? t.spa.risk}
        {@const on = !s.disabled_tools.includes(t.name)}
        {@const taskOnly = t.spa.side_effects.includes("computer")}
        <li class:off={!on}>
          <Switch {on} set={(v) => toggleTool(t.name, v)} label={`Use ${t.name}`} />
          <div class="tinfo"><b>{t.name.replace(/^[^_]+__/, "").replaceAll("_", " ")}</b><small>{t.description}</small></div>
          <select class="risk r-{risk}" value={risk} onchange={(e) => setRisk(t.spa.permission_key, e.currentTarget.value)} aria-label="Risk of {t.name}">
            {#each RISKS as [r, label]}<option value={r}>{r === "sensitive" && taskOnly ? "Acts on apps" : label}</option>{/each}
          </select>
          <div class="always" title={risk === "destructive" ? "Never for actions that cannot be undone" : taskOnly ? "Window actions can be allowed for one task at most" : risk === "read_only" ? "Read-only tools never ask" : "Don't ask again"}>
            <Switch on={s.always_allow.includes(t.spa.permission_key)} set={(v) => toggleAlways(t.spa.permission_key, v)} label={`Always allow ${t.name}`} disabled={risk === "read_only" || risk === "destructive" || taskOnly} />
            <small>Always</small>
          </div>
        </li>
      {/each}
    </ul>
  </section>
{/each}

<style>
  .tools { list-style: none; margin: 0; padding: 0; }
  .tools li { display: grid; grid-template-columns: auto minmax(0, 1fr) 150px 72px; gap: 14px; align-items: center; padding: 12px 18px; border-top: 2px solid var(--cream); }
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
  @container page (max-width: 600px) {
    .tools li { grid-template-columns: auto minmax(0, 1fr) auto; row-gap: 8px; }
    .tools li .tinfo { grid-column: 2 / 4; }
    .tools li select { grid-column: 2; justify-self: start; }
    .tools li .always { grid-column: 3; flex-direction: row; gap: 6px; }
  }
</style>
