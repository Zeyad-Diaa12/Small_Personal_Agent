<script lang="ts">
  // The kill switch, version info, and What's New release highlights.
  import Icon from "../../../ui/Icon.svelte";
  import { LATEST_RELEASE } from "../../whatsnew/releases";
  import type { SettingsStore } from "../store.svelte";

  let { store, onwhatsnew }: { store: SettingsStore; onwhatsnew?: () => void } = $props();
  const coreState = $derived(store.coreState);
</script>

<section class="panel">
  <div class="field">
    <div class="lbl"><b>Kill switch</b><small>Stops everything at once: the shortcut, the Stop all button, or the tray menu.</small></div>
    <kbd>Ctrl + Alt + Shift + K</kbd>
  </div>
  <div class="field">
    <div class="lbl">
      <b>What's new in v{coreState?.version || LATEST_RELEASE.version}</b>
      <small>{LATEST_RELEASE.headline}</small>
    </div>
    {#if onwhatsnew}
      <button type="button" class="ghost" onclick={onwhatsnew}><Icon name="sparkle" size={12} /> View updates</button>
    {/if}
  </div>
</section>
<p class="note">SPA {coreState?.version} · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>
