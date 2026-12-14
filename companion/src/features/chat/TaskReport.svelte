<script lang="ts">
  // What a task changed on this PC, written by the core from its records, not by the model
  // (ADR-0045): each file change, escalated effort steps (ADR-0056), optional "Watch this folder"
  // offer (ADR-0060), what SPA could not track, and Undo task.
  import { core } from "../../core/client.svelte";
  import type { ChatItem, FileChange } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { label } from "./format";

  let { item }: { item: ChatItem } = $props();
  const report = $derived(item.report!);
  const undo = $derived(item.undo);
  let working = $state(false);
  let watching = $state<"idle" | "working" | "done">("idle");
  let checkingBack = $state<"idle" | "working" | "done">("idle");
  let error = $state("");

  const name = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;
  const folderOf = (p: string) => p.split(/[\\/]/).slice(0, -1).join("\\");

  function describe(c: FileChange): { verb: string; what: string; note?: string } {
    switch (c.kind) {
      case "created":
        return { verb: c.folder ? "New folder" : "New file", what: name(c.path) };
      case "moved":
        return folderOf(c.path) === folderOf(c.to ?? "")
          ? { verb: "Renamed", what: `${name(c.path)} → ${name(c.to ?? "")}` }
          : { verb: "Moved", what: `${name(c.path)} → ${name(folderOf(c.to ?? ""))}` };
      case "deleted":
        return { verb: "Deleted", what: name(c.path), note: "in the Recycle Bin" };
      case "overwritten":
        return { verb: "Replaced", what: name(c.path), note: "old version in the Recycle Bin" };
      default:
        return { verb: "Deleted or replaced", what: name(c.path), note: "for good: no Recycle Bin" };
    }
  }

  const permanent = $derived(report.changes.filter((c) => c.kind === "permanent").length);
  // After Undo, the changes that were left as they are keep their normal look.
  const kept = $derived(new Set((undo?.skipped ?? []).map((s) => `${s.kind}|${s.path}`)));
  const total = $derived(report.changes.length + report.more);
  const escalated = $derived(report.escalated?.count ?? report.escalated_steps ?? 0);

  // Offer a lightweight "Watch this folder" button when the report explicitly names a watchable
  // allowed folder or when all touched files share a single folder.
  const watchFolder = $derived.by(() => {
    if (report.watchable_folder) return report.watchable_folder;
    const dirs = new Set(
      report.changes
        .map((c) => (c.folder ? c.path : folderOf(c.to || c.path)))
        .filter((d) => d.length > 0),
    );
    return dirs.size === 1 ? [...dirs][0] : "";
  });

  async function undoTask(): Promise<void> {
    working = true;
    error = "";
    try {
      item.undo = await core.undoTask(report.undo_key, core.chatId);
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      working = false;
    }
  }

  async function watchThisFolder(): Promise<void> {
    if (!watchFolder || watching !== "idle") return;
    watching = "working";
    error = "";
    try {
      await core.createWatch({
        name: `Watch ${name(watchFolder)}`,
        kind: "folder",
        target: watchFolder,
        level: "notice",
        enabled: true,
      });
      watching = "done";
      void core.listWatches().catch(() => {});
    } catch (e) {
      error = String((e as Error).message ?? e);
      watching = "idle";
    }
  }
  async function checkBackInTenMin(): Promise<void> {
    if (checkingBack !== "idle") return;
    checkingBack = "working";
    error = "";
    try {
      const labelText = core.chatTitle ? `Check back: ${core.chatTitle}`.slice(0, 80) : "Check back on task";
      await core.createWatch({
        name: labelText,
        kind: "time",
        target: { in_minutes: 10, label: labelText },
        instruction: "Follow up on this task",
        level: "suggest",
        status: "proposed",
      });
      checkingBack = "done";
      void core.listWatches().catch(() => {});
    } catch (e) {
      error = String((e as Error).message ?? e);
      checkingBack = "idle";
    }
  }
</script>

<section class="report" class:undone={!!undo} aria-label="What this task changed">
  <header>
    <Icon name="folder" size={12} />
    <b>{undo ? "Undone" : `Changed ${total} ${total === 1 ? "thing" : "things"} on this PC`}</b>
    {#if escalated > 0}
      <span class="effort-pill" title="Steps where SPA switched to deeper thinking">
        <Icon name="bolt" size={9} /> {escalated} deep {escalated === 1 ? "step" : "steps"}
      </span>
    {/if}
  </header>

  {#if report.changes.length}
    <ul>
      {#each report.changes as c}
        {@const d = describe(c)}
        <li class:gone={c.kind === "permanent"} class:kept={kept.has(`${c.kind}|${c.path}`)} title={c.to ? `${c.path} → ${c.to}` : c.path}>
          <span class="verb">{d.verb}</span> <span class="what">{d.what}</span>
          {#if d.note}<span class="note">{d.note}</span>{/if}
        </li>
      {/each}
      {#if report.more}<li class="more">and {report.more} more</li>{/if}
    </ul>
  {/if}

  {#if report.untracked.length}
    <p class="untracked">
      <Icon name="info" size={11} />
      <span>
        <b>Not tracked, so not undoable here:</b>
        {report.untracked.map((u) => `${label(u.tool)}${u.count > 1 ? ` ×${u.count}` : ""}`).join(", ")}
      </span>
    </p>
  {/if}

  {#if undo}
    <p class="result">
      <Icon name="check" size={11} />
      {undo.undone} {undo.undone === 1 ? "change" : "changes"} reversed{undo.skipped.length ? `, ${undo.skipped.length} left as they are:` : "."}
    </p>
    {#if undo.skipped.length}
      <ul class="skipped">
        {#each undo.skipped as s}
          <li title={s.path}><span class="what">{name(s.path)}</span> <span class="note">{s.why}</span></li>
        {/each}
      </ul>
    {/if}
  {:else}
    <div class="actions">
      {#if watchFolder}
        <button
          type="button"
          class="ghost watch-btn"
          onclick={watchThisFolder}
          disabled={watching !== "idle" || core.busy}
          title={`Create a quiet notice watch on ${watchFolder}`}
        >
          <Icon name={watching === "done" ? "check" : "bell"} size={10} />
          {watching === "working" ? "Adding…" : watching === "done" ? "Watching folder" : "Watch this folder"}
        </button>
      {:else}
        <button
          type="button"
          class="ghost watch-btn"
          onclick={checkBackInTenMin}
          disabled={checkingBack !== "idle" || core.busy}
          title="Propose a one-time 10-minute reminder in your Inbox"
        >
          <Icon name={checkingBack === "done" ? "check" : "bell"} size={10} />
          {checkingBack === "working" ? "Adding…" : checkingBack === "done" ? "Reminder proposed" : "Check back in 10 min"}
        </button>
      {/if}
      <span class="spacer"></span>
      {#if permanent}<span class="hint">{permanent} can't be undone</span>{/if}
      {#if report.undoable}
        <button class="undo" onclick={undoTask} disabled={working || core.busy} title={core.busy ? "Wait for the running task" : "Reverse this task's file changes"}>
          {working ? "Undoing…" : "Undo task"}
        </button>
      {/if}
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</section>

<style>
  .report {
    align-self: stretch; display: flex; flex-direction: column; gap: 7px; font-size: 11.5px; color: var(--ink);
    padding: 0 0 9px; background: var(--surface-raised); border: 2px solid var(--line);
    box-shadow: 0 2px 0 rgba(217, 204, 171, 0.45);
  }
  header {
    display: flex; align-items: center; gap: 7px; padding: 6px 10px; flex-wrap: wrap;
    background: var(--cream); border-bottom: 2px solid var(--line); color: var(--navy);
  }
  header b { font-weight: 700; font-size: 12px; }
  .effort-pill {
    margin-left: auto; display: inline-flex; align-items: center; gap: 3px;
    padding: 1px 6px; font-size: 10px; font-weight: 800;
    background: var(--warn-soft); border: 1px solid var(--gold); color: var(--warn-ink);
  }
  ul { margin: 0; padding: 0 10px; list-style: none; display: flex; flex-direction: column; gap: 4px; }
  /* On a narrow panel the note moves under the name rather than squeezing it. */
  li { display: flex; flex-wrap: wrap; align-items: baseline; column-gap: 6px; min-width: 0; }
  .verb { flex: none; font-weight: 700; color: var(--navy); }
  .what { flex: 1 1 auto; min-width: min(8em, 100%); max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .note { flex: none; margin-left: auto; font-size: 10.5px; color: var(--muted); }
  li.gone .verb { color: var(--dest); }
  .more { color: var(--muted); }
  .untracked, .result {
    display: flex; align-items: flex-start; gap: 6px; margin: 0 10px; line-height: 1.42; overflow-wrap: anywhere;
  }
  .untracked { padding: 6px 8px; background: var(--warn-soft); border: 1px solid var(--gold); color: var(--ink); }
  .untracked :global(svg), .result :global(svg) { flex: none; margin-top: 2px; color: var(--navy); }
  .result { font-weight: 700; color: var(--ok); }
  .skipped .what { color: var(--muted); }
  .actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; padding: 2px 10px 0; }
  .spacer { flex: 1; }
  .watch-btn { font-size: 11px; padding: 3px 8px; min-height: 26px; }
  .hint { font-size: 10.5px; color: var(--muted); }
  .undo { flex: none; font-size: 11px; font-weight: 700; padding: 4px 10px; border: 2px solid var(--navy); background: var(--surface-raised); color: var(--navy); }
  .undo:hover:not(:disabled) { background: var(--navy); color: var(--cream); }
  .undo:disabled { opacity: 0.55; cursor: default; }
  .report.undone { border-color: var(--line); opacity: 0.85; }
  .report.undone header { background: var(--paper); color: var(--muted); }
  .report.undone ul:not(.skipped) li:not(.kept) .what { text-decoration: line-through; color: var(--muted); }
  .error { margin: 0 10px; font-size: 11px; color: var(--dest); }
</style>
