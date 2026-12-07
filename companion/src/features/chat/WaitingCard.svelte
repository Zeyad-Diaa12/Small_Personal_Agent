<script lang="ts">
  // A step SPA never does itself (a password, card details, a CAPTCHA): the task waits until
  // the user does it in SPA's browser and presses Continue (ADR-0040 §2). A sign-in can also
  // be done in a normal window, which some sites need; closing it carries on (ADR-0050).
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";

  let { reason, action = "" }: { reason: string; action?: string } = $props();
  let sending = $state(false);
  let opened = $state(false);

  async function openWindow() {
    sending = true;
    try {
      await core.request("task.sign_in_window");
      opened = true;
    } catch (err) {
      core.add({ kind: "error", text: "Could not open the sign-in window", detail: String(err) });
    } finally {
      sending = false;
    }
  }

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
    {#if opened}
      <p class="note">Sign in in the window that opened, then close it. SPA carries on by itself.</p>
    {:else}
      <p class="note">SPA waits and doesn't look at what you type.</p>
    {/if}
    {#if action === "sign_in_window"}
      <button class="ghost wide" disabled={sending || opened} onclick={openWindow}>
        <Icon name="globe" size={11} /> {opened ? "Window open" : "Sign in in a normal window"}
      </button>
    {/if}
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
  .wide { display: inline-flex; gap: 6px; align-items: center; justify-content: center; width: 100%; margin-top: 2px; }
</style>
