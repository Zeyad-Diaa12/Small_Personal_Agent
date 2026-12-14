<script lang="ts">
  // Guided automation form for creating and editing (ADR-0060, ADR-0064):
  // What to watch -> How to respond -> Review.
  // Reuses existing watches.create / watches.update RPCs and clears incompatible fields
  // and MCP consent whenever the source changes.
  import { untrack } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { McpWatchTool, WatchItem } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import {
    KIND_FLOORS_S,
    SPA_EVENT_OPTIONS,
    classifyEditImpact,
    createParams,
    draftIssue,
    draftOf,
    emptyDraft,
    resetDraftForKind,
    updateParams,
  } from "./watchDraft";

  let {
    watch,
    mcpTools = [],
    allowedFolders = [],
    ondone,
    oncancel,
  }: {
    watch?: WatchItem;
    mcpTools?: McpWatchTool[];
    allowedFolders?: string[];
    ondone: (message: string) => void;
    oncancel?: () => void;
  } = $props();

  const uid = Math.random().toString(36).slice(2, 8);
  const errId = (field: string) => `wf-${uid}-err-${field}`;

  // Snapshot the watch as it was when opened so background refreshes never overwrite typing.
  const opened = untrack(() => (watch ? $state.snapshot(watch) : undefined)) as WatchItem | undefined;
  const before = opened ? draftOf(opened) : undefined;
  let draft = $state(opened ? draftOf(opened) : emptyDraft());
  let saving = $state(false);
  let error = $state("");
  let schemaValues = $state<Record<string, string | boolean>>({});

  const tool = $derived(
    mcpTools.find((t) => t.key === draft.source.trim() || t.name === draft.source.trim()) ?? null,
  );
  const issue = $derived(
    !opened && draft.kind === "mcp" && tool?.pollable === false
      ? { field: "source" as const, message: tool.reason || "This operation is foreground only." }
      : draftIssue(draft, before),
  );
  const fixedSource = $derived(Boolean(opened) && (draft.kind === "mcp" || draft.kind === "spa"));
  const editImpact = $derived(opened ? classifyEditImpact(opened, draft) : null);
  let taskConsent = $state(false);
  const reviewTask = $derived(Boolean(opened?.analysis && editImpact?.timing && !opened.proposed));
  const reviewMcp = $derived(Boolean(opened && !opened.proposed && opened.kind === "mcp" &&
    (editImpact?.timing || editImpact?.detection || editImpact?.permission || opened.paused_reason === "grant_revoked")));
  $effect(() => {
    if (opened?.analysis) {
      JSON.stringify(createParams(draft).target);
      taskConsent = false;
    }
  });
  const intervalFloor = $derived(KIND_FLOORS_S[draft.kind] ?? 30);

  interface SchemaProp {
    name: string;
    type: string;
    description: string;
    enumValues: string[] | null;
    required: boolean;
  }

  const mcpSchemaProps = $derived.by<SchemaProp[]>(() => {
    const schema = tool?.input_schema;
    if (!schema || typeof schema !== "object") return [];
    const props = (schema as Record<string, unknown>).properties;
    if (!props || typeof props !== "object" || Array.isArray(props)) return [];
    const reqList = Array.isArray((schema as Record<string, unknown>).required)
      ? ((schema as Record<string, unknown>).required as unknown[]).map(String)
      : [];
    const out: SchemaProp[] = [];
    for (const [name, raw] of Object.entries(props as Record<string, unknown>)) {
      if (!raw || typeof raw !== "object") continue;
      const spec = raw as Record<string, unknown>;
      const type = typeof spec.type === "string" ? spec.type : "string";
      if (!["string", "number", "integer", "boolean"].includes(type)) continue;
      const enumValues = Array.isArray(spec.enum) ? spec.enum.map(String) : null;
      out.push({
        name,
        type,
        description: typeof spec.description === "string" ? spec.description : "",
        enumValues,
        required: reqList.includes(name),
      });
    }
    return out;
  });

  // Never let the MCP read consent survive changing kind, tool or fixed arguments.
  $effect(() => {
    draft.kind;
    draft.source;
    draft.mcpArgs;
    untrack(() => (draft.grantMcpRead = false));
  });

  function onKindChange(nextKind: string): void {
    draft = resetDraftForKind(draft, nextKind);
    schemaValues = {};
    error = "";
  }

  function onMcpToolChange(nextKey: string): void {
    draft.source = nextKey;
    draft.mcpArgs = "";
    draft.importance = {};
    draft.keywords = "";
    draft.grantMcpRead = false;
    schemaValues = {};
    error = "";
  }

  function setSchemaField(prop: SchemaProp, value: string | boolean): void {
    const next = { ...schemaValues, [prop.name]: value };
    schemaValues = next;
    const obj: Record<string, unknown> = {};
    for (const p of mcpSchemaProps) {
      const v = next[p.name];
      if (p.type === "boolean") {
        if (v === true) obj[p.name] = true;
      } else if (typeof v === "string" && v.trim() !== "") {
        if (p.type === "number" || p.type === "integer") {
          const n = Number(v);
          if (Number.isFinite(n)) obj[p.name] = p.type === "integer" ? Math.round(n) : n;
        } else {
          obj[p.name] = v;
        }
      }
    }
    draft.mcpArgs = Object.keys(obj).length ? JSON.stringify(obj, null, 2) : "";
    draft.grantMcpRead = false;
  }

  function applySchedulePreset(
    preset:
      | { mode: "every"; minutes: number }
      | { mode: "daily"; at: string }
      | { mode: "in"; minutes: number },
  ): void {
    draft.timeMode = preset.mode;
    if (preset.mode === "every") draft.everyMinutes = preset.minutes;
    else if (preset.mode === "daily") draft.dailyAt = preset.at;
    else draft.inMinutes = preset.minutes;
  }

  const reviewSummary = $derived.by(() => {
    const kind = draft.kind;
    let what = "Choose what to watch above.";
    if (kind === "time") {
      if (draft.timeMode === "every") what = `Reminds you every ${draft.everyMinutes || "?"} min.`;
      else if (draft.timeMode === "daily") what = `Reminds you every day at ${draft.dailyAt || "?"}.`;
      else if (draft.timeMode === "in") what = `Reminds you once in ${draft.inMinutes || "?"} min.`;
      else what = draft.dateAt ? `Reminds you once on ${draft.dateAt.replace("T", " ")}.` : "Pick a date and time.";
      if (draft.urgent) what += " Urgent (bypasses quiet hours).";
    } else if (kind === "folder") {
      what = draft.source.trim()
        ? `Watches ${draft.source.trim()}${draft.condition.trim() ? ` matching ${draft.condition.trim()}` : ""}.`
        : "Pick an allowed folder to watch.";
    } else if (kind === "page") {
      what = draft.source.trim()
        ? `Checks ${draft.source.trim()}${draft.condition.trim() ? ` for "${draft.condition.trim()}"` : ""}.`
        : "Enter a public HTTPS address.";
    } else if (kind === "spa") {
      const ev = SPA_EVENT_OPTIONS.find((e) => e.id === draft.source.trim());
      what = ev ? `Watches SPA event: ${ev.label}.` : "Choose an SPA event.";
    } else if (kind === "mcp") {
      what = tool
        ? `Polls ${tool.source}: ${tool.name} (${tool.destination || tool.server_identity}).`
        : draft.source.trim()
          ? `Polls MCP tool ${draft.source.trim()}.`
          : "Choose a connected MCP tool.";
    }
    const how =
      draft.level === "act"
        ? "Runs its approved local routine."
        : draft.level === "suggest"
          ? "Logs to Inbox and shows a non-stealing notice bubble."
          : "Logs quietly to Inbox only.";
    return { what, how };
  });

  let preview = $state<{ok: boolean; hint?: string; next?: string[]; effective_level?: string; paused?: boolean}>();
  $effect(() => {
    preview = undefined;
    if (issue || !core.connected || opened?.level === "act") return;
    const fields = createParams(draft);
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = await core.request<NonNullable<typeof preview>>("watches.preview", fields);
        if (!cancelled) preview = res;
      } catch (e) {
        if (!cancelled) preview = { ok: false, hint: String(e) };
      }
    }, 220);
    return () => { cancelled = true; clearTimeout(timer); };
  });

  async function save(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (saving || issue || (reviewTask && !taskConsent) || preview?.ok === false ||
        (!opened && draft.kind === "mcp" && !draft.grantMcpRead)) return;
    saving = true;
    error = "";
    try {
      if (opened) {
        const changes = updateParams(opened, draft);
        if (changes || reviewMcp) await core.updateWatch({
          watch_id: opened.id, expected_version: opened.version, ...changes,
          ...(reviewTask ? {allow_local_task: true} : {}),
          ...(reviewMcp ? {review_mcp: true} : {}),
        });
        ondone(reviewMcp ? "Review the new read under Needs review" : changes ? "Automation saved" : "");
      } else {
        const connected = draft.kind === "mcp";
        const fields = createParams(draft);
        await core.createWatch(fields);
        draft = emptyDraft();
        schemaValues = {};
        ondone(connected ? "Review the connected read under Needs review" : "Automation created");
      }
    } catch (err) {
      error = String((err as Error).message ?? err);
    } finally {
      saving = false;
    }
  }
</script>

<form class="wform" onsubmit={save} aria-label={opened ? `Edit ${opened.name}` : "New automation"} novalidate>
  <!-- Step 1: What to watch -->
  <fieldset class="step">
    <legend><span class="step-num">1</span> What to watch</legend>
    <div class="grid">
      <label class:span2={Boolean(opened)}>
        <span>Name</span>
        <input
          bind:value={draft.name}
          placeholder="Downloads invoices"
          required
          aria-invalid={issue?.field === "name" ? "true" : undefined}
          aria-describedby={issue?.field === "name" ? errId("name") : undefined}
        />
        {#if issue?.field === "name"}
          <span class="field-err" id={errId("name")} role="status">{issue.message}</span>
        {/if}
      </label>

      {#if !opened}
        <label>
          <span>Source</span>
          <select value={draft.kind} onchange={(e) => onKindChange(e.currentTarget.value)}>
            <option value="folder">Local folder</option>
            <option value="time">Reminder or schedule</option>
            <option value="page">Public HTTPS web page</option>
            <option value="spa">SPA event</option>
            <option value="mcp">Connected app (MCP)</option>
          </select>
        </label>
      {/if}

      {#if draft.kind === "time"}
        <div class="span2 presets" role="group" aria-label="Schedule examples">
          <span class="plbl">Examples:</span>
          <button type="button" class="pchip" onclick={() => applySchedulePreset({ mode: "every", minutes: 15 })}>Every 15 min</button>
          <button type="button" class="pchip" onclick={() => applySchedulePreset({ mode: "every", minutes: 60 })}>Every hour</button>
          <button type="button" class="pchip" onclick={() => applySchedulePreset({ mode: "daily", at: "09:00" })}>Daily at 09:00</button>
          <button type="button" class="pchip" onclick={() => applySchedulePreset({ mode: "in", minutes: 10 })}>In 10 min</button>
        </div>

        <label>
          <span>When</span>
          <select bind:value={draft.timeMode}>
            <option value="every">Again and again</option>
            <option value="daily">Daily or selected days</option>
            <option value="in">Once, in some minutes</option>
            <option value="date">Once, on a date</option>
          </select>
        </label>

        {#if draft.timeMode === "every"}
          <label>
            <span>Repeat every (minutes)</span>
            <input
              type="number"
              min="1"
              step="any"
              bind:value={draft.everyMinutes}
              aria-invalid={issue?.field === "everyMinutes" ? "true" : undefined}
              aria-describedby={issue?.field === "everyMinutes" ? errId("everyMinutes") : undefined}
            />
            {#if issue?.field === "everyMinutes"}
              <span class="field-err" id={errId("everyMinutes")} role="status">{issue.message}</span>
            {/if}
          </label>
        {:else if draft.timeMode === "daily"}
          <label>
            <span>Time</span>
            <input
              type="time"
              bind:value={draft.dailyAt}
              aria-invalid={issue?.field === "dailyAt" ? "true" : undefined}
              aria-describedby={issue?.field === "dailyAt" ? errId("dailyAt") : undefined}
            />
            {#if issue?.field === "dailyAt"}
              <span class="field-err" id={errId("dailyAt")} role="status">{issue.message}</span>
            {/if}
          </label>
          <fieldset class="span2 weekdays">
            <legend>Repeat on · leave empty for every day</legend>
            {#each ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as day}
              <label><input type="checkbox" bind:group={draft.days} value={day} />{day}</label>
            {/each}
          </fieldset>
        {:else if draft.timeMode === "in"}
          <label>
            <span>Minutes from now</span>
            <input
              type="number"
              min="1"
              step="any"
              bind:value={draft.inMinutes}
              aria-invalid={issue?.field === "inMinutes" ? "true" : undefined}
              aria-describedby={issue?.field === "inMinutes" ? errId("inMinutes") : undefined}
            />
            {#if issue?.field === "inMinutes"}
              <span class="field-err" id={errId("inMinutes")} role="status">{issue.message}</span>
            {/if}
          </label>
        {:else}
          <label>
            <span>Date and time</span>
            <input
              type="datetime-local"
              bind:value={draft.dateAt}
              aria-invalid={issue?.field === "dateAt" ? "true" : undefined}
              aria-describedby={issue?.field === "dateAt" ? errId("dateAt") : undefined}
            />
            {#if issue?.field === "dateAt"}
              <span class="field-err" id={errId("dateAt")} role="status">{issue.message}</span>
            {/if}
          </label>
        {/if}

        <label class="span2 chk">
          <input type="checkbox" bind:checked={draft.urgent} disabled={!!opened?.analysis} />
          <span>Urgent: remind me during quiet hours too</span>
        </label>
      {:else if fixedSource}
        <p class="span2 note">
          Watches <code>{draft.source}</code>. To watch a different source, create a new automation so its permission is reviewed separately.
        </p>
      {:else if draft.kind === "folder"}
        <label class="span2">
          <span>Folder</span>
          <small>Pick one of your allowed folders or enter a subfolder inside them.</small>
          {#if allowedFolders.length > 0}
            <div class="presets" role="group" aria-label="Allowed folders">
              {#each allowedFolders as dir (dir)}
                <button
                  type="button"
                  class="pchip"
                  class:on={draft.source.trim() === dir}
                  onclick={() => (draft.source = dir)}
                  title={dir}
                >
                  {dir.split(/[\\/]/).filter(Boolean).pop() || dir}
                </button>
              {/each}
            </div>
          {/if}
          <input
            bind:value={draft.source}
            placeholder="C:\Users\you\Downloads"
            required
            aria-invalid={issue?.field === "source" ? "true" : undefined}
            aria-describedby={issue?.field === "source" ? errId("source") : undefined}
          />
          {#if issue?.field === "source"}
            <span class="field-err" id={errId("source")} role="status">{issue.message}</span>
          {/if}
        </label>
      {:else if draft.kind === "page"}
        <label class="span2">
          <span>Web address (HTTPS)</span>
          <small>Contacts this public HTTPS address on the schedule below (minimum every 15 minutes).</small>
          <input
            type="url"
            bind:value={draft.source}
            placeholder="https://example.com/status"
            required
            aria-invalid={issue?.field === "source" ? "true" : undefined}
            aria-describedby={issue?.field === "source" ? errId("source") : undefined}
          />
          {#if issue?.field === "source"}
            <span class="field-err" id={errId("source")} role="status">{issue.message}</span>
          {/if}
        </label>
      {:else if draft.kind === "spa"}
        <label class="span2">
          <span>SPA event</span>
          <small>Runs locally when SPA emits one of these events (no self-trigger loops).</small>
          <select
            bind:value={draft.source}
            required
            aria-invalid={issue?.field === "source" ? "true" : undefined}
            aria-describedby={issue?.field === "source" ? errId("source") : undefined}
          >
            <option value="">Choose an SPA event…</option>
            {#each SPA_EVENT_OPTIONS as ev (ev.id)}
              <option value={ev.id}>{ev.label} ({ev.id})</option>
            {/each}
          </select>
          {#if issue?.field === "source"}
            <span class="field-err" id={errId("source")} role="status">{issue.message}</span>
          {/if}
        </label>
      {:else if draft.kind === "mcp"}
        <label class="span2">
          <span>Connected MCP tool</span>
          <small>Select a connected non-CUA tool to review its destination before granting background read access.</small>
          {#if mcpTools.length > 0}
            <select
              value={draft.source}
              onchange={(e) => onMcpToolChange(e.currentTarget.value)}
              required
              aria-invalid={issue?.field === "source" ? "true" : undefined}
              aria-describedby={issue?.field === "source" ? errId("source") : undefined}
            >
              <option value="">Choose an MCP tool…</option>
              {#each mcpTools as t (t.key)}
                <option value={t.key} disabled={t.pollable === false}>{t.source} · {t.name}{t.pollable === false ? " (foreground only)" : ""}</option>
              {/each}
            </select>
          {:else}
            <input
              value={draft.source}
              oninput={(e) => onMcpToolChange(e.currentTarget.value)}
              placeholder="server__tool"
              required
              aria-invalid={issue?.field === "source" ? "true" : undefined}
              aria-describedby={issue?.field === "source" ? errId("source") : undefined}
            />
          {/if}
          {#if issue?.field === "source"}
            <span class="field-err" id={errId("source")} role="status">{issue.message}</span>
          {/if}
        </label>

        {#if tool}
          <p class="span2 grant-preview"><b>Destination:</b> {tool.destination || tool.server_identity}</p>
        {/if}

        {#if mcpSchemaProps.length > 0}
          {#each mcpSchemaProps as prop (prop.name)}
            {#if prop.type === "boolean"}
              <label class="span2 chk">
                <input
                  type="checkbox"
                  checked={Boolean(schemaValues[prop.name])}
                  onchange={(e) => setSchemaField(prop, e.currentTarget.checked)}
                />
                <span>
                  <code>{prop.name}</code>
                  {#if prop.description}<small> — {prop.description}</small>{/if}
                </span>
              </label>
            {:else if prop.enumValues}
              <label class:span2={mcpSchemaProps.length === 1}>
                <span>{prop.name}{#if prop.required} *{/if}</span>
                {#if prop.description}<small>{prop.description}</small>{/if}
                <select
                  value={String(schemaValues[prop.name] ?? "")}
                  onchange={(e) => setSchemaField(prop, e.currentTarget.value)}
                >
                  <option value="">Default</option>
                  {#each prop.enumValues as opt (opt)}
                    <option value={opt}>{opt}</option>
                  {/each}
                </select>
              </label>
            {:else}
              <label class:span2={mcpSchemaProps.length === 1}>
                <span>{prop.name}{#if prop.required} *{/if}</span>
                {#if prop.description}<small>{prop.description}</small>{/if}
                <input
                  type={prop.type === "number" || prop.type === "integer" ? "number" : "text"}
                  value={String(schemaValues[prop.name] ?? "")}
                  oninput={(e) => setSchemaField(prop, e.currentTarget.value)}
                />
              </label>
            {/if}
          {/each}
        {/if}

        <details class="span2 adv" open={issue?.field === "mcpArgs"}>
          <summary>Advanced: fixed JSON arguments</summary>
          <label>
            <small>Optional JSON object sent with every read (no placeholders).</small>
            <input
              bind:value={draft.mcpArgs}
              placeholder={'{"folder": "inbox", "limit": 5}'}
              aria-invalid={issue?.field === "mcpArgs" ? "true" : undefined}
              aria-describedby={issue?.field === "mcpArgs" ? errId("mcpArgs") : undefined}
            />
            {#if issue?.field === "mcpArgs"}
              <span class="field-err" id={errId("mcpArgs")} role="status">{issue.message}</span>
            {/if}
          </label>
        </details>

        <label class="span2 chk">
          <input type="checkbox" bind:checked={draft.grantMcpRead} disabled={!tool || tool.pollable === false} />
          <span>
            {#if tool}
              Request a background read for {tool.account || tool.source} using these arguments. Review and approve it before polling starts.
            {:else}
              Select a connected MCP tool above to review its destination before granting background read access
            {/if}
          </span>
        </label>
      {/if}

      {#if draft.kind === "mcp" && tool?.pollable}
        {#each tool.importance_fields ?? [] as field (field)}
          <label>
            <span>{field === "mentioned" ? "Direct mention" : "Exact " + field}</span>
            {#if field === "mentioned"}
              <select bind:value={draft.importance[field]}>
                <option value="">Any</option>
                <option value="true">Mentions me</option>
                <option value="false">Doesn’t mention me</option>
              </select>
            {:else}
              <input maxlength="120" bind:value={draft.importance[field]} placeholder="Any" />
            {/if}
          </label>
        {/each}
        <label class="span2">
          <span>Match any of these phrases</span>
          <small>One per line, up to eight. All other filters must also match.</small>
          <textarea rows="2" bind:value={draft.keywords}></textarea>
        </label>
      {/if}
      {#if draft.kind === "folder" || draft.kind === "page" || draft.kind === "mcp"}
        <label class="span2">
          <span>{draft.kind === "folder" ? "File pattern" : "Match keyword"}</span>
          <small>
            {draft.kind === "folder"
              ? "Optional glob pattern, e.g. *.pdf (leave blank for all new files)."
              : "Optional keyword that must appear in new items."}
          </small>
          <input
            bind:value={draft.condition}
            placeholder={draft.kind === "folder" ? "*.pdf" : "urgent"}
          />
        </label>
      {/if}
    </div>
  </fieldset>

  <!-- Step 2: How to respond -->
  <fieldset class="step">
    <legend><span class="step-num">2</span> How to respond</legend>
    <div class="grid">
      <label class:span2={draft.kind === "time"}>
        <span>Delivery</span>
        <select bind:value={draft.level} disabled={!!opened?.analysis}>
          <option value="notice">Notice (Inbox only)</option>
          <option value="suggest">Suggest (Inbox + bubble)</option>
          {#if before && before.level !== "notice" && before.level !== "suggest"}
            <option value={before.level}>{before.level === "act" ? "Act (approved routine)" : "Off"}</option>
          {/if}
        </select>
      </label>

      {#if draft.kind !== "time"}
        <label>
          <span>Check every (seconds)</span>
          <input
            type="number"
            min={intervalFloor}
            step="any"
            bind:value={draft.intervalS}
            aria-invalid={issue?.field === "intervalS" ? "true" : undefined}
            aria-describedby={issue?.field === "intervalS" ? errId("intervalS") : undefined}
          />
          {#if issue?.field === "intervalS"}
            <span class="field-err" id={errId("intervalS")} role="status">{issue.message}</span>
          {:else}
            <small>Minimum {intervalFloor}s for this source.</small>
          {/if}
        </label>
      {/if}

      <label class="span2">
        <span>Follow-up note</span>
        <small>Optional — shown in the notice when this automation triggers.</small>
        <input bind:value={draft.instruction} placeholder="Summarize new items" />
      </label>
    </div>
  </fieldset>

  <!-- Step 3: Review -->
  <section class="review-box" aria-label="Review automation">
    <div class="rhead"><span class="step-num">3</span> <b>Review</b></div>
    <p>{reviewSummary.what} {reviewSummary.how}</p>
    {#if reviewTask && opened?.analysis}
      <p>Local task · {opened.analysis.objective}</p>
      {#if opened.analysis.input_file}<p>Read · {opened.analysis.input_file}</p>{/if}
      {#if opened.analysis.report_folder}<p>Write a new report in {opened.analysis.report_folder}</p>{/if}
      <label class="chk">
        <input type="checkbox" bind:checked={taskConsent} />
        <span>Allow this task to wake the local model on AC power on the new schedule, at most hourly.</span>
      </label>
    {:else if reviewMcp}
      <p>Review the new permission under Needs review. The current read stays unchanged until approval.</p>
    {/if}
    {#if preview?.hint}
      <p class="err" role="status">{preview.hint}</p>
    {:else if preview?.ok}
      {#if preview.next?.length && (!opened || editImpact?.timing)}
        <p>Next if saved now · {preview.next.map(t => new Date(t).toLocaleString()).join(" · ")}</p>
      {/if}
      {#if preview.paused || preview.effective_level === "off"}
        <p class="impact warn">Automations are paused or off. This will wait until you enable them.</p>
      {:else if preview.effective_level === "notice" && draft.level === "suggest"}
        <p class="impact warn">Your global setting limits delivery to Inbox only.</p>
      {/if}
    {/if}
    {#if editImpact}
      <p class="impact" class:warn={editImpact.resetsAct}>{editImpact.summary}</p>
    {/if}
  </section>

  {#if error}<p class="err" role="alert">{error}</p>{/if}

  <div class="row-end footer">
    {#if issue}
      <span class="problem" role="status">{issue.message}</span>
    {:else if !opened && draft.kind === "mcp" && !draft.grantMcpRead}
      <span class="problem" role="status">Select Request a background read to prepare the permission review.</span>
    {/if}
    <div class="fbtns">
      {#if oncancel}
        <button type="button" class="ghost" onclick={oncancel} disabled={saving}>Cancel</button>
      {/if}
      <button type="submit" class="primary" disabled={saving || Boolean(issue) || !core.connected || (reviewTask && !taskConsent) || preview?.ok === false || (!opened && draft.kind === "mcp" && !draft.grantMcpRead)}>
        {#if opened}
          {saving ? "Saving…" : reviewMcp ? "Propose change" : "Save changes"}
        {:else}
          <Icon name="plus" size={11} /> {saving ? "Creating…" : draft.kind === "mcp" ? "Prepare review" : "Create automation"}
        {/if}
      </button>
    </div>
  </div>
</form>

<style>
  .weekdays { display: flex; flex-wrap: wrap; gap: 10px; border: 1px solid var(--line); }
  .weekdays label { display: flex; align-items: center; flex-direction: row; gap: 4px; text-transform: capitalize; }
  .wform {
    display: flex;
    flex-direction: column;
    gap: 14px;
    margin-top: 10px;
  }
  .step {
    margin: 0;
    padding: 0;
    border: 0;
    min-width: 0;
  }
  .step legend {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 0;
    margin-bottom: 6px;
    font-size: 13px;
    font-weight: 750;
    color: var(--navy);
  }
  .step-num {
    display: inline-grid;
    place-items: center;
    width: 18px;
    height: 18px;
    font-size: 11px;
    font-weight: 800;
    background: var(--navy);
    color: var(--gold-soft);
    flex: none;
  }
  .wform .grid {
    margin-top: 4px;
  }
  .presets {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 5px;
  }
  .plbl {
    font-size: 11.5px;
    font-weight: 650;
    color: var(--muted);
  }
  .pchip {
    min-height: 24px !important;
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 650;
    background: var(--surface-raised);
    border: 1.5px solid var(--line-strong);
    color: var(--navy);
    box-shadow: none;
  }
  .pchip:hover:not(:disabled) {
    border-color: var(--navy);
    background: var(--gold-soft);
    box-shadow: none;
  }
  .pchip.on {
    background: var(--navy);
    border-color: var(--navy);
    color: var(--cream);
  }
  .chk {
    flex-direction: row !important;
    align-items: flex-start;
    gap: 8px;
    cursor: pointer;
  }
  .chk input[type="checkbox"] {
    margin-top: 2px;
  }
  .chk span {
    line-height: 1.4;
    font-weight: 600;
  }
  .adv {
    border: 1.5px solid var(--line);
    background: var(--paper);
    padding: 6px 10px;
  }
  .adv summary {
    cursor: pointer;
    font-size: 12px;
    font-weight: 700;
    color: var(--navy);
  }
  .adv label {
    margin-top: 8px;
  }
  .review-box {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 10px 12px;
    background: var(--cream);
    border: 2px solid var(--line-strong);
  }
  .rhead {
    display: flex;
    align-items: center;
    gap: 7px;
    font-size: 12.5px;
    color: var(--navy);
  }
  .review-box p {
    margin: 0;
    font-size: 12.5px;
    color: var(--ink);
    line-height: 1.45;
  }
  .impact {
    font-size: 12px !important;
    color: var(--muted) !important;
  }
  .impact.warn {
    color: var(--warn-ink) !important;
    font-weight: 650;
  }
  .field-err {
    font-size: 11.5px;
    font-weight: 650;
    color: var(--dest);
  }
  .note {
    margin: 0;
  }
  .footer {
    margin-top: 2px;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px 12px;
  }
  .fbtns {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-left: auto;
  }
  .problem {
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
  }
  .err {
    margin: 0;
    color: var(--dest);
    font-size: 12.5px;
  }
  .grant-preview {
    margin: 0;
    padding: 6px 10px;
    font-size: 12px;
    background: var(--cream);
    border: 1px solid var(--navy);
    color: var(--navy);
  }
</style>
