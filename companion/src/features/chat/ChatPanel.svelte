<script lang="ts">
  // The chat: a pixel speech bubble beside the character, its tail pointing at the head from
  // the side facing it. Composes the header, Chat/Inbox tabs, Undo drawer, conversation, task bar and composer.
  import { tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { SelectionAttachment } from "../../core/types";
  import { openSettings } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import UndoDrawer from "../hud/UndoDrawer.svelte";
  import ProactiveInbox from "../inbox/ProactiveInbox.svelte";
  import { requestSettingsTab, updates } from "../updates/updates.svelte";
  import { hasUnseenWhatsNew, LATEST_RELEASE, markWhatsNewSeen, requestOpenWhatsNew } from "../whatsnew/releases";
  import ChatHeader from "./ChatHeader.svelte";
  import AutomationReview from "./AutomationReview.svelte";
  import ChatHistory from "./ChatHistory.svelte";
  import Composer from "./Composer.svelte";
  import MessageList from "./MessageList.svelte";
  import TaskBar from "./TaskBar.svelte";

  let {
    left,
    confirmQuit = $bindable(false),
    selection = $bindable<SelectionAttachment | null>(null),
    dropping = false,
    wide = false,
    onwidth,
    onclose,
  }: {
    left: boolean;
    confirmQuit?: boolean;
    selection?: SelectionAttachment | null;
    dropping?: boolean;
    wide?: boolean;
    onwidth?: () => void;
    onclose: () => void;
  } = $props();

  let composer: Composer | undefined = $state();
  let activeTab = $state<"chat" | "inbox">("chat");
  let showHistory = $state(false);
  let showUndo = $state(false);
  let showWhatsNewBanner = $state(hasUnseenWhatsNew());

  function openWhatsNew() {
    showWhatsNewBanner = false;
    requestOpenWhatsNew();
    void openSettings();
  }
  // ADR-0052: a newer version waits on Settings > About; nothing installs from here.
  function openUpdate() {
    requestSettingsTab("about");
    void openSettings();
  }
  function dismissWhatsNew() {
    showWhatsNewBanner = false;
    markWhatsNewSeen();
  }

  export function focus() {
    composer?.focus();
  }

  export function openTab(tab: "chat" | "inbox") {
    showHistory = false;
    activeTab = tab;
    if (tab === "chat") tick().then(() => composer?.focus());
  }

  /** Attach dropped files to the message being written (ADR-0049). */
  export async function attach(paths: string[]) {
    showHistory = false;
    activeTab = "chat";
    await tick();
    await composer?.attach(paths);
  }

  export async function showExample(example: string) {
    showHistory = false;
    activeTab = "chat";
    await tick();
    composer?.draft(example);
  }

  async function newChat() {
    showHistory = false;
    activeTab = "chat";
    await core.request("chats.new").catch(() => {});
    composer?.focus();
  }
</script>

<div class="bubble" class:left>
  <section class="panel" aria-label="SPA chat">
    <ChatHeader
      pendingActions={core.pendingActions}
      bind:confirmQuit
      {activeTab}
      ontab={(t) => {
        showHistory = false;
        activeTab = t;
      }}
      undoOpen={showUndo}
      onundo={() => (showUndo = !showUndo)}
      {wide}
      {onwidth}
      onnew={newChat}
      onhistory={() => {
        activeTab = "chat";
        showHistory = !showHistory;
      }}
      historyOpen={showHistory}
      {onclose}
    />

    <UndoDrawer open={showUndo} onclose={() => (showUndo = false)} />

    {#if updates.offer && !showHistory && activeTab === "chat"}
      <div class="whatsnew-bar update-bar" role="status">
        <button type="button" class="wn-open" onclick={openUpdate}>
          <Icon name="download" size={11} />
          <span><b>SPA {updates.offer} is available</b> · See update</span>
        </button>
        <button type="button" class="wn-x" aria-label="Dismiss update notice" onclick={() => updates.dismiss()}>
          <Icon name="close" size={9} />
        </button>
      </div>
    {:else if showWhatsNewBanner && !showHistory && activeTab === "chat"}
      <div class="whatsnew-bar" role="status">
        <button type="button" class="wn-open" onclick={openWhatsNew}>
          <Icon name="sparkle" size={11} />
          <span><b>What's new in v{LATEST_RELEASE.version}</b> · See updates</span>
        </button>
        <button type="button" class="wn-x" aria-label="Dismiss What's new" onclick={dismissWhatsNew}>
          <Icon name="close" size={9} />
        </button>
      </div>
    {/if}

    {#if activeTab === "inbox"}
      <ProactiveInbox
        onopenchat={() => {
          activeTab = "chat";
          showHistory = false;
          tick().then(() => composer?.focus());
        }}
      />
    {:else if showHistory}
      <ChatHistory onback={() => { showHistory = false; composer?.focus(); }} />
    {:else}
      <MessageList onsuggest={(s) => composer?.send(s)} />
      {#if core.chatId}
        {#key core.chatId}
          <AutomationReview chatId={core.chatId}
            canOpen={!core.approvals.length && !core.waiting && !confirmQuit && !showUndo && !core.stopped}
            restoreFocus={() => composer?.focus()} />
        {/key}
      {/if}
      <TaskBar />
      {#if !core.stopped}
        <Composer bind:this={composer} bind:selection {dropping} />
      {/if}
    {/if}

    {#if dropping}
      <!-- Files dragged over the chat: show they will join the message being written. -->
      <div class="drop-over" role="status"><span><Icon name="clip" size={11} />Drop to attach to your message</span></div>
    {/if}
  </section>
  <span class="tail" aria-hidden="true"></span>
</div>

<style>
  .bubble {
    position: relative; flex: none; width: min(var(--chat-w), max(0px, calc(100vw - var(--stage-w))));
    height: min(var(--chat-h), 100vh);
    padding: 6px 6px 26px 14px; filter: drop-shadow(3px 3px 0 rgba(18, 26, 44, 0.28));
    animation: pop 200ms cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  .bubble.left { padding: 6px 14px 26px 6px; }
  @keyframes pop { from { opacity: 0; translate: 0 6px; } }
  .panel {
    --step: 4px;
    width: 100%; height: 100%; display: flex; flex-direction: column; background: var(--paper);
    clip-path: polygon(
      0 var(--step), var(--step) var(--step), var(--step) 0, calc(100% - var(--step)) 0,
      calc(100% - var(--step)) var(--step), 100% var(--step), 100% calc(100% - var(--step)),
      calc(100% - var(--step)) calc(100% - var(--step)), calc(100% - var(--step)) 100%,
      var(--step) 100%, var(--step) calc(100% - var(--step)), 0 calc(100% - var(--step))
    );
    box-shadow: inset 0 0 0 2px var(--navy);
    position: relative;
  }
  .drop-over {
    position: absolute; inset: 8px; z-index: 20; display: grid; place-items: center; pointer-events: none;
    border: 2px dashed var(--gold); background: rgba(251, 246, 234, 0.82);
    animation: drop-glow 900ms steps(2) infinite alternate;
  }
  .drop-over span {
    display: flex; align-items: center; gap: 6px; padding: 6px 10px; font-size: 12px; font-weight: 800;
    color: var(--cream); background: var(--navy); box-shadow: 2px 2px 0 rgba(18, 26, 44, 0.3);
  }
  .drop-over span :global(svg) { color: var(--gold); }
  @keyframes drop-glow { to { border-color: var(--brown); background: rgba(246, 220, 154, 0.55); } }

  .whatsnew-bar {
    display: flex; align-items: center; gap: 4px; padding: 4px 8px;
    background: var(--warn-soft); border-bottom: 2px solid var(--gold);
  }
  .wn-open {
    flex: 1; min-width: 0; min-height: 24px; padding: 2px 4px;
    display: flex; align-items: center; gap: 6px; justify-content: flex-start;
    border: 0; background: transparent; color: var(--navy); font-size: 11.5px; font-weight: 500;
    box-shadow: none; text-align: left;
  }
  .wn-open :global(svg) { color: var(--brown); }
  .update-bar { background: var(--ok-soft); border-bottom-color: var(--ok); }
  .update-bar .wn-open :global(svg) { color: var(--ok); }
  .wn-open span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .wn-open:hover:not(:disabled) { background: rgba(232, 180, 76, 0.25); box-shadow: none; }
  .wn-x {
    width: 22px; height: 22px; min-height: 22px; padding: 0; flex: none;
    display: grid; place-items: center; border: 0; background: transparent;
    color: var(--muted); box-shadow: none;
  }
  .wn-x:hover:not(:disabled) { color: var(--navy); background: rgba(31, 42, 68, 0.08); box-shadow: none; }

  /* the tail points at the character's head, from the side of the bubble facing it */
  .tail {
    position: absolute; bottom: calc(var(--stage-h) - var(--head-top) - 36px); width: 10px; height: 16px; background: var(--navy);
    left: 5px; clip-path: polygon(100% 0, 0 50%, 100% 100%);
  }
  .bubble.left .tail { left: auto; right: 5px; clip-path: polygon(0 0, 100% 50%, 0 100%); }

  @media (prefers-reduced-motion: reduce) {
    .bubble, .drop-over { animation: none !important; }
  }
</style>
