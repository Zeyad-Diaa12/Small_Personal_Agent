<script lang="ts">
  // One action waiting for the user's answer (ADR-0012 §4): what, why, the risk, and the
  // scopes the policy offers. Nothing runs until the user picks one.
  import { core } from "../../core/client.svelte";
  import type { Approval, ApprovalPreviewDiff } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { approvalFolder, argRows, formattedArgs, label, RISK, scopeLabel } from "./format";

  type ApprovalWithMeta = Approval & {
    model_label?: string | null;
    is_cloud?: boolean;
    cloud?: boolean | string | null;
    preview?: string | string[] | ApprovalPreviewDiff | null;
  };

  let {
    approval: a,
    modelLabel = null,
    isCloud = false,
  }: {
    approval: ApprovalWithMeta;
    modelLabel?: string | null;
    isCloud?: boolean;
  } = $props();
  let sending = $state(false);
  const r = $derived(RISK[a.risk] ?? RISK.unknown);
  const rows = $derived(argRows(a.arguments));
  const prettyRows = $derived(formattedArgs(a.arguments));
  // The last scope is the main CTA: usually the smallest allowance. For working in an app it is
  // the whole task, because asking again for every click was what users gave up on (ADR-0066).
  const scopes = $derived(a.app_session ? a.scopes : [...a.scopes].reverse());
  const primaryScope = $derived(scopes[scopes.length - 1] ?? "once");
  const secondaryScopes = $derived(scopes.slice(0, -1));
  const targetFolder = $derived(a.app_session ? undefined : approvalFolder(a));
  const targetName = $derived(a.app_session ? undefined : a.for_app || a.for_site || targetFolder);
  const effectiveModelLabel = $derived(a.model_label ?? modelLabel ?? null);
  const effectiveIsCloud = $derived(Boolean(a.is_cloud || a.cloud || (!a.model_label && isCloud)));
  const modelBadge = $derived.by(() => {
    if (effectiveIsCloud) {
      const text = effectiveModelLabel || (typeof a.cloud === "string" ? a.cloud : "Cloud model");
      return /^cloud\b/i.test(text) ? text : `Cloud · ${text}`;
    }
    if (effectiveModelLabel) {
      return /^local\b/i.test(effectiveModelLabel)
        ? effectiveModelLabel
        : `Local · ${effectiveModelLabel}`;
    }
    return null;
  });
  const preview = $derived.by<{ title?: string; summary: string | null; files: { path: string; kind?: string; detail?: string }[]; lines: string[] } | null>(() => {
    const raw = a.preview;
    if (!raw) return null;
    if (typeof raw === "string") {
      const lines = raw.split(/\r?\n/).filter((l) => l.length > 0);
      return lines.length ? { summary: null, files: [], lines } : null;
    }
    if (Array.isArray(raw)) {
      const lines = raw.map(String).filter((l) => l.length > 0);
      return lines.length ? { summary: null, files: [], lines } : null;
    }
    const files = Array.isArray(raw.files) ? raw.files : [];
    const lines = Array.isArray(raw.lines) ? raw.lines.map(String) : [];
    const summary = raw.summary ? String(raw.summary) : null;
    return summary || files.length || lines.length ? { title: raw.title, summary, files, lines } : null;
  });
  // The policy writes reasons in lower case to fit inside its own sentences.
  const sentence = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".") : "");

  async function respond(answer: "approve" | "reject", scope = "once") {
    if (sending) return;
    sending = true;
    try {
      await core.respond(a, answer, scope);
    } catch (err) {
      sending = false;
      core.add({ kind: "error", text: "Could not answer", detail: String(err) });
    }
  }
</script>

<div class="approval tone-{r.tone}" role="group" aria-label="Approval needed">
  <div class="ahead">
    <span class="ahead-icon" aria-hidden="true"><Icon name="shield" size={14} /></span>
    <span class="title">
      {#if a.app_session}Let SPA work in <b>{a.for_app}</b>?{:else}Allow <b>{label(a.tool)}</b>?{/if}
    </span>
    <span class="risk">{r.label}</span>
  </div>
  <div class="abody">
    {#if modelBadge}
      <p class="model-badge" class:cloud={effectiveIsCloud}>
        <Icon name={effectiveIsCloud ? "globe" : "cpu"} size={12} />
        <span>{modelBadge}</span>
      </p>
    {/if}
    <!-- Why it asks, then on its own line what would leave this PC (ADR-0012 §4, principle 4). -->
    <p class="why">
      {sentence(a.reason)}{#if a.app_session}{" "}It still asks before it sends, deletes or pays.{/if}
    </p>
    {#if a.data_egress}
      <p class="egress"><Icon name="globe" size={12} /><span><b>Leaves this PC:</b> {a.data_egress}</span></p>
    {/if}
    {#if preview}
      <div class="preview" aria-label={preview.title ?? "Planned changes preview"}>
        <div class="preview-head">
          <span>{preview.title ?? "Planned changes"}</span>
          {#if preview.summary}<span class="preview-sum">{preview.summary}</span>{/if}
        </div>
        {#if preview.files.length}
          <ul class="preview-files">
            {#each preview.files as f}
              <li>
                {#if f.kind}<span class="pkind pkind-{f.kind}">{f.kind}</span>{/if}
                <code>{f.path}</code>
                {#if f.detail}<span class="pdetail">{f.detail}</span>{/if}
              </li>
            {/each}
          </ul>
        {/if}
        {#if preview.lines.length}
          <pre class="preview-diff">{#each preview.lines as line}<span class="dline" class:add={line.startsWith("+") && !line.startsWith("+++")} class:del={line.startsWith("-") && !line.startsWith("---")}>{line}</span>{/each}</pre>
        {/if}
      </div>
    {/if}
    {#if prettyRows.length || a.app_session}
      <div class="arg-box">
        {#if a.app_session}
          <div class="arg-entry">
            <span class="arg-k">First step</span>
            <code class="arg-v">{[label(a.tool), ...rows.map(([k, v]) => `${k}: ${v}`)].join(" · ")}</code>
          </div>
        {:else}
          {#each prettyRows as row}
            <div class="arg-entry" class:multiline={row.multiline}>
              <span class="arg-k">{row.key}</span>
              {#if row.multiline}
                <pre class="arg-pre">{row.value}</pre>
              {:else}
                <code class="arg-v">{row.value}</code>
              {/if}
            </div>
          {/each}
        {/if}
      </div>
    {/if}
    <div class="actions">
      <div class="primary-row">
        <button type="button" class="ghost reject-btn" disabled={sending} onclick={() => respond("reject")}>Reject</button>
        <button
          type="button"
          class:primary={r.tone !== "dest"}
          class:danger={r.tone === "dest"}
          disabled={sending}
          onclick={() => respond("approve", primaryScope)}
        >
          {scopeLabel(primaryScope, targetName)}
        </button>
      </div>
      {#if secondaryScopes.length}
        <div class="secondary-row" class:single={secondaryScopes.length === 1}>
          {#each secondaryScopes as s (s)}
            <button
              type="button"
              class="ghost scope-btn"
              disabled={sending}
              onclick={() => respond("approve", s)}
            >
              {scopeLabel(s, targetName)}
            </button>
          {/each}
        </div>
      {/if}
    </div>
  </div>
</div>

<style>
  .approval {
    container-type: inline-size;
    align-self: stretch;
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-card);
  }
  .approval.tone-dest {
    border-color: var(--dest);
    box-shadow: 3px 3px 0 rgba(166, 61, 45, 0.26);
  }
  .ahead {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 9px 12px;
    color: #fff;
    background: var(--unk);
    font-size: 13px;
    min-width: 0;
  }
  .ahead-icon {
    flex: none;
    display: inline-grid;
    place-items: center;
  }
  .title {
    flex: 1 1 auto;
    min-width: 0;
    line-height: 1.3;
    overflow-wrap: anywhere;
  }
  .tone-ok .ahead { background: var(--ok); }
  .tone-rev .ahead { background: var(--rev); }
  .tone-sens .ahead { background: var(--sens); }
  .tone-dest .ahead { background: var(--dest); }
  .risk {
    flex: none;
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    background: rgba(0, 0, 0, 0.22);
    padding: 3px 7px;
    white-space: nowrap;
  }
  .abody {
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-width: 0;
  }
  .model-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    align-self: flex-start;
    max-width: 100%;
    margin: 0;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.02em;
    background: var(--ok-soft);
    color: var(--ok);
    border: 2px solid var(--ok);
    overflow-wrap: anywhere;
  }
  .model-badge.cloud {
    background: #1d3c68;
    color: #ffffff;
    border-color: #122645;
  }
  .why {
    margin: 0;
    font-size: 12.5px;
    color: var(--ink);
    line-height: 1.48;
    overflow-wrap: anywhere;
  }
  .preview {
    background: var(--paper);
    border: 2px solid var(--navy-border);
    font-size: 11.5px;
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .preview-head {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 9px;
    background: var(--cream);
    border-bottom: 1px solid var(--line);
    font-size: 10.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--navy);
  }
  .preview-sum { margin-left: auto; text-transform: none; font-weight: 650; color: var(--muted); }
  .preview-files {
    list-style: none;
    margin: 0;
    padding: 6px 9px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 110px;
    overflow-y: auto;
  }
  .preview-files li { display: flex; align-items: baseline; gap: 6px; min-width: 0; flex-wrap: wrap; }
  .preview-files code {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .pkind {
    font-size: 9.5px;
    font-weight: 800;
    text-transform: uppercase;
    padding: 1px 5px;
    background: var(--cream);
    color: var(--navy);
    border: 1px solid var(--line-strong);
  }
  .pkind-deleted, .pkind-permanent { background: var(--dest-soft); color: var(--dest-ink); border-color: var(--dest); }
  .pkind-created { background: var(--ok-soft); color: var(--ok); border-color: var(--ok); }
  .pdetail { font-size: 11px; color: var(--muted); }
  .preview-diff {
    margin: 0;
    padding: 6px 9px;
    max-height: 140px;
    overflow: auto;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    line-height: 1.4;
    background: var(--surface);
    border-top: 1px solid var(--line);
  }
  .dline { display: block; white-space: pre-wrap; overflow-wrap: anywhere; }
  .dline.add { background: var(--ok-soft); color: var(--ok); }
  .dline.del { background: var(--dest-soft); color: var(--dest-ink); }
  .egress {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    margin: 0;
    padding: 7px 10px;
    font-size: 12px;
    line-height: 1.42;
    color: var(--navy);
    background: var(--warn-soft);
    border: 2px solid var(--gold);
    overflow-wrap: anywhere;
  }
  .egress :global(svg) { flex: none; margin-top: 2px; color: var(--warn-ink); }

  .arg-box {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 9px 10px;
    background: var(--paper);
    border: 2px solid var(--cream);
    max-height: 190px;
    overflow-y: auto;
    min-width: 0;
  }
  .arg-entry {
    display: grid;
    grid-template-columns: minmax(64px, 34%) minmax(0, 1fr);
    gap: 4px 10px;
    align-items: baseline;
    min-width: 0;
  }
  .arg-entry.multiline {
    grid-template-columns: minmax(0, 1fr);
  }
  .arg-k {
    font-size: 11px;
    font-weight: 700;
    color: var(--muted);
    text-transform: capitalize;
    overflow-wrap: anywhere;
  }
  .arg-v {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
    line-height: 1.45;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .arg-pre {
    margin: 0;
    padding: 6px 8px;
    max-height: 120px;
    overflow: auto;
    background: var(--surface-raised);
    border: 1px solid var(--line);
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    line-height: 1.4;
    color: var(--ink);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  /* Deterministic, overflow-proof action grid at both 360px and 480px+ widths. */
  .actions {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding-top: 10px;
    border-top: 2px solid var(--cream);
    min-width: 0;
  }
  .primary-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.45fr);
    gap: 8px;
    min-width: 0;
  }
  .secondary-row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    min-width: 0;
  }
  .secondary-row.single {
    grid-template-columns: minmax(0, 1fr);
  }
  .actions button {
    width: 100%;
    min-width: 0;
    min-height: 34px;
    padding: 6px 10px;
    font-size: 12px;
    line-height: 1.25;
    white-space: normal;
    text-align: center;
    overflow-wrap: anywhere;
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }
  .scope-btn {
    background: var(--paper);
    border-color: var(--line-strong);
    color: var(--navy);
  }
  .scope-btn:hover:not(:disabled) {
    background: var(--gold-soft);
    border-color: var(--navy);
  }

  @container (max-width: 310px) {
    .arg-entry {
      grid-template-columns: minmax(0, 1fr);
    }
    .primary-row, .secondary-row {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
