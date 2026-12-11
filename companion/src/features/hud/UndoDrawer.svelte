<script lang="ts">
  // Collapsible Undo Drawer (ADR-0045, ADR-0059): lists recent undoable tasks across chats
  // and runs `task.undo` with explicit `chat_id` + `undo_key` without switching chats.
  import { core } from "../../core/client.svelte";
  import type { UndoableTask, UndoResult } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";

  let {
    open = false,
    onclose,
  }: {
    open?: boolean;
    onclose?: () => void;
  } = $props();

  let tasks = $state<UndoableTask[]>([]);
  let loading = $state(false);
  let error = $state("");
  let busyKey = $state("");
  let done = $state<Record<string, UndoResult>>({});

  async function refresh(): Promise<void> {
    if (!core.connected) return;
    loading = true;
    error = "";
    try {
      const res = await core.listUndoableTasks(null, 10);
      tasks = res.tasks ?? [];
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    if (open && core.connected) {
      void refresh();
    }
  });

  async function undoOne(task: UndoableTask): Promise<void> {
    if (busyKey || core.busy) return;
    busyKey = task.undo_key;
    error = "";
    try {
      const res = await core.undoTask(task.undo_key, task.chat_id);
      done = { ...done, [task.undo_key]: res };
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busyKey = "";
    }
  }
</script>

{#if open}
  <section class="drawer" aria-label="Recent undoable tasks">
    <header class="dhead">
      <Icon name="undo" size={12} />
      <b>Undo recent changes</b>
      <button type="button" class="icon-btn" title="Refresh" aria-label="Refresh undo list" onclick={refresh} disabled={loading}>
        <Icon name="refresh" size={11} />
      </button>
      {#if onclose}
        <button type="button" class="icon-btn" title="Close" aria-label="Close undo drawer" onclick={onclose}>
          <Icon name="close" size={10} />
        </button>
      {/if}
    </header>

    {#if loading && tasks.length === 0}
      <p class="empty">Loading undoable tasks…</p>
    {:else if tasks.length === 0}
      <p class="empty">No recent undoable file changes.</p>
    {:else}
      <ul class="list">
        {#each tasks as t (t.undo_key)}
          {@const res = done[t.undo_key]}
          <li class:undone={Boolean(res)}>
            <div class="info">
              <b title={t.chat_title || "Untitled chat"}>{t.chat_title || "Chat"}</b>
              <small>
                {#if res}
                  Reversed {res.undone} {res.undone === 1 ? "change" : "changes"}{res.skipped.length ? ` · ${res.skipped.length} left` : ""}
                {:else}
                  {t.change_count} {t.change_count === 1 ? "file change" : "file changes"}
                {/if}
              </small>
            </div>
            {#if res}
              <span class="done-badge"><Icon name="check" size={10} /> Undone</span>
            {:else}
              <button
                type="button"
                class="ghost sm"
                disabled={busyKey !== "" || core.busy}
                title={core.busy ? "Wait for the running task" : "Reverse this task's file changes"}
                onclick={() => undoOne(t)}
              >
                {busyKey === t.undo_key ? "Undoing…" : "Undo"}
              </button>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}

    {#if error}
      <p class="err" role="alert">{error}</p>
    {/if}
  </section>
{/if}

<style>
  .drawer {
    background: var(--surface);
    border-bottom: 2px solid var(--navy);
    display: flex;
    flex-direction: column;
    max-height: 200px;
  }
  .dhead {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 10px;
    background: var(--cream);
    border-bottom: 2px solid var(--line);
    color: var(--navy);
    font-size: 11.5px;
  }
  .dhead b {
    flex: 1;
    font-weight: 750;
  }
  .icon-btn {
    width: 22px;
    height: 22px;
    min-height: 22px;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--navy);
    box-shadow: none;
  }
  .icon-btn:hover:not(:disabled) {
    background: var(--gold-soft);
    box-shadow: none;
  }
  .list {
    list-style: none;
    margin: 0;
    padding: 0;
    overflow-y: auto;
  }
  .list li {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 7px 10px;
    border-top: 1px solid var(--cream);
  }
  .list li:first-child {
    border-top: 0;
  }
  .list li.undone {
    opacity: 0.72;
  }
  .info {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .info b {
    font-size: 12px;
    color: var(--navy);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .info small {
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .sm {
    min-height: 24px;
    padding: 2px 8px;
    font-size: 11px;
    flex: none;
  }
  .done-badge {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 10.5px;
    font-weight: 750;
    color: var(--ok);
    flex: none;
  }
  .empty {
    margin: 0;
    padding: 10px;
    font-size: 11.5px;
    color: var(--muted);
  }
  .err {
    margin: 0;
    padding: 6px 10px;
    font-size: 11px;
    color: var(--dest-ink);
    background: var(--dest-soft);
    border-top: 1px solid var(--dest);
  }
</style>
