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
    width = 440,
    height = 580,
    onresize,
    onwidth,
    onclose,
  }: {
    left: boolean;
    confirmQuit?: boolean;
    selection?: SelectionAttachment | null;
    dropping?: boolean;
    wide?: boolean;
    width?: number;
    height?: number;
    onresize?: (w: number, h: number, persist?: boolean) => void | Promise<void>;
    onwidth?: () => void;
    onclose: () => void;
  } = $props();

  let resizing = $state(false);
  type ResizeAxis = "x" | "y" | "xy";

  function startResize(axis: ResizeAxis, e: PointerEvent) {
    if (!onresize || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const target = e.currentTarget as HTMLElement;
    target.setPointerCapture(e.pointerId);
    resizing = true;
    const startX = e.screenX;
    const startY = e.screenY;
    const startW = width;
    const startH = height;
    const isLeft = left;
    let raf = 0;
    let pendingW = startW;
    let pendingH = startH;

    const compute = (ev: PointerEvent) => {
      const dx = ev.screenX - startX;
      const dy = ev.screenY - startY;
      pendingW = axis === "y" ? startW : isLeft ? startW - dx : startW + dx;
      pendingH = axis === "x" ? startH : startH - dy;
    };

    const onMove = (ev: PointerEvent) => {
      compute(ev);
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        void onresize(pendingW, pendingH, false);
      });
    };

    const finish = (ev: PointerEvent) => {
      if (raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      }
      compute(ev);
      resizing = false;
      target.removeEventListener("pointermove", onMove);
      target.removeEventListener("pointerup", finish);
      target.removeEventListener("pointercancel", finish);
      try {
        target.releasePointerCapture(ev.pointerId);
      } catch {
        /* already released */
      }
      void onresize(pendingW, pendingH, true);
    };

    target.addEventListener("pointermove", onMove);
    target.addEventListener("pointerup", finish);
    target.addEventListener("pointercancel", finish);
  }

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

<div class="bubble" class:left class:resizing>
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
      <MessageList onsuggest={(s) => composer?.send(s)} onrewrite={async (s) => (await composer?.draft(s)) ?? false} />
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

    {#if onresize}
      <div
        class="resize-edge top"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize chat height"
        title="Drag to resize height"
        onpointerdown={(e) => startResize("y", e)}
      ></div>
      <div
        class="resize-edge side"
        class:left
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize chat width"
        title="Drag to resize width"
        onpointerdown={(e) => startResize("x", e)}
      ></div>
      <div
        class="resize-corner"
        class:left
        role="separator"
        aria-label="Resize chat window"
        title="Drag corner to resize chat"
        onpointerdown={(e) => startResize("xy", e)}
      ></div>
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
  .bubble.resizing { user-select: none; }

  /* Tactile edge & corner resize handles away from the character tail */
  .resize-edge {
    position: absolute; z-index: 25; touch-action: none;
  }
  .resize-edge.top {
    top: 0; left: 14px; right: 14px; height: 7px; cursor: ns-resize;
  }
  .resize-edge.side {
    top: 14px; bottom: 14px; width: 7px; right: 0; cursor: ew-resize;
  }
  .resize-edge.side.left {
    right: auto; left: 0;
  }
  .resize-edge:hover { background: rgba(245, 200, 76, 0.35); }
  .resize-corner {
    position: absolute; top: 0; right: 0; width: 16px; height: 16px; z-index: 26;
    cursor: nesw-resize; touch-action: none;
  }
  .resize-corner.left {
    right: auto; left: 0; cursor: nwse-resize;
  }
  .resize-corner::after {
    content: ""; position: absolute; top: 4px; right: 4px; width: 6px; height: 6px;
    border-top: 2px solid var(--gold); border-right: 2px solid var(--gold); opacity: 0.65;
    transition: opacity 120ms ease-out;
  }
  .resize-corner.left::after {
    right: auto; left: 4px; border-right: 0; border-left: 2px solid var(--gold);
  }
  .resize-corner:hover::after { opacity: 1; }

  @media (prefers-reduced-motion: reduce) {
    .bubble, .drop-over { animation: none !important; }
  }
</style>
