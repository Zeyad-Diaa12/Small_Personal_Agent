<script lang="ts">
  // One action waiting for the user's answer (ADR-0012 §4): what, why, the risk, and the
  // scopes the policy offers. Nothing runs until the user picks one.
  import { core } from "../../core/client.svelte";
  import type { Approval, ApprovalPreviewDiff } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { argRows, label, RISK, scopeLabel } from "./format";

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
  // The last button is the main one: usually the smallest allowance. For working in an app it is
  // the whole task, because asking again for every click was what users gave up on (ADR-0066).
  const scopes = $derived(a.app_session ? a.scopes : [...a.scopes].reverse());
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
    <Icon name="shield" size={14} />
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
    {#if rows.length || a.app_session}
      <dl>
        {#if a.app_session}
          <dt>First step</dt><dd>{[label(a.tool), ...rows.map(([k, v]) => `${k}: ${v}`)].join(" · ")}</dd>
        {:else}
          {#each rows as [k, v]}
            <dt>{k}</dt><dd>{v}</dd>
          {/each}
        {/if}
      </dl>
    {/if}
    <div class="actions">
      <button class="ghost" disabled={sending} onclick={() => respond("reject")}>Reject</button>
      <!-- The allow answers stay together: wrapped, "Allow once" sat alone under Reject. -->
      <div class="allow">
        {#each scopes as s, i}
          {@const isPrimary = i === scopes.length - 1}
          <button
            class:primary={isPrimary && r.tone !== "dest"}
            class:danger={isPrimary && r.tone === "dest"}
            disabled={sending}
            onclick={() => respond("approve", s)}
          >
            {scopeLabel(s, a.app_session ? undefined : a.for_app || a.for_site)}
          </button>
        {/each}
      </div>
    </div>
  </div>
</div>

<style>
  .approval {
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-card);
  }
  .approval.tone-dest {
    border-color: var(--dest);
    box-shadow: 3px 3px 0 rgba(166, 61, 45, 0.26);
  }
  .ahead {
    display: flex; align-items: center; gap: 8px;
    padding: 8px 11px; color: #fff; background: var(--unk); font-size: 13px;
  }
  .title { min-width: 0; overflow-wrap: anywhere; }
  .tone-ok .ahead { background: var(--ok); }
  .tone-rev .ahead { background: var(--rev); }
  .tone-sens .ahead { background: var(--sens); }
  .tone-dest .ahead { background: var(--dest); }
  .risk {
    margin-left: auto; font-size: 10px; font-weight: 800; text-transform: uppercase;
    letter-spacing: 0.06em; background: rgba(0, 0, 0, 0.22); padding: 2px 7px; white-space: nowrap;
  }
  .abody { padding: 11px 12px 12px; display: flex; flex-direction: column; gap: 9px; }
  .model-badge {
    display: inline-flex; align-items: center; gap: 6px; align-self: flex-start; margin: 0; padding: 3px 8px;
    font-size: 11px; font-weight: 800; letter-spacing: 0.02em;
    background: var(--ok-soft); color: var(--ok); border: 2px solid var(--ok);
  }
  .model-badge.cloud {
    background: #1d3c68; color: #ffffff; border-color: #122645;
  }
  .why { margin: 0; font-size: 12.5px; color: var(--ink); line-height: 1.48; overflow-wrap: anywhere; }
  .preview {
    background: var(--paper); border: 2px solid var(--navy-border); font-size: 11.5px;
    display: flex; flex-direction: column;
  }
  .preview-head {
    display: flex; align-items: center; gap: 8px; padding: 4px 8px;
    background: var(--cream); border-bottom: 1px solid var(--line);
    font-size: 10.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em; color: var(--navy);
  }
  .preview-sum { margin-left: auto; text-transform: none; font-weight: 650; color: var(--muted); }
  .preview-files {
    list-style: none; margin: 0; padding: 6px 8px; display: flex; flex-direction: column; gap: 4px;
    max-height: 110px; overflow-y: auto;
  }
  .preview-files li { display: flex; align-items: baseline; gap: 6px; min-width: 0; flex-wrap: wrap; }
  .preview-files code {
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; color: var(--ink); overflow-wrap: anywhere;
  }
  .pkind {
    font-size: 9.5px; font-weight: 800; text-transform: uppercase; padding: 1px 5px;
    background: var(--cream); color: var(--navy); border: 1px solid var(--line-strong);
  }
  .pkind-deleted, .pkind-permanent { background: var(--dest-soft); color: var(--dest-ink); border-color: var(--dest); }
  .pkind-created { background: var(--ok-soft); color: var(--ok); border-color: var(--ok); }
  .pdetail { font-size: 11px; color: var(--muted); }
  .preview-diff {
    margin: 0; padding: 6px 8px; max-height: 140px; overflow: auto;
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; line-height: 1.4;
    background: var(--surface); border-top: 1px solid var(--line);
  }
  .dline { display: block; white-space: pre-wrap; overflow-wrap: anywhere; }
  .dline.add { background: var(--ok-soft); color: var(--ok); }
  .dline.del { background: var(--dest-soft); color: var(--dest-ink); }
  .egress {
    display: flex; align-items: flex-start; gap: 8px; margin: 0; padding: 7px 9px;
    font-size: 12px; line-height: 1.42; color: var(--navy);
    background: var(--warn-soft); border: 2px solid var(--gold); overflow-wrap: anywhere;
  }
  .egress :global(svg) { flex: none; margin-top: 2px; color: var(--warn-ink); }
  dl {
    margin: 0; display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 5px 12px;
    font-size: 12px; padding: 8px 10px; background: var(--paper); border: 2px solid var(--cream);
    max-height: 170px; overflow-y: auto;
  }
  dt { color: var(--muted); font-weight: 650; text-transform: capitalize; }
  dd {
    margin: 0; font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px; line-height: 1.45; overflow-wrap: anywhere; color: var(--ink);
  }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-top: 2px; }
  .actions button { padding: 5px 10px; min-height: 30px; }
  .allow { display: flex; gap: 6px; margin-left: auto; flex-wrap: wrap; justify-content: flex-end; }
</style>
