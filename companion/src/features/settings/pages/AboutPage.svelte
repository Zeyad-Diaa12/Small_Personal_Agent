<script lang="ts">
  // The user's name, the kill switch, forgetting the conversation, and version info.
  import { core } from "../../../core/client.svelte";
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
  <div class="field">
    <div class="lbl"><b>Conversation</b><small>Forget what was said in the current chat.</small></div>
    <button class="ghost" onclick={async () => { await core.request("chat.clear"); store.flash("Conversation forgotten"); }}>Forget conversation</button>
  </div>
</section>
<p class="note">SPA {coreState?.version} · first preview · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>
