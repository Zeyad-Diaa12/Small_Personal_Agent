<script lang="ts">
  // The user's skills (ADR-0032): instructions SPA follows when a task fits, in the Agent
  // Skills format (a folder with SKILL.md). Only the user adds, edits, imports, turns on or
  // deletes them, here; changes apply right away, without the Save bar.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();

  type Skill = {
    name: string; description: string; source: string; files: string[]; scripts: string[];
    size: number; body_chars: number; enabled: boolean;
  };
  const BODY_CAP = 12000;
  const TEMPLATE = `---
name: my-skill
description: What this skill does, and when SPA should use it.
---

# My skill

Steps for SPA to follow, in your own words.
`;

  let skills = $state<Skill[]>([]);
  let loaded = $state(false);
  let error = $state("");
  let importPath = $state("");
  let importing = $state(false);
  let editing = $state<{ old: string | null; text: string; files: string[]; scripts: string[] } | null>(null);
  let saving = $state(false);
  let deleting = $state("");

  async function load(): Promise<void> {
    try {
      skills = (await core.request("skills.list")).skills;
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      loaded = true;
    }
  }

  // Skill switches save at once; keep the page's settings copy in step so the Save bar
  // doesn't count them as unsaved changes.
  function syncEnabled(list: string[]): void {
    if (store.s) store.s.enabled_skills = list;
    try {
      const o = JSON.parse(store.original);
      o.enabled_skills = list;
      store.original = JSON.stringify(o);
    } catch {
      /* not loaded yet */
    }
  }

  async function toggle(k: Skill, on: boolean): Promise<void> {
    try {
      const got = await core.request("skills.set_enabled", { name: k.name, enabled: on });
      syncEnabled(got.enabled_skills);
      k.enabled = on;
      error = "";
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function edit(name: string | null): Promise<void> {
    error = "";
    if (name === null) {
      editing = { old: null, text: TEMPLATE, files: [], scripts: [] };
      return;
    }
    try {
      const got = await core.request("skills.get", { name });
      editing = { old: name, text: got.text, files: got.files, scripts: got.scripts };
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function save(): Promise<void> {
    if (!editing) return;
    saving = true;
    try {
      const got = await core.request("skills.save", { text: editing.text, old_name: editing.old });
      syncEnabled(await enabledNow());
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

  async function enabledNow(): Promise<string[]> {
    return (await core.request("settings.get")).enabled_skills ?? [];
  }

  async function remove(name: string): Promise<void> {
    try {
      await core.request("skills.delete", { name });
      syncEnabled(await enabledNow());
      deleting = "";
      if (editing?.old === name) editing = null;
      await load();
    } catch (e) {
      error = String((e as Error).message);
    }
  }

  async function doImport(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    if (!importPath.trim()) return;
    importing = true;
    try {
      const got = await core.request("skills.import", { path: importPath.trim() });
      importPath = "";
      error = "";
      store.flash(`Imported ${got.name}: read it, then turn it on`);
      await load();
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      importing = false;
    }
  }

  const kb = (n: number) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`);
  const bodyChars = $derived.by(() => {
    if (!editing) return 0;
    const t = editing.text.replace(/^\uFEFF/, "");
    const m = /^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)\s*\r?\n?/.exec(t);
    return (m ? t.slice(m[0].length) : t).trim().length;
  });

  onMount(() => {
    load();
    return core.onEvent((method) => {
      if (method === "skills.changed") load();
    });
  });
</script>

<section class="panel">
  <p class="note top">
    A skill is a set of instructions SPA follows when a task fits, such as how to write your meeting notes or fill a
    form. SPA sees each turned-on skill's name and description, and loads the instructions when it needs them. You can
    also start one yourself by typing <code>/skill-name</code> in the chat. Skills use the same format as Claude and
    Codex skills, a folder with a <code>SKILL.md</code>, so you can import ones you already have.
  </p>
  <p class="note">
    Only you can add or change skills. A skill can't lift SPA's rules: approvals still apply, and running a skill's
    script asks you every time, in Auto mode too. Imported skills start off, so you can read them first.
  </p>
  <div class="actions">
    <button class="primary" onclick={() => edit(null)} disabled={!!editing}><Icon name="plus" size={12} /> New skill</button>
    <form class="add grow" onsubmit={doImport}>
      <input bind:value={importPath} placeholder="C:\Users\you\skills\pdf-forms  or  …\pdf-forms.zip" aria-label="Skill folder or zip to import" />
      <button class="ghost" disabled={!importPath.trim() || importing}>{importing ? "Importing…" : "Import"}</button>
    </form>
  </div>
  {#if error}<p class="note err" role="alert">{error}</p>{/if}
</section>

{#if editing}
  <section class="panel editor">
    <div class="panel-top">
      <h2><Icon name="bolt" size={14} /> {editing.old ? `Edit ${editing.old}` : "New skill"}</h2>
      <span class="mono">{bodyChars.toLocaleString()} characters of instructions</span>
    </div>
    <p class="note top">
      Keep the front matter between the <code>---</code> lines: <b>name</b> (lower-case letters, digits and hyphens) and
      <b>description</b> (what it does and when to use it; SPA reads this to pick the skill).
    </p>
    <textarea class="md" bind:value={editing.text} rows="16" spellcheck="false" aria-label="SKILL.md"></textarea>
    {#if bodyChars > BODY_CAP}
      <p class="note warn">Long skill: SPA gets the first {BODY_CAP.toLocaleString()} characters at once and reads the rest in parts. Shorter skills work better with small models.</p>
    {/if}
    {#if editing.files.length}
      <div class="files">
        <b>Other files</b> <small>(read-only here; SPA reads them when the instructions point to them)</small>
        <ul class="tags">{#each editing.files as f (f)}<li class:script={editing.scripts.includes(f)}>{f}</li>{/each}</ul>
      </div>
    {/if}
    <div class="row-end gap">
      <button class="ghost" onclick={() => (editing = null)}>Cancel</button>
      <button class="primary" onclick={save} disabled={saving}>{saving ? "Saving…" : "Save skill"}</button>
    </div>
  </section>
{/if}

{#each skills as k (k.name)}
  <section class="panel skill" class:off={!k.enabled}>
    <div class="row">
      <Switch on={k.enabled} set={(v) => toggle(k, v)} label={`Use ${k.name}`} />
      <div class="main">
        <div class="title">
          <b>{k.name}</b>
          <span class="chip" class:imported={k.source === "imported"}>{k.source === "imported" ? "imported" : "yours"}</span>
          {#if k.scripts.length}<span class="chip script">runs scripts</span>{/if}
          <span class="mono">{kb(k.size)}</span>
        </div>
        <p class="desc">{k.description}</p>
      </div>
      <div class="btns">
        <button class="ghost" onclick={() => edit(k.name)} disabled={!!editing}>Edit</button>
        {#if deleting === k.name}
          <button class="danger" onclick={() => remove(k.name)}>Delete for good</button>
          <button class="ghost" onclick={() => (deleting = "")}>Keep</button>
        {:else}
          <button class="ghost icon" aria-label={`Delete ${k.name}`} title="Delete" onclick={() => (deleting = k.name)}><Icon name="trash" size={12} /></button>
        {/if}
      </div>
    </div>
  </section>
{:else}
  {#if loaded && !editing}<section class="panel empty">No skills yet. Write one with <b>New skill</b>, or import a folder.</section>{/if}
{/each}

<style>
  .actions { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
  .actions .add { margin-top: 0; min-width: min(100%, 320px); }
  .grow { flex: 1; }
  .note.err { color: var(--dest); }
  .note.warn { color: #8a5a00; }
  code { font-size: 12px; }
  .editor { display: flex; flex-direction: column; gap: 10px; }
  .md { width: 100%; font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; line-height: 1.5; resize: vertical; min-height: 220px; }
  .files b { font-size: 12.5px; }
  .files small { color: var(--muted); }
  .tags { list-style: none; margin: 6px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .tags li { font-size: 12px; padding: 3px 8px; background: var(--cream); overflow-wrap: anywhere; }
  .tags li.script { background: #fbf1d9; }
  .gap { gap: 8px; }
  .skill .row { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 14px; align-items: start; }
  .skill.off .main { opacity: 0.7; }
  .title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .title b { font-family: "Cascadia Mono", Consolas, monospace; font-size: 13px; color: var(--navy); overflow-wrap: anywhere; }
  .desc { margin: 4px 0 0; font-size: 12.5px; color: var(--muted); line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .chip { font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 2px 7px; background: var(--cream); color: var(--muted); }
  .chip.imported { background: var(--navy); color: var(--cream); }
  .chip.script { background: #fbf1d9; color: #8a5a00; }
  .btns { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
  .icon { padding: 6px 8px; }
  .danger { background: var(--dest); color: #fff; border-color: var(--dest); }
  @container page (max-width: 600px) {
    .skill .row { grid-template-columns: auto minmax(0, 1fr); }
    .btns { grid-column: 2; justify-content: flex-start; }
  }
</style>
