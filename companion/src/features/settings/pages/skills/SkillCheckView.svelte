<script lang="ts">
  // "Check and trust" view for imported skills (ADR-0079).
  // Shows the exact text and file list returned by one `skills.get` / `skills.import` response.
  // "I trust this skill" sends that exact response's `digest` — never a freshly re-fetched one.
  import { onMount, tick } from "svelte";
  import Icon from "../../../../ui/Icon.svelte";
  import {
    canTrustSkill,
    countTextStats,
    hasChangedSinceTrusted,
    isImportedSkill,
    isTrustedSkill,
    sanitizeFileName,
    sanitizeSingleLine,
    sanitizeUntrustedText,
    sortSkillFiles,
    type SkillDetail,
  } from "./skillsLogic";

  let {
    skill,
    trustMarks,
    folderPath = "",
    busy = false,
    error = "",
    refusedCount = 0,
    onTrust,
    onClose,
  }: {
    skill: SkillDetail;
    trustMarks: Record<string, string>;
    folderPath?: string;
    busy?: boolean;
    error?: string;
    refusedCount?: number;
    onTrust: (name: string, digest: string, on: boolean) => void;
    onClose: () => void;
  } = $props();

  let headingEl = $state<HTMLElement | null>(null);
  let docEl = $state<HTMLElement | null>(null);
  let errorEl = $state<HTMLElement | null>(null);
  let lastHandledRefusal = 0;

  const imported = $derived(isImportedSkill(skill, trustMarks));
  const trusted = $derived(isTrustedSkill(skill, trustMarks));
  const changedSince = $derived(hasChangedSinceTrusted(skill, trustMarks));
  const trustable = $derived(canTrustSkill(skill));
  const sanitized = $derived(sanitizeUntrustedText(skill.text));
  const stats = $derived(countTextStats(skill.text));
  const sortedFiles = $derived(sortSkillFiles(skill.files, skill.scripts));
  const displayName = $derived(sanitizeSingleLine(skill.name, 100));

  $effect(() => {
    if (refusedCount > lastHandledRefusal) {
      lastHandledRefusal = refusedCount;
      void tick().then(() => {
        if (docEl) docEl.scrollTop = 0;
        headingEl?.focus();
      });
    } else if (error && refusedCount === 0 && errorEl) {
      errorEl.scrollIntoView({ block: "nearest" });
    }
  });

  function onKeyDown(e: KeyboardEvent): void {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onClose();
    }
  }

  onMount(() => {
    // Focus the heading so "I trust this skill" is never the first focused control.
    headingEl?.focus();
  });
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section class="panel check-view" aria-labelledby="skill-check-heading" onkeydown={onKeyDown}>
  <div class="panel-top">
    <div class="check-head">
      <h2 id="skill-check-heading" tabindex="-1" bind:this={headingEl}>
        <Icon name="shield" size={14} />
        <span dir="auto">Check and trust: {displayName}</span>
      </h2>
      <div class="chips">
        <span class="chip" class:dark={imported}>{imported ? "imported" : "yours"}</span>
        {#if imported}
          {#if error && refusedCount > 0}
    <p class="note err action-err" role="alert">{error}</p>
  {/if}

  {#if changedSince}
            <span class="chip warn">Changed since you trusted it</span>
          {:else if trusted}
            <span class="chip ok">Trusted</span>
          {:else}
            <span class="chip warn">Not checked yet</span>
          {/if}
        {/if}
        {#if skill.scripts.length}
          <span class="chip warn">runs scripts</span>
        {/if}
      </div>
    </div>
  </div>

  {#if error && refusedCount > 0}
    <p class="note err action-err" role="alert">{error}</p>
  {/if}

  {#if changedSince}
    <p class="note warn">
      This skill changed since you trusted it. Review the text and file list below before trusting it again.
    </p>
  {/if}

  {#if !trustable}
    <p class="note err" role="alert">
      A file in this skill can't be read, so it can't be trusted.
    </p>
  {/if}

  <p class="note top">
    Shown as plain text only. Control and direction characters are made visible so nothing can hide or rearrange text.
    Trusting lets the model see this skill's description in its list and follow its instructions like your own; scripts still ask every time.
  </p>

  {#if skill.triggers.length || skill.compatibility.trim() || skill.allowed_tools.length || skill.unknown_tools.length}
    <dl class="meta">
      {#if skill.triggers.length}
        <div>
          <dt>Triggers</dt>
          <dd>
            <ul class="tags">
              {#each skill.triggers as t, i (`${i}:${t}`)}
                <li dir="auto">{sanitizeSingleLine(t, 120)}</li>
              {/each}
            </ul>
          </dd>
        </div>
      {/if}
      {#if skill.compatibility.trim()}
        <div>
          <dt>Compatibility</dt>
          <dd dir="auto">{sanitizeSingleLine(skill.compatibility, 300)}</dd>
        </div>
      {/if}
      {#if skill.allowed_tools.length}
        <div>
          <dt>Allowed tools</dt>
          <dd>
            While it is in use, only these tools run:
            <span class="mono-list" dir="auto">{skill.allowed_tools.map((t) => sanitizeSingleLine(t, 80)).join(", ")}</span>
          </dd>
        </div>
      {/if}
      {#if skill.unknown_tools.length}
        <div class="warn-row">
          <dt>Unknown tools</dt>
          <dd class="warn-text">
            SPA doesn't have:
            <span class="mono-list" dir="auto">{skill.unknown_tools.map((t) => sanitizeSingleLine(t, 80)).join(", ")}</span>
          </dd>
        </div>
      {/if}
    </dl>
  {/if}

  <div class="doc-block">
    <div class="doc-bar">
      <b>SKILL.md</b>
      <span class="mono">{stats.chars.toLocaleString()} characters · {stats.lines.toLocaleString()} lines</span>
    </div>
    {#if sanitized.hiddenCount > 0}
      <p class="note warn hidden-note">
        {sanitized.hiddenCount === 1
          ? "1 hidden control or direction character is shown as [U+XXXX]."
          : `${sanitized.hiddenCount} hidden control or direction characters are shown as [U+XXXX].`}
      </p>
    {/if}
    <pre class="doc" aria-label="Full SKILL.md plain text" dir="auto" bind:this={docEl}>{sanitized.text}</pre>
  </div>

  <div class="files-block">
    <b>Other files ({sortedFiles.length})</b>
    {#if sortedFiles.length}
      <ul class="file-list">
        {#each sortedFiles as f (f.name)}
          <li class:script={f.script}>
            <span class="fname" dir="ltr"><bdi>{sanitizeFileName(f.name)}</bdi></span>
            {#if f.script}<span class="chip warn">script</span>{/if}
          </li>
        {/each}
      </ul>
      <p class="note">
        The contents of the other files are not shown here.
        {#if folderPath}
          Folder: <code class="folder-path">{folderPath}</code>
        {/if}
      </p>
    {:else}
      <p class="note">No other files in this skill folder.</p>
    {/if}
  </div>

  {#if error && refusedCount === 0}
    <p class="note err action-err" role="alert" bind:this={errorEl}>{error}</p>
  {/if}

  <div class="actions">
    <button type="button" class="ghost" onclick={onClose} disabled={busy}>
      Close
    </button>
    {#if imported && trusted}
      <button
        type="button"
        class="ghost"
        disabled={busy || !trustable}
        onclick={() => onTrust(skill.name, skill.digest, false)}
      >
        {busy ? "Updating…" : "Stop trusting"}
      </button>
    {:else if imported}
      <button
        type="button"
        class="primary"
        disabled={busy || !trustable}
        onclick={() => onTrust(skill.name, skill.digest, true)}
      >
        {busy ? "Saving…" : "I trust this skill"}
      </button>
    {/if}
  </div>
</section>

<style>
  .check-view {
    display: flex;
    flex-direction: column;
    gap: 12px;
    border-color: var(--navy);
  }
  .check-head {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }
  .check-head h2 {
    margin: 0;
  }
  .check-head h2:focus {
    outline: 2px solid var(--gold);
    outline-offset: 2px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }
  .note.err {
    color: var(--dest);
  }
  .action-err {
    margin: 0;
    padding: 8px 10px;
    background: var(--dest-soft);
    border: 1.5px solid var(--dest);
    font-weight: 600;
  }
  .note.warn {
    color: var(--warn-ink);
  }
  .meta {
    margin: 0;
    padding: 10px 12px;
    background: var(--paper);
    border: 2px solid var(--line);
    display: grid;
    gap: 8px;
  }
  .meta > div {
    display: grid;
    grid-template-columns: 112px minmax(0, 1fr);
    gap: 6px 12px;
    align-items: baseline;
    font-size: 12.5px;
  }
  .meta dt {
    font-weight: 700;
    color: var(--navy);
  }
  .meta dd {
    margin: 0;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .meta :global(ul.tags) {
    margin: 0;
  }
  .mono-list {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
  }
  .warn-text {
    color: var(--warn-ink);
    font-weight: 600;
  }
  .doc-block {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .doc-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    font-size: 12.5px;
    color: var(--navy);
  }
  .hidden-note {
    margin: 0;
  }
  .doc {
    margin: 0;
    padding: 10px 12px;
    max-height: 320px;
    overflow: auto;
    background: var(--surface-raised);
    border: 2px solid var(--line-strong);
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 12px;
    line-height: 1.5;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    color: var(--ink);
  }
  .doc:focus-visible {
    outline: 2px solid var(--gold);
    outline-offset: 2px;
  }
  .files-block {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 12.5px;
  }
  .file-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 180px;
    overflow: auto;
  }
  .file-list li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 5px 8px;
    background: var(--paper);
    border: 1.5px solid var(--line);
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
  }
  .file-list li.script {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .fname {
    min-width: 0;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
    unicode-bidi: isolate;
  }
  .folder-path {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
    overflow-wrap: anywhere;
  }
  .actions {
    display: flex;
    justify-content: flex-end;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 4px;
    border-top: 2px solid var(--cream);
  }
  @container page (max-width: 480px) {
    .meta > div {
      grid-template-columns: minmax(0, 1fr);
    }
    .actions {
      justify-content: flex-start;
    }
  }
</style>
