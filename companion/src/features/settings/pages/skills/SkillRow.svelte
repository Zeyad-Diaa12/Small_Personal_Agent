<script lang="ts">
  // One skill row in the Skills list: folded to 1-2 lines by default, with full status,
  // triggers, compatibility, allowed/unknown tools, files, and routine bridge on demand (ADR-0079).
  import Icon from "../../../../ui/Icon.svelte";
  import Switch from "../../controls/Switch.svelte";
  import {
    formatBytes,
    hasChangedSinceTrusted,
    isImportedSkill,
    isTrustedSkill,
    isUnreadableDigest,
    sanitizeFileName,
    sanitizeSingleLine,
    skillStatusInfo,
    sortSkillFiles,
    type SkillItem,
    type SkillStat,
  } from "./skillsLogic";

  let {
    skill,
    trustMarks,
    stat,
    historyCount = 0,
    editingOpen = false,
    expanded = false,
    deleting = false,
    routineOpen = false,
    allowedFolders = [],
    routineFolder = "",
    routineGlob = "",
    routineDest = "",
    routineStepsJson = "",
    routineSaving = false,
    routineError = "",
    onToggle,
    onToggleExpand,
    onCheck,
    onStopTrust,
    onEdit,
    onRevert,
    onAskDelete,
    onCancelDelete,
    onConfirmDelete,
    onOpenRoutine,
    onCloseRoutine,
    onRoutineChange,
    onFillMovePreset,
    onSubmitRoutine,
  }: {
    skill: SkillItem;
    trustMarks: Record<string, string>;
    stat?: SkillStat;
    historyCount?: number;
    editingOpen?: boolean;
    expanded?: boolean;
    deleting?: boolean;
    routineOpen?: boolean;
    allowedFolders?: string[];
    routineFolder?: string;
    routineGlob?: string;
    routineDest?: string;
    routineStepsJson?: string;
    routineSaving?: boolean;
    routineError?: string;
    onToggle: (on: boolean) => void;
    onToggleExpand: () => void;
    onCheck: () => void;
    onStopTrust: () => void;
    onEdit: () => void;
    onRevert: () => void;
    onAskDelete: () => void;
    onCancelDelete: () => void;
    onConfirmDelete: () => void;
    onOpenRoutine: () => void;
    onCloseRoutine: () => void;
    onRoutineChange: (patch: Partial<{ folder: string; glob: string; dest: string; stepsJson: string }>) => void;
    onFillMovePreset: () => void;
    onSubmitRoutine: () => void;
  } = $props();

  const imported = $derived(isImportedSkill(skill, trustMarks));
  const trusted = $derived(isTrustedSkill(skill, trustMarks));
  const changedSince = $derived(hasChangedSinceTrusted(skill, trustMarks));
  const unreadable = $derived(isUnreadableDigest(skill));
  const status = $derived(skillStatusInfo(skill, trustMarks));
  const displayName = $derived(sanitizeSingleLine(skill.name, 80));
  const displayDesc = $derived(sanitizeSingleLine(skill.description, 320));
  const sortedFiles = $derived(sortSkillFiles(skill.files, skill.scripts));
  const showSeparateTrustChip = $derived(
    imported &&
      ((skill.not_listed !== "not_trusted" && !trusted) ||
        (trusted && skill.not_listed !== "not_trusted")),
  );
  const detailsId = $derived(`skill-details-${skill.name}`);
</script>

<section class="panel skill" class:off={!skill.enabled}>
  <div class="row">
    <Switch on={skill.enabled} set={onToggle} label={`Use ${displayName}`} />
    <div class="main">
      <div class="title">
        <b dir="auto">{displayName}</b>
        <span class="chip" class:ok={status.tone === "ok"} class:warn={status.tone === "warn"}>
          {status.label}
        </span>
        {#if showSeparateTrustChip}
          {#if changedSince}
            <span class="chip warn">Changed since you trusted it</span>
          {:else if trusted}
            <span class="chip ok">Trusted</span>
          {:else}
            <span class="chip warn">Imported, not checked yet</span>
          {/if}
        {/if}
        {#if unreadable}
          <span class="chip bad">Unreadable</span>
        {/if}
        {#if skill.scripts.length}<span class="chip warn">scripts</span>{/if}
        {#if skill.unknown_tools.length}<span class="chip warn">unknown tools</span>{/if}
        {#if stat?.needs_review}<span class="chip warn">review</span>{/if}
        <span class="mono">{formatBytes(skill.size)}</span>
      </div>
      {#if !expanded}
        <p class="desc" dir="auto">{displayDesc}</p>
      {/if}
    </div>
    <div class="btns">
      {#if imported && !trusted}
        <button type="button" class="ghost accent" onclick={onCheck} disabled={editingOpen}>
          Check and trust
        </button>
      {/if}
      <button
        type="button"
        class="ghost"
        aria-expanded={expanded}
        aria-controls={detailsId}
        onclick={onToggleExpand}
      >
        {expanded ? "Hide" : "Details"}
      </button>
      {#if deleting}
        <button type="button" class="danger" onclick={onConfirmDelete}>Delete for good</button>
        <button type="button" class="ghost" onclick={onCancelDelete}>Keep</button>
      {:else}
        <button
          type="button"
          class="ghost icon"
          aria-label={`Delete ${displayName}`}
          title="Delete"
          disabled={editingOpen}
          onclick={onAskDelete}
        >
          <Icon name="trash" size={12} />
        </button>
      {/if}
    </div>
  </div>

  {#if expanded}
    <div class="details" id={detailsId}>
      <p class="full-desc" dir="auto">{sanitizeSingleLine(skill.description, 1024)}</p>
      <p class="note status-detail" class:warn={status.tone === "warn"}>
        {status.detail}
      </p>
      {#if unreadable}
        <p class="note err">
          A file in this skill can't be read, so it can't be trusted.
        </p>
      {:else if changedSince && skill.not_listed !== "not_trusted"}
        <p class="note warn">
          This skill changed since you trusted it. Check and trust it again if you still want to use it.
        </p>
      {/if}

      <dl class="meta">
        <div>
          <dt>Source</dt>
          <dd>{imported ? "Imported" : "Yours"}</dd>
        </div>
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
          <div>
            <dt>Unknown tools</dt>
            <dd class="warn-text">
              SPA doesn't have:
              <span class="mono-list" dir="auto">{skill.unknown_tools.map((t) => sanitizeSingleLine(t, 80)).join(", ")}</span>
            </dd>
          </div>
        {/if}
        {#if sortedFiles.length}
          <div>
            <dt>Other files</dt>
            <dd>
              <ul class="tags">
                {#each sortedFiles as f (f.name)}
                  <li class:script={f.script}>
                    <bdi dir="ltr" class="exact-fname">{sanitizeFileName(f.name)}</bdi>{#if f.script} <small>(script)</small>{/if}
                  </li>
                {/each}
              </ul>
            </dd>
          </div>
        {/if}
        {#if stat}
          <div>
            <dt>Runs</dt>
            <dd>
              {stat.uses} used · {stat.successes} succeeded · {stat.failures} failed
              {#if stat.needs_review}
                <span class="warn-text"> — failed {stat.recent_failures} recent runs, review</span>
              {/if}
            </dd>
          </div>
        {/if}
      </dl>

      <div class="detail-btns">
        {#if imported && trusted}
          <button type="button" class="ghost" onclick={onCheck} disabled={editingOpen}>
            View SKILL.md
          </button>
          <button type="button" class="ghost" onclick={onStopTrust} disabled={unreadable || editingOpen}>
            Stop trusting
          </button>
        {/if}
        <button type="button" class="ghost" onclick={onEdit} disabled={editingOpen}>Edit</button>
        {#if historyCount > 0}
          <button
            type="button"
            class="ghost"
            disabled={editingOpen}
            onclick={onRevert}
            title="Revert to previous version before patch"
          >
            Revert
          </button>
        {/if}
        {#if skill.enabled}
          <button
            type="button"
            class="ghost"
            onclick={onOpenRoutine}
            disabled={editingOpen}
            title="Create a separate structured routine proposal from this enabled skill"
          >
            {routineOpen ? "Close routine" : "Save as routine"}
          </button>
        {/if}
      </div>
    </div>
  {/if}

  {#if routineOpen}
    <div class="routine-bridge">
      <p class="note top">
        Creates a separate structured routine proposal in Automations. Skills stay Markdown prompts; this routine only runs after dry-run rehearsal and explicit Act approval.
      </p>
      {#if allowedFolders.length > 0}
        <div class="folder-picks" role="group" aria-label="Allowed folders">
          {#each allowedFolders as dir (dir)}
            <button
              type="button"
              class="fchip"
              class:on={routineFolder.trim() === dir}
              onclick={() => onRoutineChange({ folder: dir })}
              title={dir}
            >
              {dir.split(/[\\/]/).filter(Boolean).pop() || dir}
            </button>
          {/each}
        </div>
      {/if}
      <div class="rb-grid">
        <label>
          <span>Watched folder</span>
          <input
            value={routineFolder}
            oninput={(e) => onRoutineChange({ folder: e.currentTarget.value })}
            placeholder="Folder inside allowed folders"
            aria-label="Watched folder path"
          />
        </label>
        <label>
          <span>File pattern <small>(optional)</small></span>
          <input
            value={routineGlob}
            oninput={(e) => onRoutineChange({ glob: e.currentTarget.value })}
            placeholder="*.pdf"
            aria-label="Optional file pattern"
          />
        </label>
      </div>
      <div class="rb-preset">
        <input
          value={routineDest}
          oninput={(e) => onRoutineChange({ dest: e.currentTarget.value })}
          placeholder="Same-volume move destination inside allowed folders"
          aria-label="Move destination folder"
        />
        <button type="button" class="ghost" disabled={!routineDest.trim()} onclick={onFillMovePreset}>
          Fill move step
        </button>
      </div>
      <details class="rb-adv">
        <summary>Advanced: routine steps JSON</summary>
        <textarea
          rows="4"
          class="md"
          value={routineStepsJson}
          oninput={(e) => onRoutineChange({ stepsJson: e.currentTarget.value })}
          aria-label="Routine steps JSON"
        ></textarea>
      </details>
      {#if routineError}<p class="note err" role="alert">{routineError}</p>{/if}
      <div class="row-end gap">
        <button type="button" class="ghost" onclick={onCloseRoutine}>Cancel</button>
        <button
          type="button"
          class="primary"
          disabled={routineSaving || !routineFolder.trim()}
          onclick={onSubmitRoutine}
        >
          {routineSaving ? "Creating…" : "Create routine proposal"}
        </button>
      </div>
    </div>
  {/if}
</section>

<style>
  .skill {
    padding: 11px 14px;
  }
  .skill.off {
    background: var(--paper);
  }
  .row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: 12px;
    align-items: start;
  }
  .main {
    min-width: 0;
  }
  .title {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .title b {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 13px;
    color: var(--navy);
    overflow-wrap: anywhere;
  }
  .desc {
    margin: 5px 0 0;
    font-size: 12px;
    color: var(--muted);
    line-height: 1.45;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .btns {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
    align-items: center;
  }
  .accent {
    border-color: var(--navy);
    color: var(--navy);
    font-weight: 700;
  }
  .icon {
    padding: 6px 8px;
  }
  .danger {
    background: var(--dest);
    color: #fff;
    border-color: var(--dest);
  }
  .details {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 2px solid var(--cream);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .full-desc {
    margin: 0;
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .status-detail {
    margin: 0;
  }
  .note.warn {
    color: var(--warn-ink);
  }
  .note.err {
    color: var(--dest);
  }
  .meta {
    margin: 0;
    padding: 8px 10px;
    background: var(--paper);
    border: 1.5px solid var(--line);
    display: grid;
    gap: 6px;
  }
  .meta > div {
    display: grid;
    grid-template-columns: 104px minmax(0, 1fr);
    gap: 4px 10px;
    align-items: baseline;
    font-size: 12px;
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
  .exact-fname {
    white-space: pre-wrap;
  }
  .tags li.script {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .mono-list {
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11.5px;
  }
  .warn-text {
    color: var(--warn-ink);
    font-weight: 600;
  }
  .detail-btns {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .routine-bridge {
    margin-top: 10px;
    padding: 12px;
    background: var(--paper);
    border: 2px solid var(--navy);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .routine-bridge .md {
    width: 100%;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 12px;
    line-height: 1.5;
    resize: vertical;
    min-height: 90px;
    margin-top: 6px;
  }
  .folder-picks {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }
  .fchip {
    min-height: 24px !important;
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 650;
    background: var(--surface-raised);
    border: 1.5px solid var(--line-strong);
    color: var(--navy);
    box-shadow: none;
  }
  .fchip.on {
    background: var(--navy);
    border-color: var(--navy);
    color: var(--cream);
  }
  .rb-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(120px, 180px);
    gap: 8px;
  }
  .rb-preset {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  .rb-preset input {
    flex: 1 1 200px;
    min-width: 0;
  }
  .rb-adv {
    border: 1.5px solid var(--line);
    background: var(--surface-raised);
    padding: 6px 10px;
  }
  .rb-adv summary {
    cursor: pointer;
    font-size: 12px;
    font-weight: 700;
    color: var(--navy);
  }
  .gap {
    gap: 8px;
    flex-wrap: wrap;
  }
  @container page (max-width: 600px) {
    .row {
      grid-template-columns: auto minmax(0, 1fr);
    }
    .btns {
      grid-column: 2;
      justify-content: flex-start;
    }
    .rb-grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }
  @container page (max-width: 440px) {
    .meta > div {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
