<script lang="ts">
  // Shared frozen-argument "Ask later" review card (ADR-0064).
  // Used in both ProactiveInbox and Settings -> Automations so a user always sees the exact
  // frozen tool, full whitespace-preserving JSON arguments, preview, risk, revision, and dated
  // local expiry before approving execution, plus Undo feedback after replay.
  import { core } from "../../core/client.svelte";
  import type { AskLaterItem, UndoResult } from "../../core/types";

  let {
    item,
    onresolved,
  }: {
    item: AskLaterItem;
    onresolved?: () => void;
  } = $props();

  let busy = $state(false);
  let error = $state("");
  let status = $state("");
  let replayUndo = $state<{ undo_key: string; chat_id: string } | null>(null);
  let undoResult = $state<UndoResult | null>(null);

  function formatExpiry(raw: string | undefined): string {
    if (!raw) return "Unknown";
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return raw;
    return d.toLocaleString([], {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  const destination = $derived.by(() => {
    const args = item.arguments ?? {};
    for (const k of ["destination", "path", "to", "target"]) {
      if (typeof args[k] === "string" && args[k]) return String(args[k]);
    }
    return "";
  });

  async function approveAndRun(): Promise<void> {
    if (busy) return;
    busy = true;
    error = "";
    status = "";
    try {
      const res = await core.runAskLater(item.id);
      if (res.ok) {
        status = res.result ? `Ran exact step: ${res.result}` : "Ran exact approved step.";
      } else {
        status = res.why || "Step did not complete.";
      }
      if (res.undo_key && res.chat_id) {
        replayUndo = { undo_key: res.undo_key, chat_id: res.chat_id };
      } else {
        onresolved?.();
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function decline(): Promise<void> {
    if (busy) return;
    busy = true;
    error = "";
    status = "";
    try {
      const res = await core.dismissAskLater(item.id);
      if (!res.dismissed) {
        status = "This approval was already resolved or expired.";
      }
      onresolved?.();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function undoReplay(): Promise<void> {
    if (!replayUndo || busy) return;
    busy = true;
    error = "";
    try {
      const res = await core.undoTask(replayUndo.undo_key, replayUndo.chat_id);
      undoResult = res;
      if (!res.skipped?.length) {
        replayUndo = null;
        onresolved?.();
      }
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }
</script>

<div class="approval-replay" role="region" aria-label="Frozen step approval">
  <div class="ar-head">
    <b>Exact frozen step: <code>{item.tool}</code></b>
    <span class="ar-pill">{item.risk}</span>
  </div>
  {#if item.preview}
    <p class="ar-preview">{item.preview}</p>
  {/if}
  {#if destination}
    <p class="ar-meta"><b>Destination:</b> <code>{destination}</code></p>
  {/if}
  <pre class="ar-args">{JSON.stringify(item.arguments, null, 2)}</pre>
  <p class="ar-meta">
    {item.reason} · Watch rev {item.watch_revision} · Expires {formatExpiry(item.expires_at)}
  </p>
  {#if status}
    <p class="ar-status" role="status">{status}</p>
  {/if}
  {#if undoResult}
    <p class="ar-status" role="status">
      Reversed {undoResult.undone} change{undoResult.undone === 1 ? "" : "s"}.
      {#if undoResult.skipped?.length}
        Skipped: {undoResult.skipped.map((s) => `${s.path} (${s.why})`).join("; ")}
      {/if}
    </p>
  {/if}
  {#if error}
    <p class="ar-err" role="alert">{error}</p>
  {/if}
  <div class="ar-actions">
    {#if replayUndo}
      <button type="button" class="ghost sm" disabled={busy} onclick={undoReplay}>
        Undo changes
      </button>
      <button type="button" class="ghost sm" disabled={busy} onclick={() => onresolved?.()}>
        Done
      </button>
    {:else}
      <button type="button" class="primary sm" disabled={busy} onclick={approveAndRun}>
        {busy ? "Running…" : "Approve & Run exact step"}
      </button>
      <button type="button" class="ghost sm" disabled={busy} onclick={decline}>
        Decline step
      </button>
    {/if}
  </div>
</div>

<style>
  .approval-replay {
    margin-top: 6px;
    padding: 9px 10px;
    background: var(--warn-soft);
    border: 2px solid var(--navy);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .ar-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    font-size: 12px;
    color: var(--navy);
  }
  .ar-pill {
    font-size: 10px;
    font-weight: 750;
    padding: 1px 6px;
    background: var(--cream);
    border: 1px solid var(--navy);
    color: var(--navy);
  }
  .ar-preview {
    margin: 0;
    font-size: 12px;
    color: var(--ink);
  }
  .ar-args {
    margin: 0;
    padding: 6px 8px;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    line-height: 1.4;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: var(--surface-raised);
    border: 1px solid var(--line-strong);
    color: var(--navy);
    max-height: 180px;
    overflow: auto;
  }
  .ar-meta {
    margin: 0;
    font-size: 11px;
    color: var(--muted);
    overflow-wrap: anywhere;
  }
  .ar-status {
    margin: 0;
    font-size: 11.5px;
    color: var(--navy);
  }
  .ar-err {
    margin: 0;
    font-size: 11.5px;
    color: var(--dest-ink);
  }
  .ar-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .sm {
    min-height: 26px;
    padding: 3px 9px;
    font-size: 11.5px;
  }
</style>
