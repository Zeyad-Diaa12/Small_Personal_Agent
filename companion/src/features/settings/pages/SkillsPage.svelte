<script lang="ts">
  // The user's skills (ADR-0032, ADR-0048, ADR-0079): instructions SPA follows when a task fits,
  // in the Agent Skills format (a folder with SKILL.md). Only the user adds, edits, imports,
  // turns on, trusts or deletes them here; changes apply right away, without the Save bar.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { RoutineStep } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import { requestSettingsTab } from "../../updates/updates.svelte";
  import { createCoalescedLoader } from "../mcp/mcpLogic";
  import type { SettingsStore } from "../store.svelte";
  import { normalizeFolderGlob } from "../watchDraft";
  import SkillCheckView from "./skills/SkillCheckView.svelte";
  import SkillDrafts from "./skills/SkillDrafts.svelte";
  import SkillEditor from "./skills/SkillEditor.svelte";
  import SkillRow from "./skills/SkillRow.svelte";
  import {
    countUncheckedImported,
    filterSkills,
    isDigestRefusedError,
    normalizeTrustMarks,
    pickSkillHistories,
    shouldShowSkillSearch,
    skillFolderPath,
    uncheckedBannerText,
    type SkillDetail,
    type SkillDraft,
    type SkillFilter,
    type SkillItem,
    type SkillStat,
  } from "./skills/skillsLogic";

  let { store }: { store: SettingsStore } = $props();
  const allowedFolders = $derived<string[]>(
    Array.isArray(store.s?.allowed_folders) ? (store.s.allowed_folders as string[]) : [],
  );
  const dataDir = $derived<string>(
    typeof store.coreState?.data_dir === "string" ? store.coreState.data_dir : "",
  );

  const TEMPLATE = `---
name: my-skill
description: What this skill does, and when SPA should use it.
---

# My skill

Steps for SPA to follow, in your own words.
`;

  let skills = $state<SkillItem[]>([]);
  let drafts = $state<SkillDraft[]>([]);
  let statsByName = $state<Record<string, SkillStat>>({});
  let historyByName = $state<Record<string, number>>({});
  let trustMarks = $state<Record<string, string>>({});
  let loaded = $state(false);
  let error = $state("");

  let search = $state("");
  let filter = $state<SkillFilter>("all");
  let expandedByName = $state<Record<string, boolean>>({});

  let importPath = $state("");
  let importing = $state(false);
  let editing = $state<{ old: string | null; text: string; files: string[]; scripts: string[] } | null>(null);
  let saving = $state(false);
  let deleting = $state("");

  let checking = $state<SkillDetail | null>(null);
  let checkBusy = $state(false);
  let checkError = $state("");

  let routineForSkill = $state("");
  let routineFolder = $state("");
  let routineGlob = $state("");
  let routineDest = $state("");
  let routineStepsJson = $state("");
  let routineSaving = $state(false);
  let routineError = $state("");

  const uncheckedCount = $derived(countUncheckedImported(skills, trustMarks));
  const bannerText = $derived(uncheckedBannerText(uncheckedCount));
  const onCount = $derived(skills.filter((s) => s.enabled).length);
  const showSearch = $derived(shouldShowSkillSearch(skills.length));
  const filteredSkills = $derived(
    showSearch ? filterSkills(skills, search, filter, trustMarks) : skills,
  );
  const checkFolderPath = $derived(checking ? skillFolderPath(dataDir, checking.name) : "");

  // Keep skill switches and trust marks in sync with the Settings store copy so the Save bar
  // never treats immediate skill actions as unsaved changes.
  function syncSkillSettings(enabledList?: string[], marks?: Record<string, string>): void {
    if (store.s) {
      if (enabledList) store.s.enabled_skills = [...enabledList];
      if (marks) store.s.skills_trusted = { ...marks };
    }
    try {
      const o = JSON.parse(store.original);
      if (enabledList) o.enabled_skills = [...enabledList];
      if (marks) o.skills_trusted = { ...marks };
      store.original = JSON.stringify(o);
    } catch {
      /* not loaded yet */
    }
  }

  // One load at a time; events arriving mid-load trigger one trailing reload so nothing is missed.
  const load = createCoalescedLoader(async () => {
    try {
      const [sk, dr, st, hist, set] = await Promise.all([
        core.request("skills.list"),
        core.request("learning.drafts"),
        core.request("learning.skill_stats"),
        core.request("learning.skill_history"),
        core.request("settings.get"),
      ]);
      const listedSkills = (sk?.skills ?? []) as SkillItem[];
      skills = listedSkills;
      drafts = (dr?.drafts ?? []) as SkillDraft[];
      const statsMap: Record<string, SkillStat> = {};
      for (const row of (st?.stats ?? []) as SkillStat[]) statsMap[row.skill_name] = row;
      statsByName = statsMap;
      historyByName = pickSkillHistories(
        hist?.histories as Record<string, number> | undefined,
        listedSkills,
      );
      const nextMarks = normalizeTrustMarks(set?.skills_trusted);
      trustMarks = nextMarks;
      syncSkillSettings(
        Array.isArray(set?.enabled_skills) ? (set.enabled_skills as string[]) : undefined,
        nextMarks,
      );
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      loaded = true;
    }
  });

  async function openCheck(name: string): Promise<void> {
    error = "";
    checkError = "";
    editing = null;
    try {
      const got = (await core.request("skills.get", { name })) as SkillDetail;
      checking = got;
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function submitTrust(name: string, digest: string, on: boolean): Promise<void> {
    if (checkBusy) return;
    checkBusy = true;
    checkError = "";
    error = "";
    try {
      await core.request("skills.trust", { name, digest, on });
      checking = null;
      store.flash(on ? `Trusted ${name}` : `Stopped trusting ${name}`);
      await load();
    } catch (e) {
      const msg = String((e as Error).message ?? e);
      if (checking && checking.name === name && isDigestRefusedError(msg)) {
        // Reload the skill so the user reads the changed files and new digest before deciding again.
        try {
          checking = (await core.request("skills.get", { name })) as SkillDetail;
        } catch {
          checking = null;
        }
        checkError = msg;
        void load();
      } else if (checking && checking.name === name) {
        checkError = msg;
      } else {
        error = msg;
      }
    } finally {
      checkBusy = false;
    }
  }

  async function stopTrustFromRow(k: SkillItem): Promise<void> {
    if (!k.digest) return;
    await submitTrust(k.name, k.digest, false);
  }

  async function approveDraft(id: string): Promise<void> {
    error = "";
    try {
      const res = await core.request("learning.approve_draft", { id, enable: true });
      store.flash(`Saved ${res.skill?.name ?? "skill"}`);
      await load();
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function dismissDraft(id: string): Promise<void> {
    error = "";
    try {
      await core.request("learning.dismiss_draft", { id });
      await load();
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function revertSkill(name: string): Promise<void> {
    error = "";
    try {
      await core.request("learning.revert_skill", { name });
      store.flash(`Reverted ${name} to previous version`);
      await load();
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function toggle(k: SkillItem, on: boolean): Promise<void> {
    try {
      const got = await core.request("skills.set_enabled", { name: k.name, enabled: on });
      if (Array.isArray(got?.enabled_skills)) {
        syncSkillSettings(got.enabled_skills as string[]);
      }
      k.enabled = on;
      error = "";
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function edit(name: string | null): Promise<void> {
    error = "";
    checking = null;
    checkError = "";
    if (name === null) {
      editing = { old: null, text: TEMPLATE, files: [], scripts: [] };
      return;
    }
    try {
      const got = (await core.request("skills.get", { name })) as SkillDetail;
      editing = { old: name, text: got.text, files: got.files, scripts: got.scripts };
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function save(): Promise<void> {
    if (!editing) return;
    saving = true;
    try {
      const got = (await core.request("skills.save", {
        text: editing.text,
        old_name: editing.old,
      })) as SkillDetail;
      editing = null;
      error = "";
      store.flash(`Saved ${got.name}`);
      await load();
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      saving = false;
    }
  }

  async function remove(name: string): Promise<void> {
    try {
      await core.request("skills.delete", { name });
      deleting = "";
      if (editing?.old === name) editing = null;
      if (checking?.name === name) checking = null;
      if (expandedByName[name]) {
        const next = { ...expandedByName };
        delete next[name];
        expandedByName = next;
      }
      await load();
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function doImport(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (!importPath.trim()) return;
    importing = true;
    error = "";
    checkError = "";
    try {
      const got = (await core.request("skills.import", { path: importPath.trim() })) as SkillDetail;
      importPath = "";
      editing = null;
      // Open Check and trust immediately using the exact snapshot returned by skills.import.
      checking = got;
      store.flash(`Imported ${got.name}: check it to trust it`);
      await load();
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      importing = false;
    }
  }

  function openSaveAsRoutine(skillName: string): void {
    if (routineForSkill === skillName) {
      routineForSkill = "";
      routineError = "";
      return;
    }
    routineForSkill = skillName;
    routineFolder = allowedFolders[0] ?? "";
    routineGlob = "";
    routineDest = "";
    routineError = "";
    routineStepsJson = JSON.stringify(
      [{ tool: "list_files", args: { path: "{path}" } }],
      null,
      2,
    );
  }

  function updateRoutineField(
    patch: Partial<{ folder: string; glob: string; dest: string; stepsJson: string }>,
  ): void {
    if (patch.folder !== undefined) routineFolder = patch.folder;
    if (patch.glob !== undefined) routineGlob = patch.glob;
    if (patch.dest !== undefined) routineDest = patch.dest;
    if (patch.stepsJson !== undefined) routineStepsJson = patch.stepsJson;
  }

  function fillRoutineMovePreset(): void {
    const dest = routineDest.trim().replace(/[\\/]+$/, "");
    if (!dest) return;
    routineStepsJson = JSON.stringify(
      [{ tool: "move_file", args: { source: "{path}", destination: `${dest}\\{filename}` } }],
      null,
      2,
    );
    routineError = "";
  }

  async function submitSkillRoutine(skillName: string): Promise<void> {
    if (routineSaving) return;
    const folder = routineFolder.trim();
    if (!folder) {
      routineError = "Choose or enter a folder inside your allowed folders.";
      return;
    }
    let steps: RoutineStep[];
    try {
      const parsed: unknown = JSON.parse(routineStepsJson.trim() || "[]");
      if (
        !Array.isArray(parsed) ||
        parsed.length === 0 ||
        parsed.some(
          (st) =>
            !st ||
            typeof st !== "object" ||
            typeof (st as Record<string, unknown>).tool !== "string" ||
            !(st as Record<string, unknown>).tool ||
            typeof (st as Record<string, unknown>).args !== "object" ||
            (st as Record<string, unknown>).args === null ||
            Array.isArray((st as Record<string, unknown>).args),
        )
      ) {
        throw new Error(
          'Steps must be a non-empty JSON array of {"tool": "...", "args": {...}} objects.',
        );
      }
      steps = parsed as RoutineStep[];
    } catch (e) {
      routineError = String((e as Error).message ?? e);
      return;
    }
    routineSaving = true;
    routineError = "";
    error = "";
    try {
      const glob = normalizeFolderGlob(routineGlob);
      const target: Record<string, unknown> = glob ? { path: folder, glob } : { path: folder };
      const res = await core.saveSkillAsRoutine({
        skill: skillName,
        name: `${skillName} routine`,
        kind: "folder",
        target,
        steps,
      });
      routineForSkill = "";
      store.flash(
        res.rehearsal.approvable
          ? `Proposed routine "${res.watch.name}" ready to review in Automations`
          : `Proposed routine saved (${res.rehearsal.problems?.join("; ") || "review in Automations"})`,
      );
      requestSettingsTab("watches");
    } catch (e) {
      routineError = String((e as Error).message ?? e);
    } finally {
      routineSaving = false;
    }
  }

  function toggleExpand(name: string): void {
    expandedByName = { ...expandedByName, [name]: !expandedByName[name] };
  }

  function clearFilters(): void {
    search = "";
    filter = "all";
  }

  onMount(() => {
    void load();
    return core.onEvent((method) => {
      if (
        method === "skills.changed" ||
        method === "learning.changed" ||
        method === "learning.draft_proposed" ||
        method === "learning.draft_resolved"
      ) {
        void load();
      }
    });
  });
</script>

<section class="panel">
  <p class="note top">
    A skill is a set of instructions SPA follows when a task fits, such as how to tidy meeting notes or fill a
    form. Turned-on skills that fit in the list are shown to the model; you can also start any turned-on skill by typing
    <code>/skill-name</code>. Skills use the Agent Skills format (a folder with a <code>SKILL.md</code>), so you can
    import ones you already have.
  </p>
  <p class="note">
    Only you can add or change skills. A skill's <code>allowed-tools</code> list can only limit tools; it never skips
    an approval, and running a skill's script asks every time, even in Auto mode. Imported skills start off and
    unchecked until you read and trust them.
  </p>
  <div class="actions">
    <button type="button" class="primary" onclick={() => edit(null)} disabled={!!editing || !!checking}>
      <Icon name="plus" size={12} /> New skill
    </button>
    <form class="add grow" onsubmit={doImport}>
      <input
        bind:value={importPath}
        placeholder="Folder or .zip file"
        aria-label="Skill folder or zip to import"
      />
      <button type="submit" class="ghost" disabled={!importPath.trim() || importing}>
        {importing ? "Importing…" : "Import"}
      </button>
    </form>
  </div>
  {#if error}<p class="note err" role="alert">{error}</p>{/if}
</section>

{#if checking}
  <SkillCheckView
    skill={checking}
    {trustMarks}
    folderPath={checkFolderPath}
    busy={checkBusy}
    error={checkError}
    onTrust={(name, digest, on) => void submitTrust(name, digest, on)}
    onClose={() => {
      checking = null;
      checkError = "";
    }}
  />
{/if}

{#if editing}
  <SkillEditor
    {editing}
    {saving}
    onTextChange={(text) => {
      if (editing) editing.text = text;
    }}
    onSave={() => void save()}
    onCancel={() => (editing = null)}
  />
{/if}

{#if drafts.length}
  <SkillDrafts
    {drafts}
    onApprove={(id) => void approveDraft(id)}
    onDismiss={(id) => void dismissDraft(id)}
  />
{/if}

{#if bannerText}
  <p class="unchecked-banner" role="status">
    <Icon name="info" size={14} />
    <span>{bannerText}</span>
  </p>
{/if}

{#if showSearch}
  <section class="panel toolbar" aria-label="Search and filter skills">
    <div class="search-wrap">
      <Icon name="search" size={12} />
      <input
        type="search"
        bind:value={search}
        placeholder="Search by name, description or trigger"
        aria-label="Search skills"
      />
    </div>
    <div class="seg small" role="group" aria-label="Filter skills">
      <button type="button" class:on={filter === "all"} onclick={() => (filter = "all")}>
        All ({skills.length})
      </button>
      <button type="button" class:on={filter === "on"} onclick={() => (filter = "on")}>
        On ({onCount})
      </button>
      <button type="button" class:on={filter === "unchecked"} onclick={() => (filter = "unchecked")}>
        Not checked ({uncheckedCount})
      </button>
    </div>
  </section>
{/if}

{#each filteredSkills as k (k.name)}
  <SkillRow
    skill={k}
    {trustMarks}
    stat={statsByName[k.name]}
    historyCount={historyByName[k.name] ?? 0}
    editingOpen={!!editing}
    expanded={Boolean(expandedByName[k.name])}
    deleting={deleting === k.name}
    routineOpen={routineForSkill === k.name}
    {allowedFolders}
    {routineFolder}
    {routineGlob}
    {routineDest}
    {routineStepsJson}
    {routineSaving}
    {routineError}
    onToggle={(on) => void toggle(k, on)}
    onToggleExpand={() => toggleExpand(k.name)}
    onCheck={() => void openCheck(k.name)}
    onStopTrust={() => void stopTrustFromRow(k)}
    onEdit={() => void edit(k.name)}
    onRevert={() => void revertSkill(k.name)}
    onAskDelete={() => (deleting = k.name)}
    onCancelDelete={() => (deleting = "")}
    onConfirmDelete={() => void remove(k.name)}
    onOpenRoutine={() => openSaveAsRoutine(k.name)}
    onCloseRoutine={() => {
      routineForSkill = "";
      routineError = "";
    }}
    onRoutineChange={updateRoutineField}
    onFillMovePreset={fillRoutineMovePreset}
    onSubmitRoutine={() => void submitSkillRoutine(k.name)}
  />
{:else}
  {#if loaded && !editing && !checking}
    {#if skills.length > 0}
      <section class="panel empty">
        <p class="empty-msg">No skills match your search or filter.</p>
        <button type="button" class="ghost" onclick={clearFilters}>Show all skills</button>
      </section>
    {:else}
      <section class="panel empty">
        No skills yet. Write one with <b>New skill</b>, or import a folder.
      </section>
    {/if}
  {/if}
{/each}

<style>
  .actions {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 12px;
  }
  .actions .add {
    margin-top: 0;
    min-width: min(100%, 260px);
    flex-wrap: wrap;
  }
  .actions .add input {
    min-width: 140px;
  }
  .grow {
    flex: 1;
  }
  .note.err {
    color: var(--dest);
  }
  code {
    font-size: 12px;
  }
  .unchecked-banner {
    margin: 0;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    background: var(--cream);
    border: 1.5px solid var(--line-strong);
    color: var(--ink);
    font-size: 12.5px;
    line-height: 1.4;
  }
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
  }
  .search-wrap {
    flex: 1 1 200px;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 0 10px;
    background: var(--surface-raised);
    border: 2px solid var(--line-strong);
    color: var(--muted);
  }
  .search-wrap:focus-within {
    border-color: var(--navy);
  }
  .search-wrap input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    padding: 4px 0;
    box-shadow: none;
  }
  .search-wrap input:focus {
    outline: none;
    box-shadow: none;
  }
  .empty-msg {
    margin: 0 0 10px;
  }
</style>
