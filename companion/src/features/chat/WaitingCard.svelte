<script lang="ts">
  // A step SPA never does itself (a password, card details, a CAPTCHA): the task waits until
  // the user does it in SPA's browser and presses Continue (ADR-0040 §2).
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";

  let { reason }: { reason: string } = $props();
  let sending = $state(false);

  async function send(method: "task.continue" | "task.cancel") {
    sending = true;
    try {
      await core.request(method);
    } catch (err) {
      core.add({ kind: "error", text: "Could not answer", detail: String(err) });
    } finally {
      sending = false;
    }
  }
</script>

<div class="waiting" role="group" aria-label="Your turn">
  <div class="whead">
    <Icon name="person" size={14} />
    <span>Your turn</span>
  </div>
  <div class="wbody">
    <p class="why">{reason}</p>
    <p class="note">SPA waits and doesn't look at what you type.</p>
    <div class="actions">
      <button class="ghost" disabled={sending} onclick={() => send("task.cancel")}>Cancel task</button>
      <span class="grow"></span>
      <button class="primary" disabled={sending} onclick={() => send("task.continue")}>
        <Icon name="check" size={11} /> Continue
      </button>
    </div>
  </div>
</div>

<style>
  .waiting { background: #fff; border: 2px solid var(--navy); box-shadow: 3px 3px 0 var(--line); }
  .whead { display: flex; align-items: center; gap: 8px; padding: 8px 10px; color: var(--navy); background: var(--gold); font-size: 13px; font-weight: 700; }
  .wbody { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 6px; }
  .why { margin: 0; font-size: 12.5px; color: var(--ink); line-height: 1.45; overflow-wrap: anywhere; }
  .note { margin: 0; font-size: 11.5px; color: var(--muted); }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
  .actions button { display: inline-flex; gap: 6px; align-items: center; }
  .grow { flex: 1; }
</style>
