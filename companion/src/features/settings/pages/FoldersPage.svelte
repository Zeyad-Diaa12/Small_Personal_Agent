<script lang="ts">
  // Folders where SPA may change files without asking.
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  let newFolder = $state("");
  // Windows paths compare without case, slash style or a trailing slash.
  const key = (p: string) => p.trim().replaceAll("/", "\\").replace(/\\+$/, "").toLowerCase();
  const already = $derived(!!newFolder.trim() && s.allowed_folders.some((f: string) => key(f) === key(newFolder)));
  function add(e: SubmitEvent): void {
    e.preventDefault();
    if (!newFolder.trim() || already) return;
    s.allowed_folders.push(newFolder.trim());
    newFolder = "";
  }
</script>

<section class="panel">
  <ul class="rows">
    {#each s.allowed_folders as f, i}
      <li><Icon name="folder" size={14} /><code>{f}</code><button class="ghost" aria-label={`Remove ${f}`} onclick={() => s.allowed_folders.splice(i, 1)}>Remove</button></li>
    {:else}
      <li class="empty">No folders yet. SPA will ask before changing any file.</li>
    {/each}
  </ul>
  <form class="add" onsubmit={add}>
    <input bind:value={newFolder} placeholder="C:\Users\you\Documents\SPA" aria-label="Folder to allow" />
    <button class="primary" disabled={!newFolder.trim() || already}>Add folder</button>
  </form>
  {#if already}<p class="note" role="status">This folder is already allowed.</p>{/if}
</section>
<p class="note">Deleting or overwriting always asks, even in these folders. System folders and secret files (keys, browser profiles) are always off-limits.</p>
