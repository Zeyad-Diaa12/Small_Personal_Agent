<script lang="ts">
  // Automations settings (ADR-0060, ADR-0061, ADR-0064):
  // Leads with New automation, global mode and quiet hours; groups pending proposals and
  // Ask-later under Needs review; keeps running, paused, held and completed rows distinct;
  // scopes list styles to direct children and puts Edit / Routine / Review in one mutually
  // exclusive full-row drawer.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type {
    AskLaterItem,
    McpReadGrant,
    McpWatchTool,
    ProactiveItem,
    ProactivityLevel,
    ReflexItem,
    RehearsalResult,
    RehearsalStep,
    RoutineStep,
    WatchItem,
  } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import AskLaterReviewCard from "../../inbox/AskLaterReviewCard.svelte";
  import WatchProposalCard from "../../inbox/WatchProposalCard.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";
  import WatchForm from "../WatchForm.svelte";
  import { describeAutomationStatus } from "../watchDraft";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const allowedFolders = $derived<string[]>(
    Array.isArray(s?.allowed_folders) ? (s.allowed_folders as string[]) : [],
  );

  const LEVELS: [ProactivityLevel, string, string][] = [
    ["off", "Off", "No background automations run."],
    ["notice", "Notice", "Logs findings quietly to your Inbox with zero pop-ups."],
    ["suggest", "Suggest", "Shows a non-stealing notice card beside the companion when something matters."],
    ["act", "Act", "Can run pre-approved safe routines inside the watch firewall (no deletes, payments, sends, or code)."],
  ];

  let watches = $state<WatchItem[]>([]);
  let reflexes = $state<ReflexItem[]>([]);
  let mcpTools = $state<McpWatchTool[]>([]);
  let mcpGrants = $state<McpReadGrant[]>([]);
  let askLater = $state<AskLaterItem[]>([]);
  let paused = $state(false);
  let loading = $state(false);
  let error = $state("");
  let createOpen = $state(false);
  let testOutput = $state<Record<string, { ok: boolean; text: string }>>({});
  let testingId = $state("");
  let revokingId = $state("");

  // One mutually exclusive full-row drawer per automation or Ask-later item.
  let openDrawer = $state<{ id: string; kind: "edit" | "routine" | "review" } | null>(null);
  let routineDest = $state("");
  let routineJson = $state("");
  let rehearsalMap = $state<
    Record<string, { revision: number; draftJson: string; result: RehearsalResult }>
  >({});
  let routineBusy = $state(false);

  const proposedWatches = $derived(watches.filter((w) => w.status === "proposed" || w.proposed));
  const configuredWatches = $derived(watches.filter((w) => w.status !== "proposed" && !w.proposed));
  const pendingAskLater = $derived(askLater.filter((q) => !q.status || q.status === "pending"));
  const needsReviewCount = $derived(proposedWatches.length + pendingAskLater.length);

  function formatTarget(raw: string | Record<string, unknown> | undefined): string {
    if (!raw) return "";
    if (typeof raw === "string") return raw;
    if (typeof raw.at === "string" && raw.at.includes("T")) {
      const d = new Date(raw.at);
      if (!Number.isNaN(d.getTime())) return d.toLocaleString();
    }
    for (const k of ["path", "url", "at", "tool", "event", "value"]) {
      if (raw[k]) return String(raw[k]);
    }
    return JSON.stringify(raw);
  }

  function proposalItemFor(w: WatchItem): ProactiveItem {
    return {
      id: w.id,
      kind: "proposal",
      title: w.name,
      text: w.instruction || w.schedule || formatTarget(w.target),
      summary: w.instruction || undefined,
      watch_id: w.id,
      watch_name: w.name,
      watch: w,
      level: w.level,
    };
  }

  function toggleDrawer(id: string, kind: "edit" | "routine" | "review", watch?: WatchItem): void {
    if (openDrawer?.id === id && openDrawer.kind === kind) {
      openDrawer = null;
      return;
    }
    if (kind === "routine" && watch) {
      routineDest = "";
      const existing = Array.isArray(watch.predicate?.routine) ? watch.predicate.routine : [];
      routineJson = existing.length ? JSON.stringify(existing, null, 2) : "[]";
    }
    openDrawer = { id, kind };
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
      const snap = await core.listAutomations();
      watches = snap.watches ?? [];
      paused = Boolean(snap.paused);
      reflexes = snap.reflexes ?? [];
      mcpGrants = snap.mcp_grants ?? [];
      askLater = snap.ask_later ?? [];
    } catch {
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
      try {
        const g = await core.listMcpReadGrants();
        mcpGrants = g.grants ?? [];
      } catch {
        mcpGrants = [];
      }
      try {
        const a = await core.listAskLater();
        askLater = a.items ?? [];
      } catch {
        askLater = [];
      }
    }
    try {
      const t = await core.request<{tools: McpWatchTool[]}>("watches.sources", {});
      mcpTools = t.tools ?? [];
    } catch {
      mcpTools = [];
    }
    loading = false;
  }

  function clearStagedRehearsal(watchId: string): void {
    if (!rehearsalMap[watchId]) return;
    const { [watchId]: _drop, ...rest } = rehearsalMap;
    rehearsalMap = rest;
  }

  function formatStepPreview(st: RehearsalStep): string {
    const p = st.preview;
    if (typeof p === "string" && p) return p;
    if (p && typeof p === "object") {
      return p.summary || p.path || "";
    }
    return "";
  }

  function stepEndpoints(st: RehearsalStep): { source?: string; destination?: string } {
    const args = st.args;
    if (!args || typeof args !== "object") return {};
    const source = typeof args.source === "string" ? args.source : typeof args.path === "string" ? args.path : undefined;
    const destination =
      typeof args.destination === "string"
        ? args.destination
        : typeof args.dest === "string"
          ? args.dest
          : undefined;
    return { source, destination };
  }

  function fillMovePreset(watchId: string): void {
    const dest = routineDest.trim().replace(/[\\/]+$/, "");
    if (!dest) return;
    const steps: RoutineStep[] = [
      { tool: "move_file", args: { source: "{path}", destination: `${dest}\\{filename}` } },
    ];
    routineJson = JSON.stringify(steps, null, 2);
    clearStagedRehearsal(watchId);
  }

  async function saveAndRehearse(w: WatchItem): Promise<void> {
    if (routineBusy) return;
    const snapshot = routineJson;
    routineBusy = true;
    error = "";
    clearStagedRehearsal(w.id);
    try {
      const parsed = JSON.parse(snapshot.trim() || "[]");
      if (!Array.isArray(parsed) || parsed.length === 0) {
        throw new Error("Routine must be a non-empty JSON array of {tool, args} steps.");
      }
      const res = await core.saveWatchRoutine(w.id, parsed as RoutineStep[], w.version);
      if (openDrawer?.id === w.id && openDrawer.kind === "routine" && routineJson === snapshot) {
        const rev = res.rehearsal.revision ?? res.watch.revision ?? w.revision ?? 1;
        rehearsalMap = {
          ...rehearsalMap,
          [w.id]: { revision: rev, draftJson: snapshot, result: res.rehearsal },
        };
      }
      store.flash("Routine saved & rehearsed");
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      routineBusy = false;
    }
  }

  async function rehearseExisting(w: WatchItem): Promise<void> {
    if (routineBusy) return;
    const snapshot = routineJson;
    routineBusy = true;
    error = "";
    clearStagedRehearsal(w.id);
    try {
      const res = await core.rehearseWatch(w.id);
      if (res?.rehearsal && openDrawer?.id === w.id && openDrawer.kind === "routine" && routineJson === snapshot) {
        const reh = res.rehearsal as RehearsalResult;
        const rev = reh.revision ?? w.revision ?? 1;
        rehearsalMap = {
          ...rehearsalMap,
          [w.id]: { revision: rev, draftJson: snapshot, result: reh },
        };
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      routineBusy = false;
    }
  }

  async function approveAct(w: WatchItem): Promise<void> {
    const staged = rehearsalMap[w.id];
    const currentRev = w.revision ?? 1;
    if (
      !staged ||
      !staged.result.approvable ||
      staged.draftJson !== routineJson ||
      staged.revision !== currentRev ||
      routineBusy
    ) {
      return;
    }
    routineBusy = true;
    error = "";
    try {
      const rev = staged.result.revision ?? staged.revision;
      await core.approveWatchAct(w.id, {
        revision: rev,
        dry_run_hash: staged.result.dry_run_hash,
      });
      clearStagedRehearsal(w.id);
      store.flash("Act routine approved");
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      routineBusy = false;
    }
  }

  async function revokeGrant(grant: McpReadGrant): Promise<void> {
    if (revokingId) return;
    revokingId = grant.id;
    error = "";
    try {
      await core.revokeMcpReadGrant(grant.id);
      store.flash("MCP read grant revoked");
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      revokingId = "";
    }
  }

  $effect(() => {
    if (core.connected) void load();
  });

  onMount(() =>
    core.onEvent((m) => {
      if (m === "watch.status" || m === "settings.changed" || m === "inbox.changed") void load();
    }),
  );

  async function setProactivity(level: ProactivityLevel): Promise<void> {
    if (level === proactivity) return;
    await store.patch({ proactivity_level: level }, "Automation mode saved");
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
      store.flash(paused ? "All automations paused" : "Automations resumed");
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  async function toggleWatch(w: WatchItem, enabled: boolean): Promise<void> {
    error = "";
    try {
      await core.updateWatch({ watch_id: w.id, enabled, expected_version: w.version });
      await load();
    } catch (e) {
      error = String((e as Error).message ?? e);
    }
  }

  async function runRecovery(w: WatchItem, action: string): Promise<void> {
    if (action === "resume_all") {
      await toggleGlobalPause();
    } else if (action === "enable_global") {
      await setProactivity("notice");
    } else if (action === "resume") {
      await toggleWatch(w, true);
    } else if (action === "reschedule" || action === "edit") {
      toggleDrawer(w.id, "edit", w);
    } else if (action === "review") {
      toggleDrawer(w.id, "review", w);
    }
  }

  let removal = $state<WatchItem | null>(null);
  async function removeWatch(w: WatchItem): Promise<void> {
    removal = null;
    error = "";
    try {
      if (w.proposed) await core.declineWatchProposal(w);
      else await core.deleteWatch(w.id, w.version);
      if (openDrawer?.id === w.id) openDrawer = null;
      watches = watches.filter((x) => x.id !== w.id);
      store.flash("Automation removed");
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

  function editDone(message: string): void {
    const id = openDrawer?.id ?? "";
    openDrawer = null;
    if (!message) return;
    if (id) {
      const { [id]: _stale, ...rest } = testOutput;
      testOutput = rest;
      clearStagedRehearsal(id);
    }
    store.flash(message);
    void load();
  }
</script>

<!-- Lead section: New automation, global mode, and quiet hours -->
<section class="panel">
  <div class="panel-top">
    <h2><Icon name="bell" size={14} /> Automations</h2>
    <div class="top-acts">
      <button
        type="button"
        class={createOpen ? "ghost" : "primary"}
        aria-expanded={createOpen}
        onclick={() => (createOpen = !createOpen)}
      >
        <Icon name={createOpen ? "close" : "plus"} size={11} />
        {createOpen ? "Close form" : "New automation"}
      </button>
      <button type="button" class={paused ? "primary" : "ghost"} onclick={toggleGlobalPause} disabled={!core.connected}>
        <Icon name={paused ? "play" : "pause"} size={11} />
        {paused ? "Resume all" : "Pause all"}
      </button>
    </div>
  </div>
  <p class="note top">
    Automations check locally by code first — the model only wakes when a real change matches. A strict firewall prevents background runs from deleting files, spending money, sending messages, or running code even if you set a tool to Never ask.
  </p>

  {#if createOpen}
    <div class="create-drawer">
      <WatchForm
        {mcpTools}
        {allowedFolders}
        oncancel={() => (createOpen = false)}
        ondone={(message) => {
          createOpen = false;
          store.flash(message);
          void load();
        }}
      />
    </div>
  {/if}

  {#if proactivity === "off"}
    <div class="callout warn" role="status">
      <span class="glyph" aria-hidden="true">!</span>
      <span>Global mode is <b>Off</b> — no background automations will check or notify until you pick Notice, Suggest, or Act.</span>
      <button type="button" class="ghost sm" disabled={store.saving} onclick={() => setProactivity("notice")}>Turn on Notice</button>
    </div>
  {:else if paused}
    <div class="callout warn" role="status">
      <span class="glyph" aria-hidden="true">!</span>
      <span>All automations are paused right now.</span>
      <button type="button" class="primary sm" disabled={!core.connected} onclick={toggleGlobalPause}>Resume all</button>
    </div>
  {/if}

  <div class="field stack">
    <div class="lbl">
      <b>Global automation mode</b>
      <small>{LEVELS.find(([id]) => id === proactivity)?.[2]}</small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Global automation mode">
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

<!-- Needs review: pending proposals (no live toggle!) and Ask-later approvals -->
{#if needsReviewCount > 0}
  <section class="panel flush review-panel">
    <div class="panel-top pad-x">
      <h2><Icon name="shield" size={14} /> Needs review ({needsReviewCount})</h2>
    </div>
    <p class="note top pad-x pad-b">
      Nothing here runs until you explicitly review and approve it.
    </p>
    <ul class="wlist">
      {#each proposedWatches as w (w.id)}
        <li class="wrow">
          <div class="wsummary">
            <span class="row-icon warn" aria-hidden="true"><Icon name="bell" size={13} /></span>
            <div class="winfo">
              <div class="wtitle">
                <b>{w.name}</b>
                <span class="chip">{w.kind}</span>
                <span class="chip warn">Proposed</span>
              </div>
              {#if w.schedule}
                <small class="schedule">{w.schedule}</small>
              {:else}
                <code class="target">{formatTarget(w.target)}</code>
              {/if}
              {#if w.instruction}<small>Note: {w.instruction}</small>{/if}
            </div>
            <div class="wacts">
              <button
                type="button"
                class="primary sm"
                aria-expanded={openDrawer?.id === w.id && openDrawer.kind === "review"}
                onclick={() => toggleDrawer(w.id, "review", w)}
              >
                {openDrawer?.id === w.id && openDrawer.kind === "review" ? "Close review" : "Review"}
              </button>
              <button type="button" class="ghost sm" aria-label={`Discard ${w.name}`} onclick={() => removeWatch(w)}>
                Discard
              </button>
            </div>
          </div>
          {#if openDrawer?.id === w.id && openDrawer.kind === "review"}
            <div class="wdrawer">
              <WatchProposalCard
                item={proposalItemFor(w)}
                onresolved={() => {
                  openDrawer = null;
                  void load();
                }}
              />
            </div>
          {/if}
        </li>
      {/each}

      {#each pendingAskLater as q (q.id)}
        <li class="wrow">
          <div class="wsummary">
            <span class="row-icon" aria-hidden="true"><Icon name="shield" size={13} /></span>
            <div class="winfo">
              <div class="wtitle">
                <b>{q.tool}</b>
                <span class="chip warn">Ask later</span>
                <span class="chip">{q.risk}</span>
              </div>
              <small>{q.preview}</small>
            </div>
            <div class="wacts">
              <button
                type="button"
                class="primary sm"
                aria-expanded={openDrawer?.id === q.id && openDrawer.kind === "review"}
                onclick={() => toggleDrawer(q.id, "review")}
              >
                {openDrawer?.id === q.id && openDrawer.kind === "review" ? "Hide review" : "Review & Run"}
              </button>
            </div>
          </div>
          {#if openDrawer?.id === q.id && openDrawer.kind === "review"}
            <div class="wdrawer">
              <AskLaterReviewCard
                item={q}
                onresolved={() => {
                  openDrawer = null;
                  void load();
                }}
              />
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  </section>
{/if}

<!-- Configured automations: distinct running / paused / held / completed states -->
<section class="panel flush">
  <div class="panel-top pad-x">
    <h2><Icon name="list" size={14} /> Your automations</h2>
    <button type="button" class="ghost sm" onclick={load} disabled={loading || !core.connected}>
      <Icon name="refresh" size={11} /> Refresh
    </button>
  </div>

  {#if error}
    <p class="err pad-x" role="alert">{error}</p>
  {/if}

  <ul class="wlist">
    {#each configuredWatches as w (w.id)}
      {@const st = describeAutomationStatus(w, { globalPaused: paused, proactivity })}
      {@const drawerHere = openDrawer?.id === w.id ? openDrawer.kind : null}
      <li class="wrow state-{st.state}" class:off={st.state !== "running"}>
        <div class="wsummary">
          <Switch
            on={w.enabled && st.state !== "completed"}
            set={(v) => toggleWatch(w, v)}
            label={`Enable ${w.name}`}
            disabled={!core.connected || st.state === "completed"}
          />
          <div class="winfo">
            <div class="wtitle">
              <b>{w.name}</b>
              <span class="chip">{w.kind}</span>
              <span
                class="chip"
                class:ok={st.tone === "ok"}
                class:warn={st.tone === "warn"}
                class:bad={st.tone === "bad"}
              >
                {st.badge}
              </span>
              {#if w.level === "act" && w.approved_revision === w.revision}
                <span class="chip ok">Act approved (rev {w.revision})</span>
              {/if}
            </div>
            {#if w.schedule}
              <small class="schedule">{w.schedule}</small>
              {#if w.next_due_at && st.state === "running"}
                <small>Next · {new Date(w.next_due_at).toLocaleString()}</small>
              {/if}
              {#if w.analysis}<small>Local task · {w.analysis.objective}</small>{/if}
            {:else}
              <code class="target" title={formatTarget(w.target)}>{formatTarget(w.target)}</code>
            {/if}
            {#if st.reason && st.state !== "running"}
              <small class="reason" class:bad={st.tone === "bad"} class:warn={st.tone === "warn"}>{st.reason}</small>
            {/if}
            {#if w.instruction || w.condition}
              <small>Note: {w.instruction || w.condition}</small>
            {/if}
            {#if w.metrics && (w.metrics.opens > 0 || w.metrics.dismissals > 0 || w.metrics.snoozes > 0)}
              <small class="metrics">
                Local stats: {w.metrics.opens} opened · {w.metrics.dismissals} dismissed · {w.metrics.snoozes} snoozed
              </small>
            {/if}
            {#if testOutput[w.id]}
              <p class="test-res" class:bad={!testOutput[w.id].ok} role="status">{testOutput[w.id].text}</p>
            {/if}
          </div>
          <div class="wacts">
            {#if st.recovery}
              <button
                type="button"
                class="primary sm"
                disabled={!core.connected}
                onclick={() => runRecovery(w, st.recovery!)}
              >
                {st.recoveryLabel}
              </button>
            {/if}
            <button
              type="button"
              class="ghost sm"
              aria-expanded={drawerHere === "edit"}
              disabled={!core.connected}
              onclick={() => toggleDrawer(w.id, "edit", w)}
            >
              {drawerHere === "edit" ? "Close edit" : "Edit"}
            </button>
            <button
              type="button"
              class="ghost sm"
              aria-expanded={drawerHere === "routine"}
              disabled={!core.connected || !!w.analysis || w.kind === "mcp"}
              onclick={() => toggleDrawer(w.id, "routine", w)}
              title="Edit structured routine steps and rehearse Act"
            >
              {drawerHere === "routine" ? "Close routine" : "Routine"}
            </button>
            <button
              type="button"
              class="ghost sm"
              disabled={testingId !== "" || !core.connected}
              onclick={() => runTest(w)}
              title="Run a dry-run check without changing anything"
            >
              {testingId === w.id ? "Testing…" : "Test"}
            </button>
            <button type="button" class="ghost sm" aria-label={`Remove ${w.name}`} onclick={() => removal = w}>
              <Icon name="trash" size={11} /> Remove
            </button>
          </div>
        </div>

        {#if removal?.id === w.id}
          {@const snapshot = removal}
          <div class="wdrawer" role="group" aria-label="Confirm removal">
            <p>Remove “{snapshot.name}” and stop future checks?</p>
            <button type="button" class="ghost" onclick={() => removal = null}>Cancel</button>
            <button type="button" class="primary" onclick={() => removeWatch(snapshot)}>Confirm removal</button>
          </div>
        {/if}
        {#if drawerHere === "edit"}
          <div class="wdrawer">
            <WatchForm
              watch={w}
              {mcpTools}
              {allowedFolders}
              ondone={editDone}
              oncancel={() => (openDrawer = null)}
            />
          </div>
        {:else if drawerHere === "routine"}
          {@const staged = rehearsalMap[w.id]}
          {@const currentRev = w.revision ?? 1}
          {@const isStale = Boolean(staged) && (staged.draftJson !== routineJson || staged.revision !== currentRev)}
          {@const canApprove = Boolean(staged && staged.result.approvable && !isStale && !routineBusy)}
          <div class="wdrawer">
            <div class="routine-box">
              <p class="note top">
                Define deterministic local steps for Act or Ask-later. Editing a routine drops Act back to Suggest until you rehearse and approve the new revision.
              </p>
              {#if w.kind === "folder"}
                <div class="preset-row">
                  <input
                    bind:value={routineDest}
                    aria-label="Destination folder inside allowed folders"
                    placeholder="Destination inside allowed folders, e.g. C:\Users\you\Documents\Invoices"
                  />
                  <button type="button" class="ghost sm" onclick={() => fillMovePreset(w.id)} disabled={!routineDest.trim()}>
                    Fill same-volume move
                  </button>
                </div>
              {/if}
              <textarea
                rows="4"
                bind:value={routineJson}
                oninput={() => clearStagedRehearsal(w.id)}
                aria-label="Routine steps JSON"
                placeholder={'[{"tool": "move_file", "args": {"source": "{path}", "destination": "C:\\\\Allowed\\\\{filename}"}}]'}
              ></textarea>
              <div class="wacts">
                <button type="button" class="primary sm" disabled={routineBusy} onclick={() => saveAndRehearse(w)}>
                  {routineBusy ? "Rehearsing…" : "Save & Rehearse"}
                </button>
                <button type="button" class="ghost sm" disabled={routineBusy ||
                  routineJson !== JSON.stringify(w.predicate?.routine ?? [], null, 2)} onclick={() => rehearseExisting(w)}>
                  Rehearse saved
                </button>
                <button
                  type="button"
                  class="primary sm"
                  disabled={!canApprove}
                  title={canApprove ? "Approve this exact rehearsed routine for Act" : "Run Save & Rehearse first"}
                  onclick={() => approveAct(w)}
                >
                  Approve Act routine{staged ? ` (rev ${staged.result.revision ?? staged.revision})` : ""}
                </button>
              </div>
              {#if isStale}
                <p class="note">Routine changed since the last rehearsal — run Save &amp; Rehearse before approving.</p>
              {:else if staged}
                <div class="rehearsal-card" class:bad={!staged.result.approvable}>
                  <b>{staged.result.approvable ? "Rehearsal passed" : "Rehearsal blocked"}</b>
                  <small>
                    Rev {staged.result.revision ?? staged.revision} · Hash {staged.result.dry_run_hash.slice(0, 12)}
                  </small>
                  {#if staged.result.steps?.length}
                    <ul class="rsteps">
                      {#each staged.result.steps as stStep}
                        {@const previewText = formatStepPreview(stStep)}
                        {@const endpoints = stepEndpoints(stStep)}
                        <li>
                          <div>
                            <code>{stStep.tool}</code>
                            [{stStep.action || stStep.decision || "checked"}{#if stStep.risk} · {stStep.risk}{/if}]
                            {#if previewText} — {previewText}{/if}
                            {#if stStep.reason} ({stStep.reason}){/if}
                          </div>
                          {#if endpoints.source || endpoints.destination}
                            <div class="endpoints">
                              {#if endpoints.source}<span><b>From:</b> <code>{endpoints.source}</code></span>{/if}
                              {#if endpoints.destination}<span><b>To:</b> <code>{endpoints.destination}</code></span>{/if}
                            </div>
                          {:else if stStep.args}
                            <pre class="rargs">{JSON.stringify(stStep.args, null, 2)}</pre>
                          {/if}
                        </li>
                      {/each}
                    </ul>
                  {/if}
                  {#if staged.result.problems?.length}
                    <p class="err">{staged.result.problems.join(" · ")}</p>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </li>
    {:else}
      <li class="empty">
        No automations yet. Click <b>New automation</b> above to watch a folder, reminder, web page, SPA event or connected app.
      </li>
    {/each}
  </ul>
</section>

{#if mcpGrants.length}
  <section class="panel flush">
    <div class="panel-top pad-x">
      <h2><Icon name="plug" size={14} /> Active MCP read grants</h2>
    </div>
    <p class="note top pad-x pad-b">
      Each grant authorizes background polling for one exact tool, schema, and fixed arguments. Revoking a grant immediately holds its automation.
    </p>
    <ul class="wlist">
      {#each mcpGrants as g (g.id)}
        <li class="wrow">
          <div class="wsummary">
            <span class="row-icon" aria-hidden="true"><Icon name="plug" size={13} /></span>
            <div class="winfo">
              <div class="wtitle">
                <b>{g.tool_name}</b>
                <span class="chip">{g.destination || g.server_identity}</span>
              </div>
              <code class="target">{JSON.stringify(g.arguments)}</code>
            </div>
            <div class="wacts">
              <button
                type="button"
                class="ghost sm"
                disabled={revokingId !== ""}
                onclick={() => revokeGrant(g)}
              >
                {revokingId === g.id ? "Revoking…" : "Revoke"}
              </button>
            </div>
          </div>
        </li>
      {/each}
    </ul>
  </section>
{/if}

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
  .pad-b {
    padding-bottom: 10px;
  }
  .top-acts {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  .create-drawer {
    margin: 12px 0 6px;
    padding: 12px 14px 14px;
    border: 2px solid var(--navy);
    background: var(--surface-raised);
  }
  .panel .callout {
    margin-top: 12px;
  }
  .review-panel {
    border-color: var(--gold);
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
  /* Scoped strictly to direct list children so nested rehearsal step lists never inherit row grid styles. */
  .wlist > li {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 18px;
    border-top: 2px solid var(--cream);
  }
  .wlist > li:first-child {
    border-top: 0;
  }
  .wlist > li.empty {
    display: block;
    color: var(--muted);
    font-size: 13px;
    padding: 16px 18px;
  }
  .wlist > li.state-held {
    background: rgba(251, 241, 217, 0.35);
  }
  .wlist > li.state-completed {
    opacity: 0.78;
  }
  .wsummary {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: 12px;
    align-items: center;
  }
  .row-icon {
    width: 28px;
    height: 28px;
    display: grid;
    place-items: center;
    background: var(--cream);
    border: 1.5px solid var(--line-strong);
    color: var(--navy);
    flex: none;
  }
  .row-icon.warn {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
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
  .schedule {
    color: var(--muted);
  }
  .reason {
    font-size: 11.5px;
    color: var(--muted);
  }
  .reason.warn {
    color: var(--warn-ink);
    font-weight: 600;
  }
  .reason.bad {
    color: var(--dest-ink);
    font-weight: 600;
  }
  .wacts {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 6px;
    flex-wrap: wrap;
  }
  /* Full-row mutually exclusive drawer for Edit, Routine or Review. */
  .wdrawer {
    width: 100%;
    padding: 12px 14px 14px;
    border: 2px solid var(--line-strong);
    background: var(--surface-raised);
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
  .metrics {
    color: var(--muted);
    font-size: 11px;
  }
  .routine-box {
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-width: 0;
  }
  .routine-box .wacts {
    justify-content: flex-start;
  }
  .routine-box textarea {
    width: 100%;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
    padding: 7px 8px;
    border: 1.5px solid var(--line-strong);
    background: var(--paper);
    color: var(--ink);
  }
  .preset-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  .preset-row input {
    flex: 1 1 240px;
    min-width: 0;
  }
  .rehearsal-card {
    padding: 10px 12px;
    background: var(--ok-soft);
    border: 1.5px solid var(--ok);
    color: var(--ok-ink);
    font-size: 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .rehearsal-card.bad {
    background: var(--dest-soft);
    border-color: var(--dest);
    color: var(--dest-ink);
  }
  .rsteps {
    margin: 2px 0 0;
    padding-left: 18px;
    font-size: 11.5px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .endpoints {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-top: 4px;
    padding: 5px 8px;
    background: var(--paper);
    border: 1px solid var(--line-strong);
    color: var(--navy);
    font-size: 11px;
  }
  .endpoints code {
    font-size: 11px;
    overflow-wrap: anywhere;
  }
  .rargs {
    margin: 4px 0 0;
    padding: 5px 7px;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 10.5px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: var(--paper);
    border: 1px solid var(--line-strong);
    color: var(--navy);
  }
  @container page (max-width: 660px) {
    .wsummary {
      grid-template-columns: auto minmax(0, 1fr);
    }
    .wsummary > .wacts {
      grid-column: 1 / -1;
      justify-content: flex-start;
    }
  }
</style>
