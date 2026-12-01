<script lang="ts">
  // Control of the running task: pause, resume, cancel, and the kill switch (ADR-0012 §6).
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";
</script>

{#if core.stopped}
  <div class="bar stopped">
    <span>Stopped. Nothing runs until you resume.</span>
    <button class="primary" onclick={() => core.request("agent.resume")}><Icon name="play" size={11} /> Resume</button>
  </div>
{:else if core.busy}
  <div class="bar">
    {#if core.paused}
      <button class="ghost" onclick={() => core.request("task.resume")}><Icon name="play" size={11} /> Resume</button>
    {:else}
      <button class="ghost" onclick={() => core.request("task.pause")}><Icon name="pause" size={11} /> Pause</button>
    {/if}
    <button class="ghost" onclick={() => core.request("task.cancel")}><Icon name="cross" size={11} /> Cancel</button>
    <span class="grow"></span>
    <button class="danger" title="Stop everything (Ctrl+Alt+Shift+K)" onclick={() => core.request("agent.stop")}>
      <Icon name="stop" size={11} /> Stop all
    </button>
  </div>
{/if}

<style>
  .bar { display: flex; gap: 6px; align-items: center; padding: 8px 12px; border-top: 2px solid var(--line); background: var(--cream); flex: none; }
  .bar.stopped { background: #fbe9e5; border-top-color: var(--dest); font-size: 12.5px; color: #6e2a1f; justify-content: space-between; }
  .bar button { display: inline-flex; gap: 6px; align-items: center; }
  .grow { flex: 1; }
</style>
