<script lang="ts">
  // Quarantined skill drafts awaiting user review (ADR-0048).
  import Icon from "../../../../ui/Icon.svelte";
  import { sanitizeSingleLine, sanitizeUntrustedText, type SkillDraft } from "./skillsLogic";

  let {
    drafts,
    onApprove,
    onDismiss,
  }: {
    drafts: SkillDraft[];
    onApprove: (id: string) => void;
    onDismiss: (id: string) => void;
  } = $props();
</script>

<section class="panel drafts">
  <h2><Icon name="bolt" size={14} /> Drafts awaiting your approval ({drafts.length})</h2>
  <p class="note top">
    Drafts live in <code>skills/_drafts/</code> and never run until you approve them. Auto-drafted skills are Markdown-only.
  </p>
  {#each drafts as d (d.id)}
    <div class="draft-card">
      <div class="title">
        <b dir="auto">{sanitizeSingleLine(d.name, 80)}</b>
        <span class="chip">{d.kind === "patch" ? "patch" : "new draft"}</span>
        {#if d.tainted}<span class="chip warn">read outside content</span>{/if}
      </div>
      <p class="desc" dir="auto">{sanitizeSingleLine(d.description || d.reason, 400)}</p>
      {#if d.warnings?.length}<p class="note warn">{d.warnings.join(" ")}</p>{/if}
      <details class="draft-preview">
        <summary>{d.kind === "patch" && d.diff ? "View diff" : "Preview SKILL.md"}</summary>
        <pre dir="auto">{sanitizeUntrustedText(d.kind === "patch" && d.diff ? d.diff : d.text).text}</pre>
      </details>
      <div class="btns">
        <button type="button" class="primary" onclick={() => onApprove(d.id)}>
          {d.kind === "patch" ? "Apply patch" : "Save & Enable"}
        </button>
        <button type="button" class="ghost" onclick={() => onDismiss(d.id)}>Dismiss</button>
      </div>
    </div>
  {/each}
</section>

<style>
  .drafts {
    display: flex;
    flex-direction: column;
    gap: 10px;
    border-color: var(--gold);
  }
  .draft-card {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 12px;
    background: var(--paper);
    border: 2px solid var(--line);
  }
  .title {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .title b {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 13px;
    color: var(--navy);
    overflow-wrap: anywhere;
  }
  .desc {
    margin: 0;
    font-size: 12.5px;
    color: var(--muted);
    line-height: 1.45;
  }
  .note.warn {
    color: var(--warn-ink);
  }
  .draft-preview summary {
    cursor: pointer;
    font-weight: 700;
    font-size: 12px;
    color: var(--navy);
  }
  .draft-preview pre {
    margin: 6px 0 0;
    padding: 8px 10px;
    background: var(--surface-raised);
    border: 2px solid var(--line);
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: 200px;
    overflow: auto;
  }
  .btns {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
</style>
