<script lang="ts">
  // The user's name, the kill switch, and version info.
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const coreState = $derived(store.coreState);
</script>

<section class="panel">
  <div class="field">
    <div class="lbl"><b>Your name</b><small>Optional. SPA uses it to address you.</small></div>
    <input class="short" bind:value={s.user_name} placeholder="Your name" />
  </div>
  <div class="field">
    <div class="lbl"><b>Kill switch</b><small>Stops everything at once: the shortcut, the Stop all button, or the tray menu.</small></div>
    <kbd>Ctrl + Alt + Shift + K</kbd>
  </div>
</section>
<p class="note">SPA {coreState?.version} · first preview · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>
