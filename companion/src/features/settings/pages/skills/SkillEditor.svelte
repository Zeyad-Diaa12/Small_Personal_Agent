<script lang="ts">
  // SKILL.md editor with front-matter help including metadata.triggers (ADR-0032, ADR-0079).
  import Icon from "../../../../ui/Icon.svelte";
  import { BODY_CAP, sanitizeFileName, sortSkillFiles } from "./skillsLogic";

  let {
    editing,
    saving,
    onTextChange,
    onSave,
    onCancel,
  }: {
    editing: { old: string | null; text: string; files: string[]; scripts: string[] };
    saving: boolean;
    onTextChange: (text: string) => void;
    onSave: () => void;
    onCancel: () => void;
  } = $props();

  const bodyChars = $derived.by(() => {
    const t = editing.text.replace(/^\uFEFF/, "");
    const m = /^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)\s*\r?\n?/.exec(t);
    return (m ? t.slice(m[0].length) : t).trim().length;
  });
  const sortedFiles = $derived(sortSkillFiles(editing.files, editing.scripts));
</script>

<section class="panel editor" aria-labelledby="skill-editor-heading">
  <div class="panel-top">
    <h2 id="skill-editor-heading">
      <Icon name="bolt" size={14} />
      {editing.old ? `Edit ${editing.old}` : "New skill"}
    </h2>
    <span class="mono">{bodyChars.toLocaleString()} characters of instructions</span>
  </div>
  <p class="note top">
    Keep the front matter between the <code>---</code> lines: <b>name</b> (lower-case letters, digits and hyphens) and
    <b>description</b> (what it does and when to use it; SPA reads this to pick the skill). You can also add
    <code>metadata:</code> / <code>triggers:</code> so SPA matches the phrases you use:
  </p>
  <pre class="help-example">metadata:
  triggers:
    - tidy up meeting notes
    - clean up call notes</pre>
  <textarea
    class="md"
    value={editing.text}
    oninput={(e) => onTextChange(e.currentTarget.value)}
    rows="16"
    spellcheck="false"
    aria-label="SKILL.md"
  ></textarea>
  {#if bodyChars > BODY_CAP}
    <p class="note warn">
      Long skill: SPA gets the first {BODY_CAP.toLocaleString()} characters at once and reads the rest in parts. Shorter skills work better with small models.
    </p>
  {/if}
  {#if sortedFiles.length}
    <div class="files">
      <b>Other files</b> <small>(read-only here; SPA reads them when the instructions point to them)</small>
      <ul class="tags">
        {#each sortedFiles as f (f.name)}
          <li class:script={f.script}>
            <bdi dir="ltr" class="exact-fname">{sanitizeFileName(f.name)}</bdi>{#if f.script} <small>(script)</small>{/if}
          </li>
        {/each}
      </ul>
    </div>
  {/if}
  <div class="row-end gap">
    <button type="button" class="ghost" onclick={onCancel}>Cancel</button>
    <button type="button" class="primary" onclick={onSave} disabled={saving}>
      {saving ? "Saving…" : "Save skill"}
    </button>
  </div>
</section>

<style>
  .editor {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .help-example {
    margin: 0;
    padding: 8px 10px;
    background: var(--paper);
    border: 1.5px solid var(--line);
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
    line-height: 1.45;
    color: var(--navy);
    overflow-x: auto;
  }
  .md {
    width: 100%;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 12px;
    line-height: 1.5;
    resize: vertical;
    min-height: 220px;
  }
  .note.warn {
    color: var(--warn-ink);
  }
  .files b {
    font-size: 12.5px;
  }
  .files small {
    color: var(--muted);
  }
  .exact-fname {
    white-space: pre-wrap;
  }
  .tags li.script {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .gap {
    gap: 8px;
    flex-wrap: wrap;
  }
  code {
    font-size: 12px;
  }
</style>
