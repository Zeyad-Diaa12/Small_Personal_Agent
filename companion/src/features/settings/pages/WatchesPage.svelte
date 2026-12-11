<script lang="ts">
  // Watches & Proactivity settings (ADR-0060, ADR-0061):
  // Global proactivity ceiling, Quiet Hours, Pause/Resume all, Active Watches list + Test Watch
  // dry-run, Create Watch form, and proven Reflexes overview.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { ProactivityLevel, ReflexItem, WatchItem } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  const LEVELS: [ProactivityLevel, string, string][] = [
    ["off", "Off", "No background watches run."],
    ["notice", "Notice", "Logs findings quietly to your Inbox with zero pop-ups."],
    ["suggest", "Suggest", "Shows a non-stealing notice card above the companion when something matters."],
    ["act", "Act", "Can run pre-approved safe actions inside the watch firewall (no deletes, payments, sends, or code)."],
  ];

  let watches = $state<WatchItem[]>([]);
  let reflexes = $state<ReflexItem[]>([]);
  let paused = $state(false);
  let loading = $state(false);
  let error = $state("");
  let testOutput = $state<Record<string, { ok: boolean; text: string }>>({});
  let testingId = $state("");

  // Create Watch form
  let newName = $state("");
  let newKind = $state<"folder" | "page" | "time" | "mcp">("folder");
  let newTarget = $state("");
  let newCondition = $state("");
  let newLevel = $state<"notice" | "suggest">("notice");
  let newInterval = $state(300);
  let creating = $state(false);

  function formatTarget(raw: string | Record<string, unknown> | undefined): string {
    if (!raw) return "";
    if (typeof raw === "string") return raw;
    for (const k of ["path", "url", "at", "tool", "event", "value"]) {
      if (raw[k]) return String(raw[k]);
    }
    return JSON.stringify(raw);
  }

  async function toggleReflex(r: ReflexItem, on: boolean): Promise<void> {
    error = "";
    try {
      await core.setReflexEnabled(r.skill, on);
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  const proactivity = $derived<ProactivityLevel>(
    (["off", "notice", "suggest", "act"].includes(s.proactivity_level)
      ? s.proactivity_level
      : "notice") as ProactivityLevel,
  );
  const quietOn = $derived(Boolean(s.quiet_hours_enabled));
  let quietStart = $state("22:00");
  let quietEnd = $state("08:00");

  $effect(() => {
    if (typeof s.quiet_hours_start === "string" && s.quiet_hours_start) quietStart = s.quiet_hours_start;
    if (typeof s.quiet_hours_end === "string" && s.quiet_hours_end) quietEnd = s.quiet_hours_end;
  });

  async function load(): Promise<void> {
    if (!core.connected) return;
    loading = true;
    error = "";
    try {
      const res = await core.listWatches();
      watches = res.watches ?? [];
      paused = Boolean(res.paused);
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
    try {
      const r = await core.listReflexes();
      reflexes = r.reflexes ?? [];
    } catch {
      reflexes = [];
    }
    loading = false;
  }

  $effect(() => {
    if (core.connected) void load();
  });

  onMount(() =>
    core.onEvent((m) => {
      if (m === "watch.status" || m === "settings.changed") void load();
    }),
  );

  async function setProactivity(level: ProactivityLevel): Promise<void> {
    if (level === proactivity) return;
    await store.patch({ proactivity_level: level }, "Proactivity ceiling saved");
  }

  async function setQuietHours(enabled: boolean, start = quietStart, end = quietEnd): Promise<void> {
    await store.patch(
      { quiet_hours_enabled: enabled, quiet_hours_start: start, quiet_hours_end: end },
      "Quiet hours saved",
    );
  }

  async function toggleGlobalPause(): Promise<void> {
    error = "";
    try {
      await core.setWatchesPaused(!paused);
      paused = !paused;
      store.flash(paused ? "All watches paused" : "Watches resumed");
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  async function toggleWatch(w: WatchItem, enabled: boolean): Promise<void> {
    error = "";
    try {
      await core.updateWatch({ watch_id: w.id, enabled });
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  async function removeWatch(w: WatchItem): Promise<void> {
    error = "";
    try {
      await core.deleteWatch(w.id);
      watches = watches.filter((x) => x.id !== w.id);
      store.flash("Watch removed");
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  async function runTest(w: WatchItem): Promise<void> {
    testingId = w.id;
    error = "";
    try {
      const res = await core.testWatch({ watch_id: w.id });
      if (res?.ok === false) {
        testOutput = { ...testOutput, [w.id]: { ok: false, text: String(res.error || "Check failed.") } };
      } else {
        const msg =
          res?.summary ||
          res?.message ||
          (res?.matched || res?.triggered
            ? "Matched — would create a notice."
            : "Checked — nothing to report right now.");
        testOutput = { ...testOutput, [w.id]: { ok: true, text: String(msg) } };
      }
    } catch (e) {
      testOutput = { ...testOutput, [w.id]: { ok: false, text: String((e as Error).message ?? e) } };
    } finally {
      testingId = "";
    }
  }

  async function createWatch(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (!newName.trim() || !newTarget.trim() || creating) return;
    creating = true;
    error = "";
    try {
      const cond = newCondition.trim();
      const predicate =
        cond && (newKind === "page" || newKind === "mcp") ? { contains: cond } : {};
      await core.createWatch({
        name: newName.trim(),
        kind: newKind,
        target: newTarget.trim(),
        predicate,
        instruction: cond || undefined,
        level: newLevel,
        interval_s: Math.max(30, Number(newInterval) || 300),
      });
      newName = "";
      newTarget = "";
      newCondition = "";
      store.flash("Watch created");
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      creating = false;
    }
  }

  const targetPlaceholder = $derived(
    newKind === "folder"
      ? "C:\\Users\\you\\Downloads"
      : newKind === "page"
        ? "https://example.com/status"
        : newKind === "time"
          ? "09:00"
          : "server__tool",
  );
</script>

<section class="panel">
  <div class="panel-top">
    <h2><Icon name="bell" size={14} /> Proactivity ceiling</h2>
    <button type="button" class={paused ? "primary" : "ghost"} onclick={toggleGlobalPause} disabled={!core.connected}>
      <Icon name={paused ? "play" : "pause"} size={11} />
      {paused ? "Resume all watches" : "Pause all watches"}
    </button>
  </div>
  <p class="note top">
    Watches check locally by code first — the model only wakes when a real change matches. A strict firewall prevents watch runs from deleting files, spending money, sending messages, or running code even if you set a tool to Never ask.
  </p>

  <div class="field stack">
    <div class="lbl">
      <b>Maximum proactivity level</b>
      <small>{LEVELS.find(([id]) => id === proactivity)?.[2]}</small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Global proactivity ceiling">
      {#each LEVELS as [id, label]}
        <button
          type="button"
          role="radio"
          aria-checked={proactivity === id}
          class:on={proactivity === id}
          disabled={store.saving}
          onclick={() => setProactivity(id)}
        >
          {label}
        </button>
      {/each}
    </div>
  </div>

  <div class="field">
    <div class="lbl">
      <b>Quiet hours</b>
      <small>During quiet hours, Suggest notices stay silent in your Inbox instead of popping a bubble.</small>
    </div>
    <Switch on={quietOn} set={(v) => setQuietHours(v)} label="Enable quiet hours" disabled={store.saving} />
  </div>
  {#if quietOn}
    <div class="quiet-row">
      <label>
        <span>From</span>
        <input type="time" bind:value={quietStart} onchange={() => setQuietHours(true, quietStart, quietEnd)} />
      </label>
      <label>
        <span>Until</span>
        <input type="time" bind:value={quietEnd} onchange={() => setQuietHours(true, quietStart, quietEnd)} />
      </label>
    </div>
  {/if}
</section>

<section class="panel flush">
  <div class="panel-top pad-x">
    <h2><Icon name="list" size={14} /> Active watches</h2>
    <button type="button" class="ghost" onclick={load} disabled={loading || !core.connected}>
      <Icon name="refresh" size={11} /> Refresh
    </button>
  </div>

  {#if error}
    <p class="err pad-x" role="alert">{error}</p>
  {/if}

  <ul class="wlist">
    {#each watches as w (w.id)}
      <li class:off={!w.enabled || paused}>
        <Switch on={w.enabled} set={(v) => toggleWatch(w, v)} label={`Enable ${w.name}`} />
        <div class="winfo">
          <div class="wtitle">
            <b>{w.name}</b>
            <span class="chip">{w.kind}</span>
            <span class="chip" class:ok={w.enabled && !paused && w.status !== "paused"}>
              {paused ? "Paused" : w.status || (w.enabled ? w.level : "Off")}
            </span>
          </div>
          <code class="target">{formatTarget(w.target)}</code>
          {#if w.instruction || w.condition}<small>Note: {w.instruction || w.condition}</small>{/if}
          {#if testOutput[w.id]}
            <p class="test-res" class:bad={!testOutput[w.id].ok} role="status">{testOutput[w.id].text}</p>
          {/if}
        </div>
        <div class="wacts">
          <button
            type="button"
            class="ghost sm"
            disabled={testingId !== "" || !core.connected}
            onclick={() => runTest(w)}
            title="Run a dry-run check without changing anything"
          >
            {testingId === w.id ? "Testing…" : "Test Watch"}
          </button>
          <button type="button" class="ghost sm" aria-label={`Remove ${w.name}`} onclick={() => removeWatch(w)}>
            <Icon name="trash" size={11} /> Remove
          </button>
        </div>
      </li>
    {:else}
      <li class="empty">No watches yet. Create one below to have SPA watch a folder, page, or schedule quietly.</li>
    {/each}
  </ul>
</section>

<section class="panel">
  <h2><Icon name="plus" size={14} /> Create a watch</h2>
  <form class="grid" onsubmit={createWatch}>
    <label>
      Name
      <input bind:value={newName} placeholder="Downloads invoices" required />
    </label>
    <label>
      Kind
      <select bind:value={newKind}>
        <option value="folder">Local folder</option>
        <option value="page">Web page (online)</option>
        <option value="time">Local schedule</option>
        <option value="mcp">MCP source</option>
      </select>
    </label>
    <label class="span2">
      Target <small>{newKind === "page" ? "Contacts this URL at the interval below." : "Path, schedule time, or source."}</small>
      <input bind:value={newTarget} placeholder={targetPlaceholder} required />
    </label>
    <label class="span2">
      Condition <small>optional — what counts as a match</small>
      <input bind:value={newCondition} placeholder="New PDF added or text changes" />
    </label>
    <label>
      Level
      <select bind:value={newLevel}>
        <option value="notice">Notice (Inbox only)</option>
        <option value="suggest">Suggest (Inbox + bubble)</option>
      </select>
    </label>
    <label>
      Check every <small>seconds (min 30)</small>
      <input type="number" min="30" step="30" bind:value={newInterval} />
    </label>
    <div class="span2 row-end">
      <button type="submit" class="primary" disabled={creating || !newName.trim() || !newTarget.trim() || !core.connected}>
        <Icon name="plus" size={11} /> {creating ? "Creating…" : "Create watch"}
      </button>
    </div>
  </form>
</section>

{#if reflexes.length}
  <section class="panel">
    <h2><Icon name="bolt" size={14} /> Proven reflexes</h2>
    <p class="note top">Skills with a proven track record that SPA can run fast without extra guesswork.</p>
    <ul class="rows">
      {#each reflexes as r (r.skill)}
        <li>
          <Switch
            on={Boolean(r.enabled)}
            set={(v) => toggleReflex(r, v)}
            label={`Enable ${r.skill} reflex`}
          />
          <Icon name="bolt" size={13} />
          <code>{r.skill}</code>
          {#if r.template}<small>{r.template}</small>{/if}
          {#if typeof r.runs === "number"}<span class="chip">{r.runs} runs</span>{/if}
          {#if typeof r.fallbacks === "number" && r.fallbacks > 0}
            <span class="chip warn">{r.fallbacks} fallbacks</span>
          {/if}
        </li>
      {/each}
    </ul>
  </section>
{/if}

<style>
  .pad-x {
    padding-left: 18px;
    padding-right: 18px;
  }
  .quiet-row {
    display: flex;
    gap: 14px;
    flex-wrap: wrap;
    padding: 4px 0 6px;
  }
  .quiet-row label {
    flex-direction: row;
    align-items: center;
    gap: 8px;
  }
  .wlist {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .wlist li {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: 12px;
    align-items: center;
    padding: 12px 18px;
    border-top: 2px solid var(--cream);
  }
  .wlist li:first-child {
    border-top: 0;
  }
  .wlist li.empty {
    display: block;
    color: var(--muted);
    font-size: 13px;
    padding: 16px 18px;
  }
  .winfo {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .wtitle {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .wtitle b {
    font-size: 13.5px;
    color: var(--navy);
  }
  .target {
    font-size: 11.5px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .wacts {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .sm {
    min-height: 28px !important;
    padding: 3px 9px;
    font-size: 11.5px;
  }
  .test-res {
    margin: 4px 0 0;
    padding: 5px 8px;
    font-size: 11.5px;
    background: var(--ok-soft);
    border: 1px solid var(--ok);
    color: var(--ok);
  }
  .test-res.bad {
    background: var(--dest-soft);
    border-color: var(--dest);
    color: var(--dest-ink);
  }
  .err {
    margin: 8px 0;
    color: var(--dest);
    font-size: 12.5px;
  }
  @container page (max-width: 600px) {
    .wlist li {
      grid-template-columns: auto minmax(0, 1fr);
    }
    .wacts {
      grid-column: 2;
    }
  }
</style>
