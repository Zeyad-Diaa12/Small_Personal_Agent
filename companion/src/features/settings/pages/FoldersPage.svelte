<script lang="ts">
  // Folders where SPA may change files without asking.
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  let newFolder = $state("");
</script>

<section class="panel">
  <ul class="rows">
    {#each s.allowed_folders as f, i}
      <li><Icon name="folder" size={14} /><code>{f}</code><button class="ghost" onclick={() => s.allowed_folders.splice(i, 1)}>Remove</button></li>
    {:else}
      <li class="empty">No folders yet. SPA will ask before changing any file.</li>
    {/each}
  </ul>
  <form class="add" onsubmit={(e) => { e.preventDefault(); if (newFolder.trim()) { s.allowed_folders.push(newFolder.trim()); newFolder = ""; } }}>
    <input bind:value={newFolder} placeholder="C:\Users\you\Documents\SPA" aria-label="Folder to allow" />
    <button class="primary" disabled={!newFolder.trim()}>Add folder</button>
  </form>
</section>
<p class="note">Deleting or overwriting always asks, even in these folders. System folders and secret files (keys, browser profiles) are always off-limits.</p>
