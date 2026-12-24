<script lang="ts">
  // Compact Companion Control Center HUD (ADR-0058, ADR-0059).
  // Anchored beside the character on Summon or quick peek; 1-click expand to full Chat.
  // Headers and primary actions stay pinned while tall bodies scroll cleanly.
  import { core } from "../../core/client.svelte";
  import type { SelectionAttachment } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import ApprovalCard from "../chat/ApprovalCard.svelte";
  import { cutShort } from "../chat/format";
  import { lookUpService, type SignInLook } from "../chat/signInAgain";
  import WaitingCard from "../chat/WaitingCard.svelte";
  import { parseQuickReminder, safeReminderTitle } from "./quickReminder";
  import ResourceStrip from "./ResourceStrip.svelte";
  import SelectionChip from "./SelectionChip.svelte";
  import TaskStepsCard from "./TaskStepsCard.svelte";
  import UndoDrawer from "./UndoDrawer.svelte";

  let {
    left = true,
    selection = $bindable<SelectionAttachment | null>(null),
    blockedReason = null,
    pendingActions = 0,
    onexpand,
    onclose,
  }: {
    left?: boolean;
    selection?: SelectionAttachment | null;
    blockedReason?: string | null;
    pendingActions?: number;
    onexpand: (opts?: { tab?: "chat" | "inbox" }) => void;
    onclose: () => void;
  } = $props();

  let text = $state("");
  let input: HTMLInputElement | undefined = $state();
  let undoOpen = $state(false);
  let chipStatus = $state("");
  let chipBusy = $state(false);
  let remindPrompt = $state<{ reason: string; dateAt: string; error: string } | null>(null);

  // Zero-token deterministic selection chips (ADR-0059 Wave 2): never warm standby unless the
  // user explicitly clicks a model action ("Summarize locally").
  interface QuickChip {
    id: string;
    label: string;
    kind: "watch_page" | "watch_folder" | "remind" | "summarize";
    value: string;
  }

  const selectionChips = $derived.by<QuickChip[]>(() => {
    const raw = selection?.text?.trim();
    if (!raw) return [];
    const chips: QuickChip[] = [];
    const urlMatch = raw.match(/https:\/\/[^\s<>"'`]+/i);
    if (urlMatch) {
      const cleaned = urlMatch[0].replace(/[.,;:!?)}\]]+$/, "");
      try {
        const parsed = new URL(cleaned);
        if (parsed.protocol === "https:") {
          chips.push({ id: "page", label: "Watch page", kind: "watch_page", value: parsed.toString() });
        }
      } catch {
        /* ignore malformed URL */
      }
    }
    const pathMatch = raw.match(/^[A-Za-z]:\\[^\r\n<>|?*"]+$/);
    if (pathMatch) {
      chips.push({ id: "folder", label: "Watch folder", kind: "watch_folder", value: pathMatch[0] });
    }
    if (
      /\b(tomorrow|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|in \d+\s*(?:min|hour)|every \d+\s*(?:min|hour)|at \d{1,2}(?::\d{2})?|\d{4}-\d{2}-\d{2})\b/i.test(
        raw,
      )
    ) {
      chips.push({ id: "remind", label: "Remind me", kind: "remind", value: raw.slice(0, 160) });
    }
    chips.push({ id: "summarize", label: "Summarize locally", kind: "summarize", value: raw });
    return chips.slice(0, 3);
  });

  // Reset any open reminder clarification when selection clears.
  $effect(() => {
    if (!selection) remindPrompt = null;
  });

  async function proposeDatedReminder(e: SubmitEvent): Promise<void> {
    e.preventDefault();
    const current = remindPrompt;
    if (!current || chipBusy || !core.connected) return;
    const picked = new Date(current.dateAt);
    if (!current.dateAt || Number.isNaN(picked.getTime())) {
      remindPrompt = { ...current, error: "Pick a valid date and time." };
      return;
    }
    if (picked.getTime() <= Date.now()) {
      remindPrompt = { ...current, error: "Pick a date and time that is still ahead." };
      return;
    }
    chipBusy = true;
    chipStatus = "";
    try {
      const whenLabel = picked.toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
      await core.createWatch({
        name: safeReminderTitle(whenLabel),
        kind: "time",
        target: { at: picked.toISOString(), label: "Reminder from Summon" },
        level: "suggest",
        status: "proposed",
      });
      remindPrompt = null;
      selection = null;
      chipStatus = `Proposed reminder for ${whenLabel} added to Inbox for your approval.`;
    } catch (err) {
      remindPrompt = { ...current, error: String((err as Error).message ?? err) };
    } finally {
      chipBusy = false;
    }
  }

  async function runChip(chip: QuickChip): Promise<void> {
    if (chipBusy || !core.connected) return;
    chipStatus = "";
    remindPrompt = null;
    if (chip.kind === "summarize") {
      if (!canSend || !selection || isCloud) return;
      const sel = selection;
      selection = null;
      text = "";
      await core.submit("Summarize this concisely.", [], sel);
      return;
    }
    if (chip.kind === "remind") {
      const parsed = parseQuickReminder(chip.value);
      if (parsed.kind === "clarify") {
        // Never guess "+30 minutes" — ask the user to confirm the exact date/time.
        remindPrompt = {
          reason: parsed.reason,
          dateAt: parsed.suggestedLocalInput,
          error: "",
        };
        return;
      }
      chipBusy = true;
      try {
        if (parsed.kind === "in") {
          await core.createWatch({
            name: safeReminderTitle(parsed.summary),
            kind: "time",
            target: { in_minutes: parsed.minutes, label: "Reminder from Summon" },
            level: "suggest",
            status: "proposed",
          });
          chipStatus = `Proposed reminder (${parsed.summary}) added to Inbox for your approval.`;
        } else if (parsed.kind === "every") {
          await core.createWatch({
            name: safeReminderTitle(parsed.summary),
            kind: "time",
            target: { every_minutes: parsed.minutes, label: "Reminder from Summon" },
            level: "suggest",
            status: "proposed",
          });
          chipStatus = `Proposed repeating reminder (${parsed.summary}) added to Inbox for your approval.`;
        } else {
          await core.createWatch({
            name: safeReminderTitle(parsed.summary),
            kind: "time",
            target: { at: parsed.iso, label: "Reminder from Summon" },
            level: "suggest",
            status: "proposed",
          });
          chipStatus = `Proposed reminder for ${parsed.summary} added to Inbox for your approval.`;
        }
        selection = null;
      } catch (e) {
        chipStatus = String((e as Error).message ?? e);
      } finally {
        chipBusy = false;
      }
      return;
    }

    chipBusy = true;
    try {
      if (chip.kind === "watch_page") {
        const host = (() => {
          try {
            return new URL(chip.value).hostname;
          } catch {
            return "page";
          }
        })();
        await core.createWatch({
          name: `Watch ${host}`.slice(0, 80),
          kind: "page",
          target: { url: chip.value },
          level: "notice",
          status: "proposed",
        });
        chipStatus = `Proposed page automation for ${host} added to Inbox for your approval.`;
      } else if (chip.kind === "watch_folder") {
        const base = chip.value.split(/[\\/]/).filter(Boolean).pop() ?? "folder";
        await core.createWatch({
          name: `Watch ${base}`.slice(0, 80),
          kind: "folder",
          target: { path: chip.value },
          predicate: { on: "added" },
          level: "notice",
          status: "proposed",
        });
        chipStatus = `Proposed folder automation for ${base} added to Inbox for your approval.`;
      }
      selection = null;
    } catch (e) {
      chipStatus = String((e as Error).message ?? e);
    } finally {
      chipBusy = false;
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

  // Deduplicated inbox badge count; Inbox button remains reachable even at zero.
  const inboxTotal = $derived(core.unreadNotices + pendingActions);
  const inboxTitle = $derived.by(() => {
    const parts: string[] = [];
    if (pendingActions > 0) parts.push(`${pendingActions} pending action${pendingActions === 1 ? "" : "s"}`);
    if (core.unreadNotices > 0) parts.push(`${core.unreadNotices} unread notice${core.unreadNotices === 1 ? "" : "s"}`);
    return parts.length ? `Open Inbox (${parts.join(", ")})` : "Open Inbox";
  });

  // A task that stopped for a service's sign-in says only that (ADR-0078 §6).
  const signInNeeded = $derived(core.lastEnd?.kind === "auth_expired" ? (core.lastEnd.reconnect ?? null) : null);
  const hasScrollContent = $derived(
    undoOpen ||
      core.approvals.length > 0 ||
      core.waiting !== null ||
      core.busy ||
      core.stopped ||
      Boolean(core.lastOutcome) ||
      Boolean(signInNeeded) ||
      Boolean(remindPrompt),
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
    if (blockedReason === "no_text_access") {
      return "This app doesn't share its selected text with SPA. Copy and paste it instead.";
    }
    return "";
  });

  // SPA's question to the user, the last thing it said (ADR-0066).
  const question = $derived([...core.chat].reverse().find((c) => c.kind === "agent" && c.outcome === "asked"));
  const wasCutShort = $derived(cutShort({ end: core.lastEnd ?? undefined }));
  // Signing in elsewhere must not leave the HUD asking for it: follow the service's real state.
  let serviceLook = $state<SignInLook>("sign_in");
  $effect(() => {
    const service = signInNeeded;
    serviceLook = "sign_in";
    if (!service) return;
    const read = () =>
      void lookUpService((method) => core.request(method), service)
        .then((look) => (serviceLook = look))
        .catch(() => {});
    read();
    return core.onEvent((method, p) => {
      if (method === "mcp.sign_in" && p?.server_id === service.server_id && p.state === "done") serviceLook = "signed_in";
      else if (method === "settings.changed" || method === "mcp.connected" || method === "mcp.tools_changed") read();
    });
  });

  async function send(): Promise<void> {
    const t = text.trim();
    const sel = selection;
    if ((!t && !sel) || !canSend) return;
    text = "";
    selection = null;
    remindPrompt = null;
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
        <button
          type="button"
          class="ic notice-btn"
          title={inboxTitle}
          aria-label={inboxTitle}
          onclick={() => onexpand({ tab: "inbox" })}
        >
          <Icon name="bell" size={12} />
          {#if inboxTotal > 0}
            <span class="pip" aria-hidden="true">{inboxTotal > 9 ? "9+" : inboxTotal}</span>
          {/if}
        </button>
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

    <div class="hstrip">
      <ResourceStrip active={true} />
    </div>

    {#if hasScrollContent}
      <div class="hbody">
        {#if undoOpen}
          <UndoDrawer open={undoOpen} onclose={() => (undoOpen = false)} />
        {/if}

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
        {:else if signInNeeded}
          <div class="outcome" class:unsure={serviceLook !== "signed_in"} role="status">
            <Icon name={serviceLook === "signed_in" ? "check" : "warn"} size={12} />
            <span>
              {#if serviceLook === "signed_in"}Signed in to <bdi>{signInNeeded.name}</bdi>. Send your message again to go on.
              {:else if serviceLook === "key"}Check the key for <bdi>{signInNeeded.name}</bdi> to go on.
              {:else if serviceLook === "gone"}This connection to <bdi>{signInNeeded.name}</bdi> was removed from SPA.
              {:else if serviceLook === "off"}<bdi>{signInNeeded.name}</bdi> is turned off in Settings.
              {:else}Sign in to <bdi>{signInNeeded.name}</bdi> again to go on.{/if}
            </span>
            <button type="button" class="ghost sm" onclick={() => onexpand({ tab: "chat" })}>View in chat</button>
          </div>
        {:else if core.lastOutcome === "asked" && question}
          <div class="outcome ask" role="status">
            <span>{question.text}</span>
            {#if question.choices?.length}
              <div class="answers" role="group" aria-label="Answers">
                {#each question.choices as choice}
                  <button type="button" class="sm" disabled={!canSend} onclick={() => core.submit(choice)}>{choice}</button>
                {/each}
              </div>
            {/if}
          </div>
        {:else if core.lastOutcome}
          <div class="outcome" class:unsure={core.lastOutcome === "unsure" || wasCutShort} role="status">
            <Icon name={core.lastOutcome === "unsure" || wasCutShort ? "warn" : "check"} size={12} />
            <span>{wasCutShort ? "Stopped before finishing. Say 'continue' to go on." : core.lastOutcome === "unsure" ? "Finished — please double-check the result." : "Done."}</span>
            <button type="button" class="ghost sm" onclick={() => onexpand({ tab: "chat" })}>View in chat</button>
          </div>
        {/if}

        {#if remindPrompt}
          <form class="remind-box" onsubmit={proposeDatedReminder}>
            <b>Confirm reminder time</b>
            <p class="privacy-note">{remindPrompt.reason}</p>
            <input
              type="datetime-local"
              aria-label="Reminder date and time"
              bind:value={remindPrompt.dateAt}
              required
            />
            {#if remindPrompt.error}
              <p class="err" role="alert">{remindPrompt.error}</p>
            {/if}
            <div class="remind-acts">
              <button type="button" class="ghost sm" onclick={() => (remindPrompt = null)} disabled={chipBusy}>
                Cancel
              </button>
              <button type="submit" class="primary sm" disabled={chipBusy || !remindPrompt.dateAt}>
                {chipBusy ? "Saving…" : "Propose reminder"}
              </button>
            </div>
          </form>
        {/if}
      </div>
    {/if}

    {#if !core.stopped}
      <div class="hfoot" class:divided={hasScrollContent}>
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
            {#if selectionChips.length > 0}
              <div class="quick-chips" role="group" aria-label="Quick actions for selection">
                {#each selectionChips as chip (chip.id)}
                  <button
                    type="button"
                    class="qchip"
                    disabled={chipBusy || (chip.kind === "summarize" && (!canSend || isCloud))}
                    title={
                      chip.kind === "summarize" && isCloud
                        ? "Switch to a local model to summarize selections locally"
                        : undefined
                    }
                    onclick={() => runChip(chip)}
                  >
                    {chip.label}
                  </button>
                {/each}
              </div>
            {/if}
          {/if}
          {#if chipStatus}
            <p class="privacy-note" role="status">{chipStatus}</p>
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
      </div>
    {/if}
  </section>
  <span class="tail" aria-hidden="true"></span>
</div>

<style>
  .hud-wrap {
    position: relative;
    flex: none;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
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
    flex: 0 1 auto;
    min-height: 0;
    max-height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--paper);
    border: 2px solid var(--navy);
    overflow: hidden;
  }
  .hhead {
    flex: none;
    display: flex;
    align-items: center;
    gap: 6px;
    min-height: 38px;
    padding: 4px 6px 4px 8px;
    background: var(--navy);
    color: var(--cream);
  }
  .hstrip {
    flex: none;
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
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 9px 10px;
    overflow-y: auto;
    user-select: text;
    cursor: auto;
  }
  /* Children keep their natural height so .hbody is the one scroll area. */
  .hbody > :global(*) {
    flex: none;
  }
  .hbody :global(.approval .actions) {
    bottom: -9px;
  }
  .hbody :global(button) {
    user-select: none;
  }
  .hfoot {
    flex: none;
    padding: 9px 10px 10px;
    background: var(--paper);
  }
  .hfoot.divided {
    border-top: 2px solid var(--cream);
    padding-top: 8px;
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
  .outcome.ask {
    flex-direction: column; align-items: stretch; gap: 8px;
    background: var(--surface-raised); border-color: var(--navy); color: var(--ink);
  }
  .answers { display: flex; flex-wrap: wrap; gap: 6px; }
  .outcome.unsure {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .outcome span {
    flex: 1;
    font-weight: 650;
  }
  .remind-box {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 8px 9px;
    background: var(--surface-raised);
    border: 2px solid var(--navy);
  }
  .remind-box b {
    font-size: 12px;
    color: var(--navy);
  }
  .remind-box input {
    width: 100%;
    min-height: 30px;
    font-size: 12px;
  }
  .remind-acts {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }
  .err {
    margin: 0;
    font-size: 11px;
    color: var(--dest);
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
  .quick-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .qchip {
    min-height: 24px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 650;
    background: var(--surface-raised);
    border: 1.5px solid var(--navy);
    color: var(--navy);
    cursor: pointer;
  }
  .qchip:hover:not(:disabled) {
    background: var(--cream);
  }
  .qchip:disabled {
    opacity: 0.55;
    cursor: default;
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
    bottom: clamp(28px, calc(var(--head-bottom, 80px) - 8px), calc(100% - 56px));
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
