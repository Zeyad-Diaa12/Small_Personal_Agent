<script lang="ts">
  import { core } from "../../core/client.svelte";
  import type { ProactiveItem, WatchItem } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { approvalResult, description } from "./proposal";

  let { item, onresolved, onlater, onbusy }: {
    item: ProactiveItem;
    onresolved?: (itemId: string, result: string) => void;
    onlater?: () => void;
    onbusy?: (busy: boolean) => void;
  } = $props();

  // The caller keys each card by the reviewed version. Never approve unseen changes.
  const watch = $derived(item.watch as WatchItem);
  const grant = $derived(watch.mcp_approval);
  let choice = $state<"notice" | "suggest" | null>(null);
  const level = $derived(choice ?? (watch.level === "suggest" ? "suggest" : "notice"));
  const blocked = $derived(watch.review_error || (watch.kind === "mcp" && !grant?.available
    ? grant?.reason || "This operation cannot run in the background." : ""));
  let busy = $state<"approve" | "decline" | null>(null);
  let error = $state("");

  async function decide(action: "approve" | "decline") {
    if (busy) return;
    busy = action;
    onbusy?.(true);
    error = "";
    try {
      if (action === "approve") {
        const result = await core.approveWatchProposal(watch, level);
        onresolved?.(item.id, approvalResult(result.watch));
      } else {
        await core.declineWatchProposal(watch);
        onresolved?.(item.id, watch.before ? "Change declined. Original kept." : "Proposal declined.");
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = null;
      onbusy?.(false);
    }
  }
</script>

<article class="proposal" aria-label="Review automation">
  <header>
    <span class="tag"><Icon name="bell" size={11} /> {watch.before ? "Review change" : "New automation"}</span>
    {#if onlater}
      <button type="button" class="ghost close" aria-label="Review later" disabled={!!busy} onclick={onlater}>
        <Icon name="close" size={11} />
      </button>
    {/if}
  </header>
  <div class="details">
    {#if watch.before}
      <p class="prior"><strong>Current · {watch.before.name}</strong><br />
        {description(watch.before)} · {watch.before.level === "suggest" ? "Notify me" : "Inbox only"}
        {watch.before.instruction ?? ""}</p>
    {/if}
    <h3>{watch.name}</h3>
    <p>{description(watch)}</p>
    {#if watch.next_due_at}
      <p>Next · {new Date(watch.next_due_at).toLocaleString()}</p>
    {/if}
    {#if watch.predicate?.urgent}<p class="warning">Can interrupt quiet hours</p>{/if}
    {#if watch.instruction}<p>Follow-up note · {watch.instruction}</p>{/if}
    {#if grant}
      <p>Background read · {grant.tool} · {grant.destination} {grant.account ?? ""}</p>
      {#each Object.entries(grant.arguments ?? {}) as [key, value]}
        <p><strong>{key}</strong> · {typeof value === "string" ? value : JSON.stringify(value)}</p>
      {/each}
    {/if}
    {#if watch.analysis}
      <p><strong>Local task</strong> · {watch.analysis.objective}</p>
      {#if watch.analysis.input_file}<p>Read · {watch.analysis.input_file}</p>{/if}
      {#if watch.analysis.report_folder}
        <p>Create a new SPA-report-…txt in {watch.analysis.report_folder} with Undo</p>
      {/if}
      <p>Inbox only · May wake the local model on AC power. One generation per run,
        at most hourly, up to 512 output tokens and 2 minutes. The task and its input
        must fit a 3,800-byte prompt, including SPA’s instructions.</p>
      {#if watch.global_level !== "act"}<p class="warning">Requires Act in Settings → Automations.</p>{/if}
    {:else if watch.kind !== "mcp"}
      <fieldset disabled={!!busy}>
        <legend>Delivery</legend>
        <button type="button" aria-pressed={level === "notice"} onclick={() => choice = "notice"}>Inbox only</button>
        <button type="button" aria-pressed={level === "suggest"} onclick={() => choice = "suggest"}>Notify me</button>
      </fieldset>
    {:else}
      <p>{level === "suggest" ? "Notify me" : "Inbox only"}</p>
    {/if}
    {#if watch.global_level === "off" || watch.globally_paused}
      <p class="warning">Saved automations wait until you turn them on in Settings → Automations.</p>
    {:else if watch.global_level === "notice" && level === "suggest"}
      <p class="warning">Your global setting limits delivery to Inbox only.</p>
    {/if}
    {#if blocked || error}<p class="err" role="alert">{error || blocked}</p>{/if}
  </div>
  <div class="actions">
    <button type="button" class="primary" disabled={!!busy || !!blocked || !watch.review_token} onclick={() => decide("approve")}>
      {busy === "approve" ? "Saving…" : watch.analysis ? "Approve task & wake" : grant ? "Approve & allow read" : watch.before ? "Apply change" : "Approve"}
    </button>
    <button type="button" class="ghost" disabled={!!busy} onclick={() => decide("decline")}>
      {busy === "decline" ? "Declining…" : "Decline"}
    </button>
    {#if onlater}<button type="button" class="ghost later" disabled={!!busy} onclick={onlater}>Later</button>{/if}
  </div>
</article>

<style>
  .proposal {
    background: var(--paper); border: 2px solid var(--navy); box-shadow: var(--shadow-sm);
    display: flex; flex-direction: column; max-height: inherit; min-height: 0;
    color: var(--navy); font-size: 12px; line-height: 1.45;
  }
  header, .actions, .tag, fieldset { display: flex; align-items: center; gap: 6px; }
  header { justify-content: space-between; background: var(--navy); padding: 7px 10px; }
  .tag { color: var(--gold); text-transform: uppercase; letter-spacing: .06em; font-size: 11px; font-weight: 800; }
  .details { padding: 12px; overflow-y: auto; overflow-wrap: anywhere; }
  h3, p { margin: 0; }
  h3 { font-size: 16px; }
  p { margin-top: 4px; }
  .prior { padding: 7px; background: var(--cream); margin: 0 0 8px; }
  fieldset { margin: 10px 0 0; padding: 0; border: 0; flex-wrap: wrap; }
  legend { font-weight: 700; font-size: 11px; margin-bottom: 3px; }
  button { min-height: 30px; padding: 4px 9px; font-size: 12px; }
  button[aria-pressed="true"] { background: var(--navy); color: var(--cream); }
  .close { padding: 4px; min-height: 24px; width: 24px; color: var(--cream); background: var(--navy); }
  .actions { padding: 9px 12px; border-top: 1px solid var(--line); flex-wrap: wrap; }
  .later { margin-left: auto; }
  .warning { color: var(--warn-ink); background: var(--warn-soft); padding: 5px; }
  .err { color: var(--dest-ink); }
</style>
