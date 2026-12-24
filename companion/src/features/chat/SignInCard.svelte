<script lang="ts">
  // The end of a task that stopped because a service needs the user (ADR-0078 §6): sign in again,
  // or check the key. Nothing runs by itself afterwards; the last message can be written again.
  import { onMount } from "svelte";
  import { core } from "../../core/client.svelte";
  import { openSettings } from "../../platform/window";
  import { applyConnectReply, applySignInEvent, type SignInState } from "../settings/mcp/mcpLogic";
  import { friendlyAuthError } from "../settings/mcp/ownApp";
  import { requestSettingsTab } from "../updates/updates.svelte";
  import { lookUpService, type Reconnect, type SignInLook } from "./signInAgain";

  let {
    reconnect,
    why,
    message,
    onrewrite,
  }: {
    reconnect: Reconnect;
    why: string;
    message: string;
    onrewrite: (text: string) => Promise<boolean>;
  } = $props();

  const id = $derived(reconnect.server_id);
  let look = $state<SignInLook | null>(null);
  let signIn = $state<Record<string, SignInState>>({});
  let signedInHere = $state(false);
  let keyOpened = $state(false);
  let note = $state("");

  const attempt = $derived(signIn[id]);
  const shown = $derived(signedInHere ? "signed_in" : look);
  const offerMessage = $derived(Boolean(message) && !core.stopped && (shown === "signed_in" || (shown === "key" && keyOpened)));

  async function refresh(): Promise<SignInLook | null> {
    try {
      look = await lookUpService((method) => core.request(method), reconnect);
    } catch {
      // The core is not reachable: keep what is shown.
    }
    return look;
  }

  onMount(() => {
    void refresh();
    return core.onEvent((method, p) => {
      if (method === "mcp.sign_in" && p?.server_id === id) {
        signIn = applySignInEvent(signIn, id, p);
        if (p.state === "done") signedInHere = true;
      } else if (method === "settings.changed" || method === "mcp.connected" || method === "mcp.tools_changed") {
        void refresh();
      }
    });
  });

  async function start(): Promise<void> {
    note = "";
    if ((await refresh()) !== "sign_in") return; // removed or signed in meanwhile: the card says so
    signIn = { ...signIn, [id]: { state: "waiting" } };
    try {
      const res = await core.request<{ connect_id?: string }>("mcp.sign_in", { server: id });
      signIn = applyConnectReply(signIn, id, "waiting", res?.connect_id);
    } catch (e) {
      signIn = { ...signIn, [id]: { state: "failed", detail: String((e as Error).message) } };
    }
  }

  async function cancel(): Promise<void> {
    const connect_id = attempt?.connect_id;
    await core.request("mcp.cancel_connect", connect_id ? { connect_id } : { server: id }).catch(() => {});
    signIn = applySignInEvent(signIn, id, { state: "cancelled" });
  }

  async function checkKey(): Promise<void> {
    requestSettingsTab(`mcp#server-${id}`);
    await openSettings();
    keyOpened = true;
  }

  async function writeAgain(): Promise<void> {
    note = (await onrewrite(message)) ? "" : "The message box has other text. Clear it, then press this again.";
  }
</script>

<div class="signin" role="group" aria-label="This task needs you">
  <b>{why}</b>
  {#if shown === "gone"}
    <p>This connection to <bdi>{reconnect.name}</bdi> was removed from SPA.</p>
  {:else if shown === "off"}
    <p><bdi>{reconnect.name}</bdi> is turned off in Settings.</p>
  {:else if shown === "signed_in"}
    <p role="status">You are signed in to <bdi>{reconnect.name}</bdi>. Nothing runs until you send a message.</p>
  {:else if shown === "sign_in"}
    {#if attempt?.state === "waiting"}
      <p role="status">Finish signing in in your browser.</p>
      <button class="ghost" onclick={cancel}>Cancel sign-in</button>
    {:else}
      <button class="primary" onclick={start}><span>Sign in to <bdi>{reconnect.name}</bdi> again</span></button>
      {#if attempt?.state === "failed"}<p role="alert">{friendlyAuthError(attempt.detail ?? "")}</p>{/if}
    {/if}
  {:else if shown === "key"}
    <button class="primary" onclick={checkKey}><span>Check the key for <bdi>{reconnect.name}</bdi></span></button>
  {/if}
  {#if offerMessage}
    <button class="ghost" onclick={writeAgain}>Put my last message in the box</button>
  {/if}
  {#if note}<p role="status">{note}</p>{/if}
</div>

<style>
  .signin {
    align-self: stretch; display: flex; flex-direction: column; align-items: flex-start; gap: 7px; min-width: 0;
    padding: 9px 12px; background: var(--warn-soft); border: 2px solid var(--gold); color: var(--warn-ink);
    overflow-wrap: anywhere;
  }
  .signin b { font-size: 13px; }
  .signin p { margin: 0; font-size: 12.5px; }
  .signin button { max-width: 100%; min-height: 30px; white-space: normal; text-align: start; }
</style>
