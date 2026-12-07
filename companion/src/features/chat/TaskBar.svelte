<script lang="ts">
  // Control of the running task: pause, resume, cancel, and the kill switch (ADR-0012 §6).
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";
</script>

{#if core.stopped}
  <div class="bar stopped" role="status">
    <span>Stopped. Nothing runs until you resume.</span>
    <button class="primary" onclick={() => core.request("agent.resume")}><Icon name="play" size={11} /> Resume</button>
  </div>
{:else if core.busy}
  <div class="bar">
    {#if core.paused}
      <button class="primary" onclick={() => core.request("task.resume")}><Icon name="play" size={11} /> Resume</button>
    {:else}
      <button class="ghost" onclick={() => core.request("task.pause")}><Icon name="pause" size={11} /> Pause</button>
    {/if}
    <button class="ghost" onclick={() => core.request("task.cancel")}><Icon name="cross" size={11} /> Cancel</button>
    <span class="sr" role="status">{core.paused ? "Task paused" : ""}</span>
    <span class="grow"></span>
    <button class="danger" title="Stop everything (Ctrl+Alt+Shift+K)" onclick={() => core.request("agent.stop")}>
      <Icon name="stop" size={11} /> Stop all
    </button>
  </div>
{/if}

<style>
  .bar { display: flex; gap: 6px; align-items: center; padding: 8px 12px; border-top: 2px solid var(--line); background: var(--cream); flex: none; }
  .bar.stopped { background: var(--dest-soft); border-top-color: var(--dest); font-size: 12.5px; color: var(--dest-ink); justify-content: space-between; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .bar button { display: inline-flex; gap: 6px; align-items: center; white-space: nowrap; }
  .grow { flex: 1; }
</style>
