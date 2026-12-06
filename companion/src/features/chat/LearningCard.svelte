<script lang="ts">
  // Non-blocking review card for staged memory suggestions (ADR-0047) and quarantined skill
  // drafts or patches in skills/_drafts/ (ADR-0048). Only the user can approve.
  import { core } from "../../core/client.svelte";
  import type { ChatItem } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";

  let { item }: { item: ChatItem } = $props();
  let busy = $state(false);
  let error = $state("");

  async function decideSuggestion(approve: boolean): Promise<void> {
    const s = item.suggestion;
    if (!s || busy) return;
    busy = true;
    error = "";
    try {
      await core.request(approve ? "learning.approve_suggestion" : "learning.dismiss_suggestion", { id: s.id });
      item.resolved = approve ? "approved" : "dismissed";
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      busy = false;
    }
  }

  async function decideDraft(approve: boolean): Promise<void> {
    const d = item.draft;
    if (!d || busy) return;
    busy = true;
    error = "";
    try {
      await core.request(
        approve ? "learning.approve_draft" : "learning.dismiss_draft",
        approve ? { id: d.id, enable: true } : { id: d.id },
      );
      item.resolved = approve ? "approved" : "dismissed";
    } catch (e) {
      error = String((e as Error).message);
    } finally {
      busy = false;
    }
  }
</script>

{#if item.kind === "suggestion" && item.suggestion}
  {@const s = item.suggestion}
  <div class="card" class:done={!!item.resolved}>
    <div class="head">
      <Icon name="brain" size={12} />
      <b>{s.kind === "error_fix" ? "Suggested error fix" : "Suggested memory update"}</b>
      {#if s.tainted}<span class="badge warn">Read outside content</span>{/if}
    </div>
    <p class="body">{s.summary}</p>
    {#if item.resolved}
      <p class="state">{item.resolved === "approved" ? "Saved to memory." : "Dismissed."}</p>
    {:else}
      <div class="actions">
        <button class="primary" disabled={busy} onclick={() => decideSuggestion(true)}>Approve</button>
        <button class="ghost" disabled={busy} onclick={() => decideSuggestion(false)}>Dismiss</button>
      </div>
    {/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
  </div>
{:else if item.kind === "draft" && item.draft}
  {@const d = item.draft}
  <div class="card" class:done={!!item.resolved}>
    <div class="head">
      <Icon name="bolt" size={12} />
      <b>{d.kind === "patch" ? `Update skill ${d.name}?` : `New skill draft: ${d.name}`}</b>
      {#if d.tainted}<span class="badge warn">Review carefully</span>{/if}
    </div>
    <p class="body">{d.description || d.reason}</p>
    {#if d.reason && d.description}<p class="reason">{d.reason}</p>{/if}
    {#if d.tainted}
      <p class="caution">Based on a task that read web or app content — check every step before saving.</p>
    {/if}
    {#if d.warnings?.length}
      <p class="caution">{d.warnings.join(" ")}</p>
    {/if}
    <details class="preview">
      <summary>{d.kind === "patch" && d.diff ? "View diff" : "Preview SKILL.md"}</summary>
      <pre>{d.kind === "patch" && d.diff ? d.diff : d.text}</pre>
    </details>
    {#if item.resolved}
      <p class="state">{item.resolved === "approved" ? "Saved and enabled." : "Dismissed."}</p>
    {:else}
      <div class="actions">
        <button class="primary" disabled={busy} onclick={() => decideDraft(true)}>
          {d.kind === "patch" ? "Apply patch" : "Save & Enable"}
        </button>
        <button class="ghost" disabled={busy} onclick={() => decideDraft(false)}>Dismiss</button>
      </div>
    {/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
  </div>
{/if}

<style>
  .card {
    align-self: stretch; display: flex; flex-direction: column; gap: 6px; padding: 10px 12px;
    background: #fff; box-shadow: inset 0 0 0 2px var(--line), inset 4px 0 0 var(--gold); font-size: 12px;
  }
  .card.done { opacity: 0.72; box-shadow: inset 0 0 0 2px var(--line), inset 4px 0 0 var(--line); }
  .head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; color: var(--navy); }
  .head b { font-size: 12.5px; }
  .badge { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; padding: 1px 6px; }
  .badge.warn { background: #fbf1d9; color: #8a5a00; }
  .body { margin: 0; color: var(--ink); line-height: 1.45; }
  .reason { margin: 0; color: var(--muted); font-size: 11.5px; }
  .caution { margin: 0; color: #8a5a00; font-size: 11px; }
  .preview summary { cursor: pointer; font-weight: 700; color: var(--navy); font-size: 11.5px; }
  .preview pre {
    margin: 6px 0 0; padding: 8px; background: var(--cream); font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px; line-height: 1.45; white-space: pre-wrap; max-height: 180px; overflow: auto;
  }
  .actions { display: flex; gap: 8px; margin-top: 2px; }
  .state { margin: 0; font-size: 11.5px; color: var(--muted); font-weight: 600; }
  .err { margin: 0; font-size: 11.5px; color: var(--dest); }
</style>
