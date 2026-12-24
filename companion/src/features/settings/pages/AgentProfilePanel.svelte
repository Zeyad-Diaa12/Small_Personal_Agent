<script lang="ts">
  // Settings > Desktop & Apps > Browser > Agent profile (ADR-0077).
  // Kept separate from the Settings Save bar: this profile lives in its own encrypted file
  // and saves only through `web_profile.save` / `web_profile.clear`.
  import { onMount, tick } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { WebProfileSnapshot } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import {
    DETAIL_FIELDS,
    MAX_ANSWERS,
    MAX_CHARS,
    clearStashedDraft,
    cloneDraft,
    emptyDraft,
    fromServerProfile,
    hasAnyProfileData,
    isDraftDirty,
    mapSaveError,
    needsSeparateNameFields,
    prepareSavePayload,
    splitNamePreview,
    stashDraft,
    takeStashedDraft,
    type DetailFieldDef,
    type DetailKey,
    type ProfileDraft,
  } from "../webProfile";

  let loading = $state(true);
  let loadError = $state("");
  let available = $state(true);
  let unreadable = $state(false);
  let unavailableReason = $state("");
  let revision = $state("");

  let saved = $state<ProfileDraft>(emptyDraft());
  let draft = $state<ProfileDraft>(emptyDraft());
  let nextRowId = 1;
  let showSeparateNames = $state(false);

  let saving = $state(false);
  let clearing = $state(false);
  let confirmDelete = $state(false);
  let conflict = $state(false);
  let conflictMessage = $state("");
  let savedBanner = $state(false);
  let savedTimer: ReturnType<typeof setTimeout> | undefined;

  let formError = $state("");
  let fieldErrors = $state<Partial<Record<DetailKey, string>>>({});
  let answerErrors = $state<Record<number, string>>({});

  let loadedOnce = false;
  let wasConnected = false;

  const dirty = $derived(isDraftDirty(draft, saved));
  const hasSavedData = $derived(hasAnyProfileData(saved));
  const namePreview = $derived(splitNamePreview(draft.details.full_name));
  const separateNamesOpen = $derived(showSeparateNames || needsSeparateNameFields(draft));
  const fullNameIsTwoWords = $derived(namePreview !== null && !draft.details.given_name.trim() && !draft.details.family_name.trim());
  const canAddAnswer = $derived(draft.answers.length < MAX_ANSWERS);

  const contactMain = DETAIL_FIELDS.filter((f) => f.group === "contact" && f.key !== "given_name" && f.key !== "family_name");
  const givenField = DETAIL_FIELDS.find((f) => f.key === "given_name")!;
  const familyField = DETAIL_FIELDS.find((f) => f.key === "family_name")!;
  const addressFields = DETAIL_FIELDS.filter((f) => f.group === "address");
  const otherFields = DETAIL_FIELDS.filter((f) => f.group === "other");

  function snapshotPlain(source: ProfileDraft): ProfileDraft {
    return cloneDraft($state.snapshot(source));
  }

  function applySnapshot(snap: WebProfileSnapshot): void {
    clearStashedDraft();
    available = Boolean(snap.available);
    unreadable = Boolean(snap.unreadable);
    unavailableReason = snap.reason ?? "";
    revision = snap.revision ?? "";
    const parsed = fromServerProfile(snap);
    nextRowId = parsed.answers.reduce((m, r) => Math.max(m, r.id), 0) + 1;
    saved = cloneDraft(parsed);
    draft = cloneDraft(parsed);
    showSeparateNames = needsSeparateNameFields(parsed);
    conflict = false;
    conflictMessage = "";
    confirmDelete = false;
    clearErrors();
  }

  function clearErrors(): void {
    formError = "";
    fieldErrors = {};
    answerErrors = {};
  }

  async function focusFirstError(field?: DetailKey, answerRowId?: number, message = ""): Promise<void> {
    if (field === "given_name" || field === "family_name") {
      showSeparateNames = true;
    }
    await tick();
    let id = "";
    if (field) {
      id = `wp-${field}`;
    } else if (answerRowId !== undefined) {
      const row = draft.answers.find((r) => r.id === answerRowId);
      const focusLabel = !row?.label.trim() || /label/i.test(message);
      id = focusLabel ? `wp-ans-l-${answerRowId}` : `wp-ans-v-${answerRowId}`;
    }
    if (!id) return;
    const el = document.getElementById(id);
    if (el) {
      el.scrollIntoView({ block: "center" });
      el.focus();
    }
  }

  async function load(): Promise<void> {
    loading = true;
    loadError = "";
    try {
      const snap = await core.request<WebProfileSnapshot>("web_profile.get");
      applySnapshot(snap);
    } catch (err) {
      loadError = String((err as Error)?.message ?? err);
    } finally {
      loading = false;
    }
  }

  // Restore any unsaved in-memory draft on mount; otherwise load once from the core.
  // On reconnect after a drop, reload only when nothing is unsaved so typed edits survive.
  $effect(() => {
    const nowConnected = core.connected;
    if (!loadedOnce) {
      const cached = takeStashedDraft();
      if (cached) {
        loadedOnce = true;
        wasConnected = nowConnected;
        available = true;
        unreadable = false;
        unavailableReason = "";
        revision = cached.revision;
        nextRowId = cached.nextRowId;
        saved = cloneDraft(cached.saved);
        draft = cloneDraft(cached.draft);
        showSeparateNames = cached.showSeparateNames;
        loading = false;
        return;
      }
      if (nowConnected) {
        loadedOnce = true;
        wasConnected = true;
        void load();
      }
      return;
    }
    if (nowConnected && !wasConnected && !dirty) {
      void load();
    }
    wasConnected = nowConnected;
  });

  onMount(() => {
    return () => {
      clearTimeout(savedTimer);
      if (available && !unreadable && isDraftDirty($state.snapshot(draft), $state.snapshot(saved))) {
        stashDraft({
          draft: snapshotPlain(draft),
          saved: snapshotPlain(saved),
          revision,
          nextRowId,
          showSeparateNames,
        });
      } else {
        clearStashedDraft();
      }
      draft = emptyDraft();
      saved = emptyDraft();
      revision = "";
    };
  });

  function onDetailInput(key: DetailKey, value: string): void {
    draft.details[key] = value;
    savedBanner = false;
    if (fieldErrors[key]) {
      const next = { ...fieldErrors };
      delete next[key];
      fieldErrors = next;
    }
    if (formError) formError = "";
  }

  function onAnswerInput(rowId: number, part: "label" | "value", value: string): void {
    const row = draft.answers.find((r) => r.id === rowId);
    if (!row) return;
    row[part] = value;
    savedBanner = false;
    if (answerErrors[rowId]) {
      const next = { ...answerErrors };
      delete next[rowId];
      answerErrors = next;
    }
    if (formError) formError = "";
  }

  function addAnswer(): void {
    if (!canAddAnswer) return;
    draft.answers = [...draft.answers, { id: nextRowId++, label: "", value: "" }];
    savedBanner = false;
  }

  function removeAnswer(rowId: number): void {
    draft.answers = draft.answers.filter((r) => r.id !== rowId);
    if (answerErrors[rowId]) {
      const next = { ...answerErrors };
      delete next[rowId];
      answerErrors = next;
    }
    savedBanner = false;
    if (formError) formError = "";
  }

  function discard(): void {
    clearStashedDraft();
    draft = snapshotPlain(saved);
    showSeparateNames = needsSeparateNameFields(draft);
    confirmDelete = false;
    conflict = false;
    conflictMessage = "";
    clearErrors();
  }

  async function save(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (saving || conflict || !available || !core.connected) return;
    clearErrors();
    savedBanner = false;

    const prepared = prepareSavePayload($state.snapshot(draft));
    const firstField = DETAIL_FIELDS.find((f) => prepared.fieldErrors[f.key])?.key;
    const firstRowId = draft.answers.find((r) => prepared.answerErrors[r.id])?.id;
    if (prepared.formError || firstField || firstRowId !== undefined) {
      formError = prepared.formError;
      fieldErrors = prepared.fieldErrors;
      answerErrors = prepared.answerErrors;
      await focusFirstError(firstField, firstRowId, firstRowId !== undefined ? prepared.answerErrors[firstRowId] : "");
      return;
    }

    saving = true;
    try {
      const snap = await core.request<WebProfileSnapshot>("web_profile.save", {
        details: prepared.details,
        answers: prepared.answers,
        revision,
      });
      applySnapshot(snap);
      savedBanner = true;
      clearTimeout(savedTimer);
      savedTimer = setTimeout(() => {
        savedBanner = false;
      }, 2800);
    } catch (err) {
      const mapped = mapSaveError(String((err as Error)?.message ?? err), prepared.sentAnswerRowIds);
      if ("conflict" in mapped) {
        conflict = true;
        conflictMessage = mapped.message;
      } else if ("field" in mapped) {
        fieldErrors = { ...fieldErrors, [mapped.field]: mapped.message };
        await focusFirstError(mapped.field);
      } else if ("answerRowId" in mapped) {
        answerErrors = { ...answerErrors, [mapped.answerRowId]: mapped.message };
        await focusFirstError(undefined, mapped.answerRowId, mapped.message);
      } else {
        formError = mapped.form;
      }
    } finally {
      saving = false;
    }
  }

  async function clearProfile(): Promise<void> {
    if (clearing || !core.connected) return;
    clearing = true;
    clearErrors();
    savedBanner = false;
    try {
      const snap = await core.request<WebProfileSnapshot>("web_profile.clear");
      applySnapshot(snap);
    } catch (err) {
      formError = String((err as Error)?.message ?? err);
    } finally {
      clearing = false;
    }
  }
</script>

{#snippet detailInput(def: DetailFieldDef, wide = false)}
  {@const err = fieldErrors[def.key]}
  {@const id = `wp-${def.key}`}
  <label class="pf-label" class:wide for={id}>
    <span>{def.label}</span>
    <input
      {id}
      type={def.inputType}
      value={draft.details[def.key]}
      placeholder={def.placeholder}
      maxlength={MAX_CHARS}
      dir={def.dir ?? "auto"}
      autocomplete="off"
      aria-invalid={err ? "true" : undefined}
      aria-describedby={err ? `${id}-err` : undefined}
      oninput={(e) => onDetailInput(def.key, e.currentTarget.value)}
    />
    {#if err}
      <small id={`${id}-err`} class="err" role="alert">{err}</small>
    {/if}
  </label>
{/snippet}

<section class="panel wp" aria-labelledby="wp-title">
  <div class="wp-head">
    <h2 id="wp-title"><Icon name="person" size={14} /> Agent profile</h2>
    <span class="wp-sub">Used when SPA fills in websites</span>
  </div>

  {#if loading}
    <p class="note top" role="status">Loading profile…</p>
  {:else if loadError}
    <div class="callout error" role="alert">
      <span class="glyph" aria-hidden="true">!</span>
      <span>{loadError}</span>
      <button type="button" class="ghost" onclick={() => load()}>Try again</button>
    </div>
  {:else if unreadable}
    <div class="callout error" role="alert">
      <span class="glyph" aria-hidden="true">!</span>
      <span>{unavailableReason || "The saved profile can't be read. Clear it to start again."}</span>
    </div>
    {#if formError}<p class="note err" role="alert">{formError}</p>{/if}
    <div class="wp-clear-only">
      <button type="button" class="danger" disabled={clearing || !core.connected} onclick={() => clearProfile()}>
        {clearing ? "Clearing…" : "Clear and start again"}
      </button>
    </div>
  {:else if !available}
    <div class="callout warn" role="status">
      <span class="glyph" aria-hidden="true">i</span>
      <span>{unavailableReason || "SPA can't keep this profile on this computer right now."}</span>
    </div>
  {:else}
    <p class="note top">
      SPA fills these in itself. The model only sees names such as “(your email)”, and SPA asks before the first time on a site in each task.
    </p>
    <p class="note help">
      Common words, such as a city or a first name, stay readable when a page shows them itself.
    </p>

    <form class="wp-form" onsubmit={save} novalidate>
      <fieldset class="wp-group">
        <legend>Contact</legend>
        <div class="wp-grid">
          {@render detailInput(contactMain[0], true)}
          {#if fullNameIsTwoWords && !showSeparateNames && namePreview}
            <div class="split-hint wide">
              <span>First name: <b dir="auto">{namePreview.given_name}</b> · Last name: <b dir="auto">{namePreview.family_name}</b></span>
              <button type="button" class="textbtn" onclick={() => (showSeparateNames = true)}>Edit separately</button>
            </div>
          {:else if separateNamesOpen}
            <div class="separate-names wide">
              <div class="wp-grid two">
                {@render detailInput(givenField)}
                {@render detailInput(familyField)}
              </div>
              <small class="muted">Forms often ask for these separately.</small>
            </div>
          {/if}
          {#each contactMain.slice(1) as def (def.key)}
            {@render detailInput(def)}
          {/each}
        </div>
      </fieldset>

      <fieldset class="wp-group">
        <legend>Address</legend>
        <div class="wp-grid addr">
          {#each addressFields as def (def.key)}
            {@render detailInput(def)}
          {/each}
        </div>
      </fieldset>

      <fieldset class="wp-group">
        <legend>Other</legend>
        <div class="wp-grid two">
          {#each otherFields as def (def.key)}
            {@render detailInput(def)}
          {/each}
        </div>
      </fieldset>

      <fieldset class="wp-group">
        <legend>Your own answers <span class="legend-note">(SPA asks every time)</span></legend>
        <p class="note top answer-note">
          The model sees the <b>labels</b>, not the answers, so a cloud model gets the labels too.
        </p>

        {#if draft.answers.length > 0}
          <div class="answers" role="list" aria-label="Your own answers">
            {#each draft.answers as row, idx (row.id)}
              {@const err = answerErrors[row.id]}
              {@const lId = `wp-ans-l-${row.id}`}
              {@const vId = `wp-ans-v-${row.id}`}
              <div class="answer-row" role="listitem">
                <div class="answer-cols">
                  <label class="pf-label" for={lId}>
                    <span>Label</span>
                    <input
                      id={lId}
                      type="text"
                      value={row.label}
                      placeholder="Student number"
                      maxlength={MAX_CHARS}
                      dir="auto"
                      autocomplete="off"
                      aria-invalid={err ? "true" : undefined}
                      aria-describedby={err ? `wp-ans-err-${row.id}` : undefined}
                      oninput={(e) => onAnswerInput(row.id, "label", e.currentTarget.value)}
                    />
                  </label>
                  <label class="pf-label" for={vId}>
                    <span>Answer</span>
                    <input
                      id={vId}
                      type="text"
                      value={row.value}
                      placeholder="12345"
                      maxlength={MAX_CHARS}
                      dir="auto"
                      autocomplete="off"
                      aria-invalid={err ? "true" : undefined}
                      aria-describedby={err ? `wp-ans-err-${row.id}` : undefined}
                      oninput={(e) => onAnswerInput(row.id, "value", e.currentTarget.value)}
                    />
                  </label>
                  <button
                    type="button"
                    class="ghost rm-btn"
                    aria-label={`Remove answer ${idx + 1}${row.label.trim() ? `: ${row.label.trim()}` : ""}`}
                    title="Remove"
                    onclick={() => removeAnswer(row.id)}
                  >
                    <Icon name="close" size={11} />
                  </button>
                </div>
                {#if err}
                  <small id={`wp-ans-err-${row.id}`} class="err" role="alert">{err}</small>
                {/if}
              </div>
            {/each}
          </div>
        {/if}

        <div class="answer-bar">
          <button type="button" class="ghost" disabled={!canAddAnswer} onclick={addAnswer}>
            <Icon name="plus" size={11} /> Add
          </button>
          <span class="ans-count">{draft.answers.length} / {MAX_ANSWERS}{!canAddAnswer ? " · Limit reached" : ""}</span>
        </div>
      </fieldset>

      <p class="never-note">
        Never put passwords or card numbers here. SPA leaves those fields to you.
      </p>

      {#if conflict}
        <div class="callout warn wp-conflict" role="alert">
          <span class="glyph" aria-hidden="true">!</span>
          <span>{conflictMessage || "The profile was changed in another window. Open it again first."} Loading again drops what you typed here.</span>
          <button type="button" class="ghost" onclick={() => load()}>Load again</button>
        </div>
      {/if}

      {#if formError}
        <p class="note err" role="alert">{formError}</p>
      {/if}

      <div class="wp-foot">
        <div class="wp-state">
          {#if confirmDelete}
            <span class="del-prompt" role="alert">Delete all saved details and own answers?</span>
          {:else if dirty}
            <span class="unsaved" role="status"><span class="dirty-dot" aria-hidden="true"></span>Unsaved changes</span>
          {:else if savedBanner}
            <span class="saved-ok" role="status"><Icon name="check" size={12} /> Saved</span>
          {/if}
        </div>
        <div class="wp-actions">
          {#if confirmDelete}
            <button type="button" class="ghost" disabled={clearing} onclick={() => (confirmDelete = false)}>Keep</button>
            <button type="button" class="danger" disabled={clearing || !core.connected} onclick={() => clearProfile()}>
              {clearing ? "Deleting…" : "Delete profile"}
            </button>
          {:else}
            {#if hasSavedData}
              <button type="button" class="ghost" disabled={saving || clearing} onclick={() => (confirmDelete = true)}>
                Delete profile
              </button>
            {/if}
            {#if dirty}
              <button type="button" class="ghost" disabled={saving || clearing} onclick={discard}>Discard</button>
            {/if}
            <button type="submit" class="primary" disabled={!dirty || saving || clearing || conflict || !core.connected}>
              {saving ? "Saving…" : "Save"}
            </button>
          {/if}
        </div>
      </div>
    </form>
  {/if}
</section>

<style>
  .wp { display: flex; flex-direction: column; gap: 10px; }
  .wp-head {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 6px 12px; flex-wrap: wrap;
  }
  .wp-head h2 { margin: 0; }
  .wp-sub { font-size: 12px; color: var(--muted); }
  .wp .note { max-width: none; }
  .help { margin-top: -4px; font-size: 12px; }
  .wp-conflict { margin-top: 2px; }
  .wp-clear-only { display: flex; justify-content: flex-end; margin-top: 4px; }

  .wp-form { display: flex; flex-direction: column; gap: 14px; margin-top: 4px; }
  .wp-group {
    border: 0; border-top: 2px solid var(--cream);
    margin: 0; padding: 12px 0 0; min-width: 0;
  }
  .wp-group legend {
    font-size: 12.5px; font-weight: 700; color: var(--navy);
    padding: 0 8px 0 0; line-height: 1.3;
  }
  .legend-note { font-weight: 400; color: var(--muted); }

  .wp-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 14px;
    margin-top: 4px;
  }
  .wp-grid.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .wp-grid.addr { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .wide { grid-column: 1 / -1; }

  .pf-label {
    display: flex; flex-direction: column; gap: 4px;
    font-size: 12px; font-weight: 650; color: var(--ink); min-width: 0;
  }
  .pf-label input { width: 100%; }
  .pf-label input[aria-invalid="true"] { border-color: var(--dest); }
  .err { color: var(--dest); font-size: 11.5px; font-weight: 600; line-height: 1.35; overflow-wrap: anywhere; }
  .note.err { color: var(--dest); margin: 0; }

  .split-hint {
    display: flex; align-items: center; justify-content: space-between;
    gap: 4px 12px; flex-wrap: wrap;
    margin-top: -4px; padding: 4px 8px;
    background: var(--paper); border: 1px solid var(--line);
    font-size: 12px; color: var(--muted);
  }
  .split-hint b { color: var(--ink); font-weight: 650; }
  .separate-names {
    display: flex; flex-direction: column; gap: 6px;
    padding: 8px 10px; background: var(--paper); border: 1px solid var(--line);
  }

  .answer-note { margin-bottom: 8px; }
  .answers { display: flex; flex-direction: column; gap: 10px; margin-bottom: 10px; }
  .answer-row {
    display: flex; flex-direction: column; gap: 4px;
    padding: 8px 10px; background: var(--paper); border: 1px solid var(--line);
  }
  .answer-cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) auto;
    gap: 8px 10px;
    align-items: end;
  }
  .rm-btn {
    width: 34px; height: 34px; min-height: 34px; padding: 0;
    flex: none;
  }
  .answer-bar {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  }
  .ans-count { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

  .never-note {
    margin: 0; padding: 8px 10px;
    background: var(--warn-soft); border: 2px solid var(--gold);
    color: var(--warn-ink); font-size: 12px; font-weight: 600; line-height: 1.4;
  }

  .wp-foot {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px 14px; flex-wrap: wrap;
    padding-top: 10px; border-top: 2px solid var(--cream);
  }
  .wp-state { min-width: 0; flex: 1 1 160px; font-size: 12.5px; }
  .unsaved { display: inline-flex; align-items: center; gap: 7px; font-weight: 700; color: var(--navy); }
  .dirty-dot { width: 8px; height: 8px; background: var(--gold); flex: none; }
  .saved-ok { display: inline-flex; align-items: center; gap: 5px; font-weight: 700; color: var(--ok-ink); }
  .del-prompt { font-weight: 700; color: var(--dest-ink); }
  .wp-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }

  @container page (max-width: 460px) {
    .wp-grid, .wp-grid.two, .wp-grid.addr { grid-template-columns: minmax(0, 1fr); }
    .answer-cols { grid-template-columns: minmax(0, 1fr) auto; }
    .answer-cols > .pf-label:nth-child(2) { grid-column: 1 / -1; }
    .answer-cols > .rm-btn { grid-row: 1; grid-column: 2; }
    .wp-actions { width: 100%; justify-content: flex-end; }
  }
</style>
