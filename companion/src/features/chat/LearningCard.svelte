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
      <Icon name="brain" size={13} />
      <b>{s.kind === "error_fix" ? "Suggested error fix" : s.kind === "task_lesson" ? "Suggested task lesson" : "Suggested memory update"}</b>
      {#if s.tainted}<span class="badge warn">Outside content</span>{/if}
    </div>
    <div class="cbody">
      <p class="body">{s.summary}</p>
      {#if item.resolved}
        <p class="state">
          <Icon name={item.resolved === "approved" ? "check" : "minus"} size={11} />
          {item.resolved === "approved" ? "Saved to memory." : "Dismissed."}
        </p>
      {:else}
        <div class="actions">
          <button class="ghost" disabled={busy} onclick={() => decideSuggestion(false)}>Dismiss</button>
          <button class="primary" disabled={busy} onclick={() => decideSuggestion(true)}>Approve</button>
        </div>
      {/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}
    </div>
  </div>
{:else if item.kind === "draft" && item.draft}
  {@const d = item.draft}
  <div class="card" class:done={!!item.resolved}>
    <div class="head">
      <Icon name="bolt" size={13} />
      <b>{d.kind === "patch" ? `Update skill ${d.name}?` : `New skill draft: ${d.name}`}</b>
      {#if d.tainted}<span class="badge warn">Review carefully</span>{/if}
    </div>
    <div class="cbody">
      <p class="body">{d.description || d.reason}</p>
      {#if d.reason && d.description}<p class="reason">{d.reason}</p>{/if}
      {#if d.tainted}
        <p class="caution"><Icon name="info" size={11} /> Based on a task that read web or app content — check every step before saving.</p>
      {/if}
      {#if d.warnings?.length}
        <p class="caution"><Icon name="info" size={11} /> {d.warnings.join(" ")}</p>
      {/if}
      <details class="preview">
        <summary>{d.kind === "patch" && d.diff ? "View diff" : "Preview SKILL.md"}</summary>
        <pre>{d.kind === "patch" && d.diff ? d.diff : d.text}</pre>
      </details>
      {#if item.resolved}
        <p class="state">
          <Icon name={item.resolved === "approved" ? "check" : "minus"} size={11} />
          {item.resolved === "approved" ? "Saved and enabled." : "Dismissed."}
        </p>
      {:else}
        <div class="actions">
          <button class="ghost" disabled={busy} onclick={() => decideDraft(false)}>Dismiss</button>
          <button class="primary" disabled={busy} onclick={() => decideDraft(true)}>
            {d.kind === "patch" ? "Apply patch" : "Save & Enable"}
          </button>
        </div>
      {/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}
    </div>
  </div>
{/if}

<style>
  .card {
    align-self: stretch; background: var(--surface-raised);
    border: 2px solid var(--navy); box-shadow: var(--shadow-card); font-size: 12px;
  }
  .card.done { border-color: var(--line); box-shadow: none; opacity: 0.78; }
  .head {
    display: flex; align-items: center; gap: 7px; flex-wrap: wrap;
    padding: 7px 10px; background: var(--cream); border-bottom: 2px solid var(--line);
    color: var(--navy);
  }
  .head b { font-size: 12.5px; }
  .badge {
    margin-left: auto; font-size: 10px; font-weight: 800; text-transform: uppercase;
    letter-spacing: 0.05em; padding: 2px 6px;
  }
  .badge.warn { background: var(--warn-soft); color: var(--warn-ink); border: 1px solid var(--gold); }
  .cbody { padding: 10px 11px 11px; display: flex; flex-direction: column; gap: 7px; }
  .body { margin: 0; color: var(--ink); line-height: 1.48; }
  .reason { margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.4; }
  .caution {
    display: flex; align-items: flex-start; gap: 6px; margin: 0; padding: 6px 8px;
    background: var(--warn-soft); border: 1px solid var(--gold); color: var(--warn-ink);
    font-size: 11.5px; line-height: 1.4;
  }
  .caution :global(svg) { flex: none; margin-top: 2px; }
  .preview summary { cursor: pointer; font-weight: 700; color: var(--navy); font-size: 11.5px; }
  .preview pre {
    margin: 6px 0 0; padding: 8px 10px; background: var(--paper); border: 2px solid var(--cream);
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; line-height: 1.45;
    white-space: pre-wrap; max-height: 180px; overflow: auto;
  }
  .actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 2px; }
  .actions button { min-height: 30px; padding: 4px 10px; }
  .state { display: inline-flex; align-items: center; gap: 5px; margin: 0; font-size: 11.5px; color: var(--muted); font-weight: 650; }
  .err { margin: 0; font-size: 11.5px; color: var(--dest); }
</style>
