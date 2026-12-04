<script lang="ts">
  // The kill switch and version info. Your name is under About you (ADR-0036).
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const coreState = $derived(store.coreState);
</script>

<section class="panel">
  <div class="field">
    <div class="lbl"><b>Kill switch</b><small>Stops everything at once: the shortcut, the Stop all button, or the tray menu.</small></div>
    <kbd>Ctrl + Alt + Shift + K</kbd>
  </div>
</section>
<p class="note">SPA {coreState?.version} · first preview · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>
