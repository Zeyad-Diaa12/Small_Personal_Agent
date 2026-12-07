<script lang="ts">
  // Every tool: on or off, and whether SPA asks before using it (ADR-0051).
  // Users can set Default / Ask first / Never ask on ANY tool — including computer-use (CUA)
  // and destructive tools — with a clear warning when bypassing safety prompts.
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import { MODE_TEXT } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  let query = $state("");
  let sourceFilter = $state("all");
  let editRisk = $state(false);

  type ApprovalChoice = "default" | "ask" | "never";

  const RISKS: [string, string, string][] = [
    ["read_only", "Only reads", "Runs on its own by default — never modifies anything."],
    ["reversible", "Changes things", "Free inside Allowed folders; asks elsewhere in Manual mode."],
    ["sensitive", "Sensitive", "Acts on apps, runs programs, or sends data — asks in Manual mode."],
    ["destructive", "Can't be undone", "Deletes or overwrites — asks every time by default."],
    ["unknown", "Unknown", "Unclassified external tool — asks until you set a risk."],
  ];
  const riskName = (r: string, onApps: boolean) =>
    r === "sensitive" && onApps ? "Acts on apps" : (RISKS.find(([k]) => k === r)?.[1] ?? "Unknown");
  const riskDesc = (r: string, onApps: boolean) =>
    r === "sensitive" && onApps
      ? "Clicks or types in your apps — asks once per task by default."
      : (RISKS.find(([k]) => k === r)?.[2] ?? "");

  function approvalsMap(): Record<string, string> {
    if (!s.tool_approvals || typeof s.tool_approvals !== "object") s.tool_approvals = {};
    return s.tool_approvals;
  }

  function currentApproval(key: string): ApprovalChoice {
    const v = s.tool_approvals?.[key];
    if (v === "ask" || v === "never") return v;
    if ((s.always_allow ?? []).includes(key)) return "never";
    return "default";
  }

  function setApproval(key: string, choice: ApprovalChoice) {
    const map = approvalsMap();
    if (choice === "default") {
      delete map[key];
      s.always_allow = (s.always_allow ?? []).filter((n: string) => n !== key);
    } else if (choice === "ask") {
      map[key] = "ask";
      s.always_allow = (s.always_allow ?? []).filter((n: string) => n !== key);
    } else {
      map[key] = "never";
    }
    s.tool_approvals = { ...map };
  }

  function setRisk(key: string, risk: string) {
    const t = store.tools.find((x) => x.spa.permission_key === key);
    if (risk === t?.spa.risk) delete s.risk_overrides[key];
    else s.risk_overrides[key] = risk;
    s.risk_overrides = { ...s.risk_overrides };
  }

  function toggleTool(name: string, on: boolean) {
    s.disabled_tools = on
      ? s.disabled_tools.filter((n: string) => n !== name)
      : [...s.disabled_tools, name];
  }

  function isHighRisk(t: any, risk: string): boolean {
    return (
      risk === "destructive" ||
      risk === "sensitive" ||
      risk === "unknown" ||
      Boolean(t.spa.always_ask) ||
      t.spa.side_effects.includes("computer") ||
      t.spa.side_effects.includes("money")
    );
  }

  function defaultBehavior(t: any, risk: string): string {
    if (risk === "read_only") return "Default: never asks (only reads)";
    if (t.spa.side_effects.includes("money")) return "Default: asks every time (payments)";
    if (t.spa.always_ask) return "Default: asks every time (runs code / high impact)";
    if (risk === "destructive") return "Default: asks every time (can't be undone)";
    if (t.spa.side_effects.includes("computer")) return "Default: asks once per task in Manual";
    if (risk === "reversible") return "Default: free in Allowed folders, asks elsewhere";
    return "Default: asks in Manual, runs in Auto";
  }

  function warningForNeverAsk(t: any, risk: string): string | null {
    if (risk === "read_only") return null;
    if (t.spa.side_effects.includes("money"))
      return "Your risk: payments will run without asking. Protected paths, taint checks & Kill Switch stay active.";
    if (t.spa.always_ask)
      return "Your risk: this can run programs or code without asking. Protected paths, taint checks & Kill Switch stay active.";
    if (risk === "destructive")
      return "Your risk: deletes/overwrites will run without asking (Recycle Bin & Undo still help where supported).";
    if (t.spa.side_effects.includes("computer"))
      return "Your risk: SPA will click/type in apps without asking. Taint checks, Activity log & Kill Switch stay active.";
    if (risk === "sensitive" || risk === "unknown")
      return "Your risk: this tool will run without asking. Protected paths, taint checks & Activity log stay active.";
    return null;
  }

  const pretty = (name: string) => name.replace(/^[^_]+__/, "").replaceAll("_", " ");
  const groupLabel = (src: string) =>
    src === "builtin" ? "Built in" : src === "computer" ? "Computer use (CUA)" : `MCP · ${src}`;
  const groupIcon = (src: string) =>
    src === "builtin" ? "tools" : src === "computer" ? "monitor" : "plug";

  const sources = $derived.by(() => {
    const seen = new Set<string>();
    for (const t of store.tools) seen.add(t.spa.source);
    return [...seen];
  });

  const riskyNeverCount = $derived.by(() =>
    store.tools.filter((t) => {
      const risk = s.risk_overrides[t.spa.permission_key] ?? t.spa.risk;
      return currentApproval(t.spa.permission_key) === "never" && isHighRisk(t, risk);
    }).length,
  );

  const overrideCount = $derived.by(() =>
    store.tools.filter((t) => currentApproval(t.spa.permission_key) !== "default").length,
  );

  const groups = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const out = new Map<string, { src: string; items: any[] }>();
    for (const t of store.tools) {
      if (sourceFilter === "overrides") {
        if (currentApproval(t.spa.permission_key) === "default" && !s.risk_overrides[t.spa.permission_key]) continue;
      } else if (sourceFilter !== "all" && t.spa.source !== sourceFilter) {
        continue;
      }
      if (q && !`${pretty(t.name)} ${t.description} ${groupLabel(t.spa.source)}`.toLowerCase().includes(q)) continue;
      const key = groupLabel(t.spa.source);
      const entry: { src: string; items: any[] } = out.get(key) ?? { src: t.spa.source, items: [] };
      entry.items.push(t);
      out.set(key, entry);
    }
    return [...out.entries()];
  });

  const total = (list: any[]) =>
    `${list.filter((t) => !s.disabled_tools.includes(t.name)).length} of ${list.length} on`;
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Global approval mode</b>
      <small>
        {s.approval_mode === "auto"
          ? `Auto: ${MODE_TEXT.auto} Per-tool choices set to Ask first or Never ask below still apply.`
          : "Manual: SPA asks before risky tools according to each tool's default below. You can override any tool individually."}
      </small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Global approval mode">
      <button type="button" role="radio" aria-checked={s.approval_mode === "manual"} class:on={s.approval_mode === "manual"} onclick={() => (s.approval_mode = "manual")}>Manual</button>
      <button type="button" role="radio" aria-checked={s.approval_mode === "auto"} class:on={s.approval_mode === "auto"} onclick={() => (s.approval_mode = "auto")}>Auto</button>
    </div>
  </div>
</section>

{#if riskyNeverCount > 0}
  <div class="risk-banner" role="note">
    <Icon name="warn" size={16} />
    <div>
      <b>{riskyNeverCount} higher-risk {riskyNeverCount === 1 ? "tool is" : "tools are"} set to Never ask</b>
      <p>SPA will run {riskyNeverCount === 1 ? "it" : "them"} without asking, so the risk is on you. Protected system folders, credential files, prompt-injection taint guards, the Activity log, and the Kill Switch (<code>Ctrl+Alt+Shift+K</code>) stay active.</p>
    </div>
  </div>
{/if}

<div class="controls">
  <div class="bar">
    <label class="search">
      <Icon name="search" size={11} />
      <input type="search" placeholder="Find a tool by name or description" aria-label="Find a tool" bind:value={query} />
    </label>
    <div class="adv-card">
      <Switch on={editRisk} set={(v) => (editRisk = v)} label="Customize risk labels" />
      <div class="adv-text">
        <b>Customize risk labels</b>
        <small>Shows a risk dropdown on each tool to change its default category</small>
      </div>
    </div>
  </div>

  {#if sources.length > 1 || overrideCount > 0}
    <div class="filters" role="group" aria-label="Filter tools by source">
      <button type="button" class="pill" class:on={sourceFilter === "all"} onclick={() => (sourceFilter = "all")}>All ({store.tools.length})</button>
      {#each sources as src}
        <button type="button" class="pill" class:on={sourceFilter === src} onclick={() => (sourceFilter = src)}>
          <Icon name={groupIcon(src)} size={11} /> {groupLabel(src)}
        </button>
      {/each}
      {#if overrideCount > 0}
        <button type="button" class="pill custom" class:on={sourceFilter === "overrides"} onclick={() => (sourceFilter = "overrides")}>
          Custom ({overrideCount})
        </button>
      {/if}
    </div>
  {/if}

  {#if editRisk}
    <div class="risk-guide" role="note">
      <div class="guide-head"><Icon name="info" size={13} /> <b>What risk labels control</b></div>
      <p>A tool's risk label decides how it behaves on <b>Default</b> (and its approval card colour). To directly force a tool to ask or skip asking regardless of risk, use the <b>Default / Ask first / Never ask</b> buttons on the right.</p>
      <ul class="legend">
        {#each RISKS as [key, label, desc]}
          <li><span class="tag r-{key}">{label}</span><span>{desc}</span></li>
        {/each}
      </ul>
    </div>
  {/if}
</div>

{#each groups as [name, group]}
  <section class="panel flush">
    <h2 class="pad">
      <Icon name={groupIcon(group.src)} size={14} />
      {name}
      <span class="count">{total(group.items)}</span>
    </h2>
    <ul class="tools">
      {#each group.items as t (t.name)}
        {@const risk = s.risk_overrides[t.spa.permission_key] ?? t.spa.risk}
        {@const riskChanged = Boolean(s.risk_overrides[t.spa.permission_key])}
        {@const on = !s.disabled_tools.includes(t.name)}
        {@const onApps = t.spa.side_effects.includes("computer")}
        {@const choice = currentApproval(t.spa.permission_key)}
        {@const warn = choice === "never" ? warningForNeverAsk(t, risk) : null}
        <li class:off={!on} class:warned={Boolean(warn)}>
          <Switch {on} set={(v) => toggleTool(t.name, v)} label={`Use ${pretty(t.name)}`} />
          <div class="tinfo">
            <b>
              {pretty(t.name)}
              <span class="tag r-{risk}" title={riskDesc(risk, onApps)}>{riskName(risk, onApps)}</span>
              {#if choice === "never" && isHighRisk(t, risk)}
                <span class="override-badge danger">Never asks</span>
              {:else if choice === "ask"}
                <span class="override-badge">Always asks</span>
              {/if}
            </b>
            <small>{t.description}</small>
            {#if editRisk}
              <div class="riskedit">
                <label>
                  <span>Risk label</span>
                  <select value={risk} onchange={(e) => setRisk(t.spa.permission_key, e.currentTarget.value)} aria-label="Risk label of {pretty(t.name)}">
                    {#each RISKS as [r]}
                      <option value={r}>{riskName(r, onApps)} — {riskDesc(r, onApps)}</option>
                    {/each}
                  </select>
                </label>
                {#if riskChanged}
                  <button type="button" class="ghost reset-risk" onclick={() => setRisk(t.spa.permission_key, t.spa.risk)}>Reset</button>
                {/if}
              </div>
            {/if}
            {#if warn}
              <p class="row-warn" role="note"><Icon name="warn" size={12} /><span>{warn}</span></p>
            {/if}
          </div>
          <div class="asks">
            <div class="seg small" role="radiogroup" aria-label="Approval for {pretty(t.name)}">
              <button type="button" role="radio" aria-checked={choice === "default"} class:on={choice === "default"} onclick={() => setApproval(t.spa.permission_key, "default")} disabled={!on}>Default</button>
              <button type="button" role="radio" aria-checked={choice === "ask"} class:on={choice === "ask"} onclick={() => setApproval(t.spa.permission_key, "ask")} disabled={!on}>Ask first</button>
              <button type="button" role="radio" aria-checked={choice === "never"} class:on={choice === "never"} class:risky={choice === "never" && isHighRisk(t, risk)} onclick={() => setApproval(t.spa.permission_key, "never")} disabled={!on}>Never ask</button>
            </div>
            <small class="hint">
              {#if choice === "default"}
                {defaultBehavior(t, risk)}
              {:else if choice === "ask"}
                Asks every time, even in Auto mode
              {:else}
                Runs without asking
              {/if}
            </small>
          </div>
        </li>
      {/each}
    </ul>
  </section>
{:else}
  <section class="panel empty">
    {store.tools.length === 0 ? "Tools appear here once SPA's core has started." : query.trim() ? `No tool matches “${query.trim()}”.` : "No tools in this filter."}
  </section>
{/each}

<style>
  .controls { display: flex; flex-direction: column; gap: 10px; }
  .bar { display: flex; align-items: stretch; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .search { flex-direction: row !important; align-items: center; gap: 8px !important; flex: 1; min-width: 220px; max-width: 360px; padding-left: 10px; border: 2px solid var(--line); background: var(--surface-raised); color: var(--muted); transition: border-color 120ms ease-out; }
  .search:hover { border-color: var(--line-strong); }
  .search:focus-within { border-color: var(--navy); box-shadow: 0 0 0 2px var(--gold); }
  .search input { flex: 1; border: 0; padding-left: 0; background: transparent; box-shadow: none; }
  .search input:focus { box-shadow: none; }
  .search input:focus-visible { outline: none; }

  .adv-card {
    display: flex; align-items: center; gap: 10px; padding: 6px 12px;
    background: var(--surface-raised); border: 2px solid var(--line);
  }
  .adv-text { display: flex; flex-direction: column; gap: 1px; }
  .adv-text b { font-size: 12.5px; color: var(--navy); line-height: 1.25; }
  .adv-text small { font-size: 11px; color: var(--muted); line-height: 1.3; }

  .filters { display: flex; flex-wrap: wrap; gap: 6px; }
  .pill {
    display: inline-flex; align-items: center; gap: 5px; min-height: 28px; padding: 3px 10px;
    font-size: 12px; font-weight: 700; color: var(--navy); background: var(--surface-raised);
    border: 2px solid var(--line); box-shadow: none;
  }
  .pill:hover:not(:disabled) { border-color: var(--navy); background: var(--surface); box-shadow: none; }
  .pill.on { background: var(--navy); border-color: var(--navy); color: #fff; }
  .pill.custom:not(.on) { border-color: var(--gold); background: var(--warn-soft); color: var(--warn-ink); }

  .risk-banner {
    display: flex; align-items: flex-start; gap: 10px; padding: 11px 14px;
    background: var(--warn-soft); border: 2px solid var(--gold);
    box-shadow: var(--shadow-sm); color: var(--navy);
  }
  .risk-banner :global(svg) { color: var(--dest); margin-top: 2px; }
  .risk-banner b { display: block; font-size: 13px; color: var(--dest-ink); }
  .risk-banner p { margin: 3px 0 0; font-size: 12px; line-height: 1.45; color: var(--ink); }

  .risk-guide {
    padding: 12px 14px; background: var(--surface); border: 2px solid var(--line-strong);
    display: flex; flex-direction: column; gap: 8px;
  }
  .guide-head { display: flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--navy); }
  .risk-guide p { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.45; }
  .legend { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 6px 14px; }
  .legend li { display: flex; align-items: baseline; gap: 7px; font-size: 11.5px; color: var(--ink); line-height: 1.35; }
  .legend .tag { flex: none; }

  h2 .count { margin-left: auto; font-size: 11.5px; font-weight: 700; color: var(--muted); padding: 1px 7px; background: var(--cream); font-variant-numeric: tabular-nums; }
  .tools { list-style: none; margin: 0; padding: 0; }
  .tools li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 14px; align-items: center; padding: 12px 18px; border-top: 2px solid var(--cream); transition: background-color 110ms ease-out; }
  .tools li:hover { background: rgba(244, 236, 216, 0.36); }
  .tools li.warned { background: rgba(251, 241, 214, 0.42); }
  .tools li.warned:hover { background: rgba(251, 241, 214, 0.65); }
  .tools li:first-child { border-top: 0; }
  .tools li.off .tinfo { opacity: 0.55; }

  .tinfo { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .tinfo b { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; font-size: 13px; text-transform: capitalize; }
  .tinfo small { color: var(--muted); font-size: 12px; line-height: 1.4; }
  .tag { font-size: 10.5px; font-weight: 700; text-transform: none; padding: 1px 6px; color: #fff; }
  .r-read_only { background: var(--ok); }
  .r-reversible { background: var(--rev); }
  .r-sensitive { background: var(--sens); }
  .r-destructive { background: var(--dest); }
  .r-unknown { background: var(--unk); }

  .override-badge {
    font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em;
    padding: 1px 6px; background: var(--cream); color: var(--navy); border: 1px solid var(--line-strong);
  }
  .override-badge.danger { background: var(--dest-soft); color: var(--dest-ink); border-color: var(--dest); }

  .riskedit { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
  .riskedit label { flex-direction: row !important; align-items: center; gap: 7px !important; font-size: 12px !important; max-width: 100%; }
  .riskedit select { font-size: 12px; padding: 3px 28px 3px 8px; min-height: 28px !important; max-width: 360px; }
  .reset-risk { padding: 3px 8px; min-height: 28px; font-size: 11.5px; }

  .row-warn {
    display: flex; align-items: flex-start; gap: 6px; margin: 4px 0 0; padding: 6px 8px;
    font-size: 11.5px; line-height: 1.4; color: var(--dest-ink);
    background: var(--dest-soft); border: 1px solid var(--dest);
  }
  .row-warn :global(svg) { flex: none; margin-top: 1px; color: var(--dest); }

  .asks { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
  .asks button { min-width: 68px; padding: 4px 8px; }
  .asks button.on.risky { background: var(--dest); color: #fff; }
  .asks .hint { font-size: 11px; color: var(--muted); text-align: right; max-width: 240px; line-height: 1.3; }

  @container page (max-width: 680px) {
    .tools li { grid-template-columns: auto minmax(0, 1fr); row-gap: 9px; }
    .tools li .asks { grid-column: 2; justify-self: start; align-items: flex-start; }
    .asks .hint { text-align: left; }
  }
</style>
