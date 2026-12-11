<script lang="ts">
  // Compact Companion Control Center HUD (ADR-0058, ADR-0059).
  // Anchored beside the character on Summon or quick peek; 1-click expand to full Chat.
  import { core } from "../../core/client.svelte";
  import type { SelectionAttachment } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import ApprovalCard from "../chat/ApprovalCard.svelte";
  import WaitingCard from "../chat/WaitingCard.svelte";
  import ResourceStrip from "./ResourceStrip.svelte";
  import SelectionChip from "./SelectionChip.svelte";
  import TaskStepsCard from "./TaskStepsCard.svelte";
  import UndoDrawer from "./UndoDrawer.svelte";

  let {
    left = true,
    selection = $bindable<SelectionAttachment | null>(null),
    blockedReason = null,
    onexpand,
    onclose,
  }: {
    left?: boolean;
    selection?: SelectionAttachment | null;
    blockedReason?: string | null;
    onexpand: (opts?: { tab?: "chat" | "inbox" }) => void;
    onclose: () => void;
  } = $props();

  let text = $state("");
  let input: HTMLInputElement | undefined = $state();
  let undoOpen = $state(false);
  let warmedForStandby = false;

  $effect(() => {
    if (core.model.state !== "standby") warmedForStandby = false;
  });

  function maybeWarm(): void {
    if (core.connected && core.model.state === "standby" && !warmedForStandby) {
      warmedForStandby = true;
      void core.warmModel().catch(() => {});
    }
  }

  export function focus(): void {
    input?.focus();
  }

  const isCloud = $derived(Boolean(core.model.cloud));
  const badgeLabel = $derived.by(() => {
    if (isCloud) {
      const text = core.model.label || core.model.cloud || "Cloud";
      return /^cloud\b/i.test(text) ? text : `Cloud · ${text}`;
    }
    if (core.standby) return "Standby";
    const name = core.model.label || core.model.alias || core.model.state || "Offline";
    return /^local\b/i.test(name) ? name : `Local · ${name}`;
  });

  const canSend = $derived(
    core.connected &&
      !core.stopped &&
      !core.busy &&
      !["missing", "error", "measuring"].includes(core.model.state),
  );

  const blockedNote = $derived.by(() => {
    if (!blockedReason) return "";
    if (blockedReason === "private_window" || blockedReason === "private_app") {
      return "Selection skipped in private/protected window.";
    }
    if (blockedReason === "password_field" || blockedReason === "password_check_failed") {
      return "Selection skipped in password field.";
    }
    if (blockedReason === "excluded_app") {
      return "Selection skipped (excluded app).";
    }
    if (blockedReason === "timeout") {
      return "Could not read the selection in time. Press Summon again to retry.";
    }
    return "";
  });

  async function send(): Promise<void> {
    const t = text.trim();
    const sel = selection;
    if ((!t && !sel) || !canSend) return;
    text = "";
    selection = null;
    await core.submit(t, [], sel);
  }
</script>

<div class="hud-wrap" class:left>
  <section class="hud" aria-label="SPA quick control">
    <header class="hhead" data-tauri-drag-region>
      <span class="badge" class:cloud={isCloud} class:standby={core.standby && !isCloud} title={badgeLabel} data-tauri-drag-region>
        <Icon name={isCloud ? "globe" : "cpu"} size={11} />
        <span>{badgeLabel}</span>
      </span>
      <span class="htools">
        {#if core.unreadNotices > 0}
          <button
            type="button"
            class="ic notice-btn"
            title={`${core.unreadNotices} proactive update${core.unreadNotices === 1 ? "" : "s"}`}
            aria-label={`Open inbox (${core.unreadNotices} unread)`}
            onclick={() => onexpand({ tab: "inbox" })}
          >
            <Icon name="bell" size={12} />
            <span class="pip">{core.unreadNotices > 9 ? "9+" : core.unreadNotices}</span>
          </button>
        {/if}
        <button
          type="button"
          class="ic"
          class:on={undoOpen}
          title="Undo recent file changes"
          aria-label="Undo drawer"
          aria-pressed={undoOpen}
          onclick={() => (undoOpen = !undoOpen)}
        >
          <Icon name="undo" size={12} />
        </button>
        <button
          type="button"
          class="ic"
          title="Open full chat"
          aria-label="Open full chat"
          onclick={() => onexpand({ tab: "chat" })}
        >
          <Icon name="expand" size={12} />
        </button>
        <button
          type="button"
          class="ic"
          title="Close (Esc)"
          aria-label="Close control HUD"
          onclick={onclose}
        >
          <Icon name="close" size={11} />
        </button>
      </span>
    </header>

    <ResourceStrip active={true} />
    <UndoDrawer open={undoOpen} onclose={() => (undoOpen = false)} />

    <div class="hbody">
      {#if core.approvals.length > 0}
        <ApprovalCard
          approval={core.approvals[0]}
          modelLabel={core.model.label ?? core.model.alias}
          {isCloud}
        />
        {#if core.approvals.length > 1}
          <p class="more-note">+{core.approvals.length - 1} more approval waiting</p>
        {/if}
      {:else if core.waiting !== null}
        <WaitingCard reason={core.waiting} action={core.waitingAction} />
      {:else if core.busy || core.stopped}
        <TaskStepsCard />
      {:else if core.lastOutcome}
        <div class="outcome" class:unsure={core.lastOutcome === "unsure"} role="status">
          <Icon name={core.lastOutcome === "unsure" ? "warn" : "check"} size={12} />
          <span>{core.lastOutcome === "unsure" ? "Finished — please double-check the result." : "Done."}</span>
          <button type="button" class="ghost sm" onclick={() => onexpand({ tab: "chat" })}>View in chat</button>
        </div>
      {/if}

      {#if !core.stopped}
        <form
          class="cmd"
          onsubmit={(e) => {
            e.preventDefault();
            void send();
          }}
        >
          {#if selection}
            <div class="chip-row">
              <SelectionChip {selection} onremove={() => (selection = null)} />
            </div>
          {/if}
          {#if blockedNote}
            <p class="privacy-note" role="status">{blockedNote}</p>
          {/if}
          <div class="input-row">
            <input
              bind:this={input}
              bind:value={text}
              type="text"
              placeholder={core.standby
                ? "Ask SPA anything (wakes model)…"
                : core.busy
                  ? "Working on it…"
                  : "Ask SPA anything…"}
              aria-label="Quick command to SPA"
              disabled={!canSend}
              onfocus={maybeWarm}
              oninput={maybeWarm}
            />
            <button
              type="submit"
              class="primary send-btn"
              aria-label="Send"
              disabled={!canSend || (!text.trim() && !selection)}
            >
              <Icon name="send" size={13} />
            </button>
          </div>
        </form>
      {/if}
    </div>
  </section>
  <span class="tail" aria-hidden="true"></span>
</div>

<style>
  .hud-wrap {
    position: relative;
    flex: none;
    width: min(var(--hud-w, 336px), max(0px, calc(100vw - var(--stage-w))));
    max-height: min(var(--hud-h, 380px), 100vh);
    padding: 6px 6px 20px 14px;
    filter: drop-shadow(3px 3px 0 rgba(18, 26, 44, 0.3));
    animation: hud-pop 160ms cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .hud-wrap.left {
    padding: 6px 14px 20px 6px;
  }
  @keyframes hud-pop {
    from {
      opacity: 0;
      translate: 0 5px;
    }
  }
  .hud {
    width: 100%;
    max-height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--paper);
    border: 2px solid var(--navy);
    overflow: hidden;
  }
  .hhead {
    display: flex;
    align-items: center;
    gap: 6px;
    min-height: 38px;
    padding: 4px 6px 4px 8px;
    background: var(--navy);
    color: var(--cream);
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    flex: 1;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 750;
    background: var(--navy-2);
    border: 1px solid var(--navy-border);
    color: var(--cream);
  }
  .badge span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .badge.cloud {
    background: #1d3c68;
    border-color: #6aa8e8;
    color: #eef6ff;
  }
  .badge.standby {
    color: var(--line);
  }
  .htools {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex: none;
  }
  .ic {
    position: relative;
    width: 26px;
    height: 26px;
    min-height: 26px;
    padding: 0;
    display: grid;
    place-items: center;
    border: 0;
    background: transparent;
    color: var(--cream);
    box-shadow: none;
  }
  .ic:hover:not(:disabled) {
    background: rgba(244, 236, 216, 0.16);
    box-shadow: none;
  }
  .ic.on {
    background: rgba(244, 236, 216, 0.24);
    color: var(--gold);
  }
  .notice-btn .pip {
    position: absolute;
    top: 1px;
    right: 1px;
    min-width: 13px;
    height: 13px;
    padding: 0 2px;
    background: var(--gold);
    color: var(--navy);
    font-size: 9px;
    font-weight: 800;
    line-height: 13px;
    text-align: center;
  }
  .hbody {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 9px 10px 10px;
    overflow-y: auto;
    user-select: text;
    cursor: auto;
  }
  .hbody :global(button) {
    user-select: none;
  }
  .more-note {
    margin: -3px 0 0;
    font-size: 11px;
    color: var(--muted);
    text-align: right;
  }
  .outcome {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 6px 8px;
    font-size: 11.5px;
    background: var(--ok-soft);
    border: 2px solid var(--ok);
    color: var(--ok);
  }
  .outcome.unsure {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .outcome span {
    flex: 1;
    font-weight: 650;
  }
  .sm {
    min-height: 24px;
    padding: 2px 7px;
    font-size: 11px;
  }
  .cmd {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .chip-row {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }
  .privacy-note {
    margin: 0;
    font-size: 11px;
    color: var(--muted);
  }
  .input-row {
    display: flex;
    gap: 5px;
    align-items: stretch;
  }
  .input-row input {
    flex: 1;
    min-width: 0;
    min-height: 34px;
    padding: 6px 9px;
    font-size: 12.5px;
    border: 2px solid var(--navy);
  }
  .send-btn {
    width: 36px;
    min-height: 34px;
    padding: 0;
    flex: none;
  }
  .tail {
    position: absolute;
    bottom: 34px;
    width: 10px;
    height: 16px;
    background: var(--navy);
    left: 5px;
    clip-path: polygon(100% 0, 0 50%, 100% 100%);
  }
  .hud-wrap.left .tail {
    left: auto;
    right: 5px;
    clip-path: polygon(0 0, 100% 50%, 0 100%);
  }
  @media (prefers-reduced-motion: reduce) {
    .hud-wrap {
      animation: none !important;
    }
  }
</style>
