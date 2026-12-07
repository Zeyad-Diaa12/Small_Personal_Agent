<script lang="ts">
  // The transparent main window: composes the character, speech bubble, menu, and chat panel
  // (ADR-0025 §4). Sleep, speech, and window placement live in features/character/.
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWebview } from "@tauri-apps/api/webview";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount, tick } from "svelte";
  import { core } from "../core/client.svelte";
  import type { Anim, CompanionPrefs, Reaction } from "../core/types";
  import Character from "../features/character/Character.svelte";
  import CharacterMenu from "../features/character/CharacterMenu.svelte";
  import ChatBadge from "../features/character/ChatBadge.svelte";
  import { CLICK, DRAG, DROP, LAND, PET, nextRemark, pickNew, type LineKind } from "../features/character/chatter";
  import { look } from "../features/character/look.svelte";
  import { SleepController } from "../features/character/sleep.svelte";
  import { SpeechController } from "../features/character/speech.svelte";
  import SpeechBubble from "../features/character/SpeechBubble.svelte";
  import { WindowPlacement } from "../features/character/windowPlacement.svelte";
  import ChatPanel from "../features/chat/ChatPanel.svelte";
  import { FIRST_CHAT_EXAMPLE, walkthroughState, welcomeDone } from "../features/settings/walkthrough";
  import { followDrag, openSettings, primaryButtonDown, quitApp } from "../platform/window";
  import DropFlight from "../features/character/DropFlight.svelte";
  import DropHint from "../features/character/DropHint.svelte";
  import { isImageFile } from "../features/chat/attachments";
  import { updates } from "../features/updates/updates.svelte";

  const CHAT_W = 360;
  const CHAT_H = 540;
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let prefs = $state<CompanionPrefs>({
    sleep_after_minutes: 5, sleep_corner: "bottom-right", scale: 3, opacity: 100, chatter: "sometimes",
  });
  const scale = $derived(prefs.scale);
  const stageW = $derived(64 * scale + 8);
  const stageH = $derived(72 * scale + 14);
  const bodyX = $derived(4 + 24 * scale);
  const headTop = $derived(stageH - 8 - 47 * scale);

  let open = $state(false);
  let setupShown = false;
  let chat: ChatPanel | undefined = $state();
  let confirmQuit = $state(false);
  let menu = $state(false);
  let unread = $state(0);
  let reaction = $state<Reaction | null>(null);
  let bump = $state(0);
  let dragging = $state(false);
  // ADR-0052: the daily update check runs here, in the window that is always open.
  let updateCheckOn = false;

  const speech = new SpeechController();
  const placement = new WindowPlacement();
  const speak = (kind: LineKind, always = false, ms?: number) => speech.speak(prefs.chatter, kind, always, ms);

  function react(r: Reaction) {
    reaction = r;
    bump += 1;
  }

  async function place(withChat: boolean) {
    await placement.place({ chat: withChat, stageW, stageH, chatW: CHAT_W, chatH: CHAT_H });
  }

  async function openChat(focus = true): Promise<void> {
    if (sleepCtrl.sleeping) return sleepCtrl.wake(true);
    menu = false;
    unread = 0;
    if (!open) {
      await place(true);
      open = true;
    }
    if (focus) tick().then(() => chat?.focus());
  }

  async function closeChat() {
    if (!open) return;
    open = false;
    confirmQuit = false;
    await tick();
    await place(false);
  }
  const toggleChat = () => (open ? closeChat() : openChat());

  // ---- files dropped on the window (ADR-0049) ------------------------------------------------
  // Files being dragged over the window: where they would land and what they are.
  let dragOver = $state<{ onChat: boolean; count: number; images: number } | null>(null);
  const dropOnChat = $derived(dragOver?.onChat === true);
  // Dropped files flying in; the drop is handled once they land.
  let flight = $state<{ id: number; from: Point; to: Point; kinds: ("image" | "file")[]; land: () => void } | null>(null);
  let stageEl: HTMLDivElement | undefined = $state();
  type Point = { x: number; y: number };

  /** Where dropped files fly to: the chat's message box, or the character's hands. */
  function landingPoint(onChat: boolean): Point {
    const box = onChat ? document.querySelector(".composer")?.getBoundingClientRect() : null;
    if (box) return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
    const stage = stageEl?.getBoundingClientRect();
    if (!stage) return { x: innerWidth / 2, y: innerHeight / 2 };
    return { x: stage.left + bodyX, y: stage.top + stageH - 8 - 24 * scale };
  }

  /** Play the flight from the drop point; resolves when the files have landed. */
  function fly(from: Point, onChat: boolean, paths: string[]): Promise<void> {
    const kinds = paths.map((p) => (isImageFile(p) ? "image" : "file") as "image" | "file");
    flight?.land(); // a drop during another's flight: the earlier files land at once
    return new Promise((land) => (flight = { id: Date.now(), from, to: landingPoint(onChat), kinds, land }));
  }

  /** Whether a drop point (physical pixels in the window) is over the open chat. */
  function overChat(pos: { x: number; y: number }): boolean {
    if (!open) return false;
    const el = document.elementFromPoint(pos.x / devicePixelRatio, pos.y / devicePixelRatio);
    return !!el?.closest('[aria-label="SPA chat"]');
  }

  /** On the open chat, files join the message being written. Anywhere else, even asleep in
   * bed, the character catches them with a random reaction and opens a new chat with them;
   * while a task runs they wait in the current chat's message box instead. */
  async function filesDropped(paths: string[], onChat: boolean): Promise<void> {
    sleepCtrl.touch();
    if (onChat) return void chat?.attach(paths);
    if (sleepCtrl.sleeping) await sleepCtrl.wake();
    react(pickNew("drop", DROP));
    speak("catch", true);
    if (core.connected && !core.busy) await core.request("chats.new").catch(() => {});
    await openChat(false);
    await tick();
    await chat?.attach(paths);
  }

  const sleepCtrl: SleepController = new SleepController({
    canSleep: () => !dragging && !core.busy && !core.approvals.length && core.waiting === null && !confirmQuit,
    isChatOpen: () => open,
    closeChat,
    openChat,
    clearMenu: () => (menu = false),
    clearReaction: () => (reaction = null),
    react,
    speak,
    ownMove: (fn) => placement.ownMove(fn),
    corner: () => prefs.sleep_corner,
    reducedMotion: reduced,
  });

  async function loadPrefs() {
    try {
      const s = await core.request("settings.get");
      core.approvalMode = s.approval_mode === "auto" ? "auto" : "manual";
      if (s.companion) {
        prefs = s.companion;
        look.set(s.companion.appearance);
      }
      updateCheckOn = s.update_check !== false;
      void updates.checkIfDue(updateCheckOn);
      if (!sleepCtrl.sleeping) await place(open);
    } catch {
      /* not connected yet; loaded on connect */
    }
  }

  onMount(() => {
    core.start();
    place(false);
    const offs: Array<() => void> = [];
    const un = [
      listen("kill-switch", () => core.request("agent.stop").catch(() => {})),
      listen("sleep-now", () => sleepCtrl.sleep()),
      listen("show-first-chat", async () => {
        await openChat(false);
        await tick();
        chat?.showExample(FIRST_CHAT_EXAMPLE);
      }, { target: "main" }),
    ];
    offs.push(
      core.onEvent((method) => {
        if (method === "model.status") return;
        sleepCtrl.touch();
        if (method === "settings.changed") loadPrefs();
        if (!open && (method === "agent.message" || method === "task.completed" || method === "task.failed")) unread += 1;
        if (method === "approval.requested") openChat(false);
        else if (sleepCtrl.sleeping && (method === "instruction.received" || method === "agent.stopped")) sleepCtrl.wake(true);
      }),
    );
    let moveTimer: ReturnType<typeof setTimeout> | null = null;
    try {
      getCurrentWindow()
        .onMoved(() => {
          if (dragging || placement.shouldIgnoreMove()) return;
          if (moveTimer) clearTimeout(moveTimer);
          moveTimer = setTimeout(() => open && !dragging && place(true), 300);
        })
        .then((f) => offs.push(f));
      // The shell gives dropped files with their full paths, wherever they land on the window.
      getCurrentWebview()
        .onDragDropEvent((ev) => {
          const p = ev.payload;
          if (p.type === "enter") {
            // A drop target that answers: the zone and tag show what a drop will do.
            const images = p.paths.filter(isImageFile).length;
            dragOver = { onChat: overChat(p.position), count: p.paths.length, images };
            sleepCtrl.touch();
            if (!dragOver.onChat && !sleepCtrl.sleeping) react("surprised");
          } else if (p.type === "over") {
            if (dragOver) dragOver = { ...dragOver, onChat: overChat(p.position) };
          } else if (p.type === "leave") {
            dragOver = null;
          } else {
            const onChat = overChat(p.position);
            dragOver = null;
            if (!p.paths.length) return;
            const at = { x: p.position.x / devicePixelRatio, y: p.position.y / devicePixelRatio };
            fly(at, onChat, p.paths).then(() => filesDropped(p.paths, onChat));
          }
        })
        .then((f) => offs.push(f))
        .catch(() => {});
    } catch {
      /* outside Tauri */
    }
    void updates.start().catch(() => {});
    // At most once a day (the store keeps the time), so an hourly look is enough for a PC that stays on.
    const updateTick = setInterval(() => void updates.checkIfDue(updateCheckOn), 3_600_000);
    const idle = setInterval(() => {
      const after = prefs.sleep_after_minutes * 60_000;
      if (after > 0 && !sleepCtrl.sleeping && Date.now() - sleepCtrl.lastActive > after) sleepCtrl.sleep();
    }, 5_000);
    let remarkTimer: ReturnType<typeof setTimeout> | null = null;
    const planRemark = () => {
      const ms = nextRemark(prefs.chatter);
      remarkTimer = setTimeout(() => {
        const quiet = !sleepCtrl.sleeping && !dragging && !open && !menu && !confirmQuit && !reaction && !speech.said;
        if (quiet && !core.busy && !core.approvals.length && core.waiting === null) speak("idle", true);
        planRemark();
      }, ms ?? 60_000);
    };
    planRemark();
    const touch = () => sleepCtrl.touch();
    const key = (e: KeyboardEvent) => {
      touch();
      if (e.key !== "Escape") return;
      if (menu) menu = false;
      else if (confirmQuit) confirmQuit = false;
      else closeChat();
    };
    addEventListener("keydown", key);
    addEventListener("pointermove", touch, { passive: true });
    return () => {
      un.forEach((p) => p.then((f) => f()));
      offs.forEach((f) => f());
      clearInterval(idle);
      clearInterval(updateTick);
      if (remarkTimer) clearTimeout(remarkTimer);
      speech.dispose();
      removeEventListener("keydown", key);
      removeEventListener("pointermove", touch);
    };
  });

  $effect(() => {
    if (core.connected) loadPrefs();
  });

  $effect(() => {
    if (!core.connected || setupShown) return;
    const state = walkthroughState();
    const model = core.model.state;
    if (!welcomeDone() || (state === null && model === "missing") || (state === "in-progress" && model !== "starting")) {
      setupShown = true;
      void openSettings().catch(() => {});
    }
  });

  // ---- pointer gestures on the character --------------------------------------------------
  let down: { x: number; y: number } | null = null;
  let streak = 0;
  let lastClick = 0;
  let chatTimer: ReturnType<typeof setTimeout> | null = null;

  function onDown(e: PointerEvent) {
    menu = false;
    if (e.button !== 0) return;
    sleepCtrl.touch();
    down = { x: e.screenX, y: e.screenY };
  }
  function onMove(e: PointerEvent) {
    if (!down || sleepCtrl.sleeping || dragging) return;
    if (Math.hypot(e.screenX - down.x, e.screenY - down.y) > 5) {
      down = null;
      startDrag();
    }
  }
  async function startDrag() {
    dragging = true;
    const how = pickNew("drag", DRAG);
    react(how);
    speak(how === "held" ? "scared" : how === "zoom" ? "zoom" : "carried");
    // SPA moves the window with the cursor until the button is released. Where it can't read
    // the cursor, the system's own move loop takes the drag, and SPA watches the button.
    const followed = await followDrag().then(() => true, () => false);
    if (!followed) {
      getCurrentWindow().startDragging().catch(() => {});
      await wait(120);
      while (await primaryButtonDown().catch(() => false)) await wait(80);
    }
    dragging = false;
    react(pickNew("land", LAND));
    speak("land");
    sleepCtrl.touch();
    placement.suppressMoves(300);
    if (open) place(true);
  }
  function onUp() {
    if (!down) return;
    down = null;
    if (sleepCtrl.sleeping) return void sleepCtrl.wake();
    const now = performance.now();
    streak = now - lastClick < 450 ? streak + 1 : 1;
    lastClick = now;
    if (chatTimer) clearTimeout(chatTimer);
    if (streak >= 7) {
      react("dizzy");
      speak("dizzy");
      streak = 0;
    } else if (streak >= 3) {
      if (!reaction || !PET.includes(reaction)) {
        react(pickNew("pet", PET));
        speak("pet");
      }
    } else if (streak === 2) {
      chatTimer = setTimeout(toggleChat, 300);
    } else {
      const r = pickNew("click", CLICK);
      react(r);
      const kind: LineKind =
        r === "love" ? "pet" : r === "dance" ? "dance" : r === "shy" ? "shy" : r === "proud" ? "proud" : "click";
      speak(kind);
    }
  }
  function onEnter() {
    if (!sleepCtrl.sleeping && !reaction && Date.now() - sleepCtrl.lastActive > 20_000) react("wave");
    sleepCtrl.touch();
  }
  function onContext(e: MouseEvent) {
    e.preventDefault();
    sleepCtrl.touch();
    menu = !menu;
  }

  const anim = $derived<Anim>(
    sleepCtrl.phase === "walk" ? "walk" : sleepCtrl.phase === "bed" ? "bed" : sleepCtrl.sleeping ? "idle" : core.anim,
  );
  const inBed = $derived(sleepCtrl.phase === "bed");
  const sayTop = $derived(inBed ? stageH - 36 * scale : headTop);
  const showPeek = $derived(!open && !sleepCtrl.sleeping && !menu && !dragging && !speech.said);
  const menuState = $derived<[string, "ok" | "work" | "ask" | "off"]>(
    !core.connected ? ["Waking up", "off"]
    : core.stopped ? ["Stopped", "off"]
    : core.approvals.length || core.waiting !== null ? ["Waiting for you", "ask"]
    : core.busy ? [core.status || "Working", "work"]
    : core.model.state === "ready" ? ["Ready", "ok"]
    : core.model.state === "starting" ? ["Loading the model", "work"]
    : ["No model running", "off"],
  );
</script>

<main
  class:chat-left={placement.chatLeft}
  style="--stage-w:{stageW}px; --stage-h:{stageH}px; --chat-w:{CHAT_W}px; --chat-h:{CHAT_H}px; --body-x:{bodyX}px; --head-top:{headTop}px; --say-top:{sayTop}px"
>
  {#if open}
    <ChatPanel bind:this={chat} bind:confirmQuit left={placement.chatLeft} dropping={dropOnChat} onclose={closeChat} />
  {/if}

  <div class="stage" class:asleep={inBed} class:walking={sleepCtrl.phase === "walk"} bind:this={stageEl}>
    {#if dragOver && !dragOver.onChat}
      <DropHint count={dragOver.count} images={dragOver.images} {scale} {inBed} {bodyX} {stageW} />
    {/if}
    {#if menu}
      <CharacterMenu
        chatOpen={open}
        canSleep={!core.busy && core.approvals.length === 0 && core.waiting === null}
        status={menuState[0]}
        tone={menuState[1]}
        busy={core.busy && !core.stopped}
        onchat={() => { menu = false; toggleChat(); }}
        onsleep={() => { menu = false; sleepCtrl.sleep(); }}
        onstop={() => { menu = false; void core.request("agent.stop"); }}
        onsettings={() => { menu = false; openSettings(); }}
        onquit={() => { menu = false; open ? (confirmQuit = true) : quitApp(); }}
      />
    {/if}
    <SpeechBubble said={dragOver && !dragOver.onChat ? null : speech.said} />
    {#if showPeek}
      <ChatBadge alert={core.approvals.length > 0 || core.waiting !== null} {unread} onclick={() => openChat()} />
    {/if}
    <Character
      {anim}
      prop={sleepCtrl.sleeping ? null : core.prop}
      {reaction}
      {bump}
      {dragging}
      sleeping={sleepCtrl.sleeping}
      {scale}
      opacity={prefs.opacity ?? 100}
      ondown={onDown}
      onmove={onMove}
      onup={onUp}
      onenter={onEnter}
      oncontext={onContext}
      onactivate={() => (sleepCtrl.sleeping ? sleepCtrl.wake() : toggleChat())}
      onreactionend={() => (reaction = null)}
    />
  </div>
  {#if flight}
    {#key flight.id}
      <DropFlight
        from={flight.from}
        to={flight.to}
        kinds={flight.kinds}
        onend={() => { const land = flight?.land; flight = null; land?.(); }}
      />
    {/key}
  {/if}
</main>

<style>
  main {
    height: 100vh; width: 100vw; display: flex; align-items: flex-end;
    flex-direction: row-reverse; /* chat on the right of the character */
  }
  main.chat-left { flex-direction: row; }

  .stage {
    position: relative; flex: none; width: var(--stage-w); height: var(--stage-h);
    display: flex; align-items: flex-end; justify-content: center; overflow: hidden;
  }
</style>
