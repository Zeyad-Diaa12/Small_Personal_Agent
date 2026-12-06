<script lang="ts">
  // The transparent main window: the character, and the chat beside it when open.
  // It owns the window's behaviour over time: placing the window, the user's gestures on the
  // character (clicks, drag) and the sleep scene. The parts it shows live in features/.
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount, tick } from "svelte";
  import { core } from "../core/client.svelte";
  import type { Anim, CompanionPrefs, Reaction } from "../core/types";
  import Character from "../features/character/Character.svelte";
  import CharacterMenu from "../features/character/CharacterMenu.svelte";
  import ChatBadge from "../features/character/ChatBadge.svelte";
  import { CLICK, DRAG, PET, line, nextRemark, pickNew, speaks, type LineKind } from "../features/character/chatter";
  import { look } from "../features/character/look.svelte";
  import SpeechBubble from "../features/character/SpeechBubble.svelte";
  import ChatPanel from "../features/chat/ChatPanel.svelte";
  import { FIRST_CHAT_EXAMPLE, walkthroughState, welcomeDone } from "../features/settings/walkthrough";
  import { openSettings, placeWindow, primaryButtonDown, quitApp, sleepMove, wakeMove } from "../platform/window";

  // ---- layout: the window is only as big as the character, plus the chat when it is open ---
  const CHAT_W = 360;
  const CHAT_H = 540;
  let prefs = $state<CompanionPrefs>({
    sleep_after_minutes: 5, sleep_corner: "bottom-right", scale: 3, opacity: 100, chatter: "sometimes",
  });
  const scale = $derived(prefs.scale);
  const stageW = $derived(64 * scale + 8);
  const stageH = $derived(72 * scale + 14);
  // The body is the left 48 of the sprite's 64 columns (the rest is room for props), so
  // everything that belongs to the character is centred on the body, not on the window.
  const bodyX = $derived(4 + 24 * scale);
  const headTop = $derived(stageH - 8 - 47 * scale);

  let open = $state(false);
  let setupShown = false;
  let chatLeft = $state(true); // chat on the character's left (character on the right half)
  let chat: ChatPanel | undefined = $state();
  let confirmQuit = $state(false);
  let menu = $state(false);
  let unread = $state(0);

  // ---- the character's reactions to the user's own input (never agent work) ---------------
  let reaction = $state<Reaction | null>(null);
  let bump = $state(0); // re-keys the motion wrapper so the same reaction can replay
  let dragging = $state(false);

  // ---- sleep: after the user-chosen idle time, never while working or waiting --------------
  // The character walks to its spot, gets into bed and says goodnight; it walks back on waking.
  let sleeping = $state(false);
  let phase = $state<"walk" | "bed" | null>(null);
  let said = $state<{ text: string; id: number } | null>(null);
  let reopenAfterWake = false;
  let lastActive = Date.now();
  let busyMoving = false; // our own window moves, not the user's drag
  let ignoreMovesUntil = 0;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let sayTimer: ReturnType<typeof setTimeout> | null = null;
  function say(t: string, ms = 2800) {
    said = { text: t, id: Date.now() };
    if (sayTimer) clearTimeout(sayTimer);
    sayTimer = setTimeout(() => (said = null), ms);
  }
  /** Words of its own, as often as the user chose ("Says things"); never about work. */
  function speak(kind: LineKind, always = false, ms?: number) {
    if (speaks(prefs.chatter, always)) say(line(kind), ms);
  }

  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const touch = () => (lastActive = Date.now());

  async function ownMove<T>(fn: () => Promise<T>): Promise<T> {
    busyMoving = true;
    try {
      return await fn();
    } finally {
      ignoreMovesUntil = performance.now() + 250;
      busyMoving = false;
    }
  }

  async function place(withChat: boolean) {
    const left = await ownMove(() =>
      placeWindow({ chat: withChat, stageW, stageH, chatW: CHAT_W, chatH: CHAT_H }),
    ).catch(() => chatLeft);
    chatLeft = left;
  }

  async function openChat(focus = true) {
    if (sleeping) return wake(true);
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

  function react(r: Reaction) {
    reaction = r;
    bump += 1;
  }

  async function sleep() {
    if (sleeping || dragging || core.busy || core.approvals.length || core.waiting !== null || confirmQuit) return;
    menu = false;
    reopenAfterWake = open;
    await closeChat();
    sleeping = true;
    reaction = null;
    phase = "walk";
    await ownMove(() => sleepMove(prefs.sleep_corner, !reduced)).catch(() => {});
    if (!sleeping || waking) return; // woken on the way
    phase = "bed";
    speak("night", true);
  }

  let waking = false;
  async function wake(withChat = false) {
    if (!sleeping || waking) return;
    waking = true;
    touch();
    if (phase === "bed") {
      phase = null;
      react("yawn");
      speak("morning", true, 1800);
      await wait(reduced ? 0 : 900);
    }
    phase = "walk";
    await ownMove(() => wakeMove(!reduced)).catch(() => {});
    phase = null;
    sleeping = false;
    waking = false;
    if (withChat || reopenAfterWake) await openChat(!withChat);
  }

  async function loadPrefs() {
    try {
      const s = await core.request("settings.get");
      core.approvalMode = s.approval_mode === "auto" ? "auto" : "manual";
      if (s.companion) {
        prefs = s.companion;
        look.set(s.companion.appearance);
      }
      if (!sleeping) await place(open);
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
      listen("sleep-now", () => sleep()),
      listen("show-first-chat", async () => {
        await openChat(false);
        await tick();
        chat?.showExample(FIRST_CHAT_EXAMPLE);
      }, { target: "main" }),
    ];
    offs.push(
      core.onEvent((method) => {
        if (method === "model.status") return;
        touch();
        if (method === "settings.changed") loadPrefs();
        if (!open && (method === "agent.message" || method === "task.completed" || method === "task.failed")) unread += 1;
        if (method === "approval.requested") openChat(false); // an approval is never hidden
        else if (sleeping && (method === "instruction.received" || method === "agent.stopped")) wake(true);
      }),
    );
    // Moving the window by the chat header: the chat follows to the side facing the middle.
    let moveTimer: ReturnType<typeof setTimeout> | null = null;
    try {
      getCurrentWindow()
        .onMoved(() => {
          if (busyMoving || dragging || performance.now() < ignoreMovesUntil) return;
          if (moveTimer) clearTimeout(moveTimer);
          moveTimer = setTimeout(() => open && !dragging && place(true), 300);
        })
        .then((f) => offs.push(f));
    } catch {
      /* outside Tauri */
    }
    const idle = setInterval(() => {
      const after = prefs.sleep_after_minutes * 60_000;
      if (after > 0 && !sleeping && Date.now() - lastActive > after) sleep();
    }, 5_000);
    // Now and then, in a quiet moment, a remark of its own: only while nothing is happening,
    // so it never sits on top of real work, a question or the chat.
    let remarkTimer: ReturnType<typeof setTimeout> | null = null;
    const planRemark = () => {
      const ms = nextRemark(prefs.chatter);
      remarkTimer = setTimeout(() => {
        const quiet = !sleeping && !dragging && !open && !menu && !confirmQuit && !reaction && !said;
        if (quiet && !core.busy && !core.approvals.length && core.waiting === null) speak("idle", true);
        planRemark();
      }, ms ?? 60_000); // when off, look again in a minute in case the user turns it on
    };
    planRemark();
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
      if (remarkTimer) clearTimeout(remarkTimer);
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
    // A new install opens the welcome; then, as before, setup until a model runs.
    if (!welcomeDone() || (state === null && model === "missing") || (state === "in-progress" && model !== "starting")) {
      setupShown = true;
      void openSettings().catch(() => {});
    }
  });

  // ---- pointer on the character ------------------------------------------------------------
  let down: { x: number; y: number } | null = null;
  let streak = 0;
  let lastClick = 0;
  let chatTimer: ReturnType<typeof setTimeout> | null = null;

  function onDown(e: PointerEvent) {
    menu = false;
    if (e.button !== 0) return;
    touch();
    down = { x: e.screenX, y: e.screenY };
  }
  function onMove(e: PointerEvent) {
    if (!down || sleeping || dragging) return;
    if (Math.hypot(e.screenX - down.x, e.screenY - down.y) > 5) {
      down = null;
      startDrag();
    }
  }
  async function startDrag() {
    dragging = true;
    const how = pickNew("drag", DRAG); // scared or enjoying the ride, at random
    react(how);
    speak(how === "held" ? "scared" : "carried");
    getCurrentWindow().startDragging().catch(() => {});
    // The OS owns the drag, so the page gets no pointer-up and the window may sit still while
    // the button is held: ask whether the button is still down, and only then let go.
    await wait(120);
    while (await primaryButtonDown().catch(() => false)) await wait(80);
    dragging = false;
    react("land");
    speak("land");
    touch();
    ignoreMovesUntil = performance.now() + 300;
    if (open) place(true); // the chat follows to the side facing the middle of the screen
  }
  function onUp() {
    if (!down) return;
    down = null;
    if (sleeping) return void wake();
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
      chatTimer = setTimeout(toggleChat, 300); // a double click opens or closes the chat
    } else {
      const r = pickNew("click", CLICK); // never the same one twice running
      react(r);
      speak(r === "love" ? "pet" : "click");
    }
  }
  function onEnter() {
    if (!sleeping && !reaction && Date.now() - lastActive > 20_000) react("wave");
    touch();
  }
  function onContext(e: MouseEvent) {
    e.preventDefault();
    touch();
    menu = !menu;
  }

  const anim = $derived<Anim>(phase === "walk" ? "walk" : phase === "bed" ? "bed" : sleeping ? "idle" : core.anim);
  const inBed = $derived(phase === "bed");
  // In bed the head lies lower: the speech pop-up sits above wherever the head is.
  const sayTop = $derived(inBed ? stageH - 36 * scale : headTop);
  const showPeek = $derived(!open && !sleeping && !menu && !dragging && !said);
  // The menu's top line: the chat header's words, from the core's real state (ADR-0021).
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
  class:chat-left={chatLeft}
  style="--stage-w:{stageW}px; --stage-h:{stageH}px; --chat-w:{CHAT_W}px; --chat-h:{CHAT_H}px; --body-x:{bodyX}px; --head-top:{headTop}px; --say-top:{sayTop}px"
>
  {#if open}
    <ChatPanel bind:this={chat} bind:confirmQuit left={chatLeft} onclose={closeChat} />
  {/if}

  <div class="stage" class:asleep={inBed} class:walking={phase === "walk"}>
    {#if menu}
      <CharacterMenu
        chatOpen={open}
        canSleep={!core.busy && core.approvals.length === 0 && core.waiting === null}
        status={menuState[0]}
        tone={menuState[1]}
        busy={core.busy && !core.stopped}
        onchat={() => { menu = false; toggleChat(); }}
        onsleep={() => { menu = false; sleep(); }}
        onstop={() => { menu = false; void core.request("agent.stop"); }}
        onsettings={() => { menu = false; openSettings(); }}
        onquit={() => { menu = false; open ? (confirmQuit = true) : quitApp(); }}
      />
    {/if}
    <SpeechBubble {said} />
    {#if showPeek}
      <ChatBadge alert={core.approvals.length > 0 || core.waiting !== null} {unread} onclick={() => openChat()} />
    {/if}
    <Character
      {anim}
      prop={sleeping ? null : core.prop}
      {reaction}
      {bump}
      {dragging}
      {sleeping}
      {scale}
      opacity={prefs.opacity ?? 100}
      ondown={onDown}
      onmove={onMove}
      onup={onUp}
      onenter={onEnter}
      oncontext={onContext}
      onactivate={() => (sleeping ? wake() : toggleChat())}
      onreactionend={() => (reaction = null)}
    />
  </div>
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
