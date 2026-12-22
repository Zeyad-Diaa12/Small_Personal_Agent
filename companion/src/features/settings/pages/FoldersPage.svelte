<script lang="ts">
  // Global approval mode (instant apply via `store.patch`) and Allowed folders.
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import { MODE_TEXT } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  let newFolder = $state("");
  // Windows paths compare without case, slash style or a trailing slash.
  const key = (p: string) => p.trim().replaceAll("/", "\\").replace(/\\+$/, "").toLowerCase();
  const already = $derived(!!newFolder.trim() && s.allowed_folders.some((f: string) => key(f) === key(newFolder)));

  async function setMode(mode: "manual" | "auto"): Promise<void> {
    if (s.approval_mode === mode) return;
    const ok = await store.patch({ approval_mode: mode }, "Approval mode saved");
    if (ok) core.approvalMode = mode;
  }

  function add(e: SubmitEvent): void {
    e.preventDefault();
    if (!newFolder.trim() || already) return;
    s.allowed_folders.push(newFolder.trim());
    newFolder = "";
  }
</script>

<section class="panel">
  <h2><Icon name="shield" size={14} /> Global approval mode</h2>
  <div class="field">
    <div class="lbl">
      <b>{s.approval_mode === "auto" ? "Auto mode" : "Manual mode"}</b>
      <small>{s.approval_mode === "auto" ? MODE_TEXT.auto : MODE_TEXT.manual}</small>
    </div>
    <div class="seg" role="radiogroup" aria-label="Global approval mode">
      <button
        type="button"
        role="radio"
        aria-checked={s.approval_mode !== "auto"}
        class:on={s.approval_mode !== "auto"}
        disabled={store.saving}
        onclick={() => setMode("manual")}
      >
        Manual
      </button>
      <button
        type="button"
        role="radio"
        aria-checked={s.approval_mode === "auto"}
        class:on={s.approval_mode === "auto"}
        disabled={store.saving}
        onclick={() => setMode("auto")}
      >
        Auto
      </button>
    </div>
  </div>
</section>

<section class="panel">
  <h2><Icon name="folder" size={14} /> Allowed folders</h2>
  <ul class="rows">
    {#each s.allowed_folders as f, i}
      <li><Icon name="folder" size={14} /><code>{f}</code><button class="ghost" aria-label={`Remove ${f}`} onclick={() => s.allowed_folders.splice(i, 1)}>Remove</button></li>
    {:else}
      <li class="empty">No folders yet. SPA asks before it reads or changes a file.</li>
    {/each}
  </ul>
  <form class="add" onsubmit={add}>
    <input bind:value={newFolder} placeholder="C:\Users\you\Documents\SPA" aria-label="Folder to allow" />
    <button class="primary" disabled={!newFolder.trim() || already}>Add folder</button>
  </form>
  {#if already}<p class="note" role="status">This folder is already allowed.</p>{/if}
</section>
<p class="note">Outside these folders SPA asks before it reads, once per folder and task, unless you typed or attached the file yourself. Deleting or overwriting asks in these folders too, and so does every file that holds keys, such as .env. SPA never changes system folders, and password stores and browser profiles are always off-limits.</p>
