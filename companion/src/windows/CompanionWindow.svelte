<script lang="ts">
  // The transparent main window: composes the character, speech/notice bubbles, menu,
  // compact Control Center HUD, and full chat panel (ADR-0025 §4, ADR-0059).
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWebview } from "@tauri-apps/api/webview";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount, tick, untrack } from "svelte";
  import { core } from "../core/client.svelte";
  import type {
    CompanionPrefs,
    ProactiveItem,
    Reaction,
    SelectionAttachment,
    SummonEventPayload,
  } from "../core/types";
  import Character from "../features/character/Character.svelte";
  import CharacterMenu from "../features/character/CharacterMenu.svelte";
  import ChatBadge from "../features/character/ChatBadge.svelte";
  import { CLICK, DRAG, DROP, LAND, PET, nextRemark, pickNew, type LineKind } from "../features/character/chatter";
  import DropFlight from "../features/character/DropFlight.svelte";
  import DropHint from "../features/character/DropHint.svelte";
  import { look } from "../features/character/look.svelte";
  import NoticeBubble, { type ProactiveNotice } from "../features/character/NoticeBubble.svelte";
  import { isBackgroundEvent, SleepController } from "../features/character/sleep.svelte";
  import ShortcutNotice, { type ShortcutProblem } from "../features/character/ShortcutNotice.svelte";
  import { SpeechController } from "../features/character/speech.svelte";
  import SpeechBubble from "../features/character/SpeechBubble.svelte";
  import { WindowPlacement } from "../features/character/windowPlacement.svelte";
  import { isImageFile } from "../features/chat/attachments";
  import ChatPanel from "../features/chat/ChatPanel.svelte";
  import ControlHud from "../features/hud/ControlHud.svelte";
  import { FIRST_CHAT_EXAMPLE, walkthroughState, welcomeDone } from "../features/settings/walkthrough";
  import { requestSettingsTab, updates } from "../features/updates/updates.svelte";
  import {
    displayCombo,
    matchesCombo,
    shortcutApplySaved,
    shortcutCommit,
    shortcutAbort,
    shortcutProbe,
    shortcutStage,
    shortcutStatus,
    shortcuts,
    watchShortcutStatus,
    type GlobalAction,
    type StatusEntry,
  } from "../platform/shortcuts.svelte";
  import {
    followDrag,
    openSettings,
    primaryButtonDown,
    quitApp,
    setSummonOptions,
    type LayoutMode,
  } from "../platform/window";

  const CHAT_W_NARROW = 360;
  const CHAT_W_WIDE = 480;
  const CHAT_H = 540;
  const HUD_W = 336;
  const HUD_H = 380;
  /** Room beside the character for the shortcut notice: the window is only as big as the
   * character, so the card gets its own side, like the HUD (ADR-0062 §4.9). */
  const NOTICE_W = 236;
  const NOTICE_H = 176;
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let prefs = $state<CompanionPrefs>({
    sleep_after_minutes: 5,
    sleep_corner: "bottom-right",
    scale: 3,
    opacity: 100,
    chatter: "sometimes",
    summon_read_selection: false,
    summon_excluded_apps: [],
    open_chat_on_approval: false,
  });
  const scale = $derived(prefs.scale);
  const stageW = $derived(64 * scale + 8);
  const stageH = $derived(72 * scale + 14);
  const bodyX = $derived(4 + 24 * scale);
  const headTop = $derived(stageH - 8 - 47 * scale);

  let mode = $state<LayoutMode>("closed");
  let wideChat = $state(false);
  const chatW = $derived(wideChat ? CHAT_W_WIDE : CHAT_W_NARROW);
  const chatOpen = $derived(mode === "chat");
  const hudOpen = $derived(mode === "hud");
  const panelOpen = $derived(mode !== "closed");

  let setupShown = false;
  let chat: ChatPanel | undefined = $state();
  let hud: ControlHud | undefined = $state();
  let confirmQuit = $state(false);
  let menu = $state(false);
  let unread = $state(0);
  let reaction = $state<Reaction | null>(null);
  let bump = $state(0);
  let dragging = $state(false);
  let selection = $state<SelectionAttachment | null>(null);
  let savedApplied = false; // the saved global keys go to Rust once per launch (ADR-0062 §4.8)
  let summonBlocked = $state<string | null>(null);
  // ADR-0052: the daily update check runs here, in the window that is always open.
  let updateCheckOn = false;

  const speech = new SpeechController();
  const placement = new WindowPlacement();
  const speak = (kind: LineKind, always = false, ms?: number) => speech.speak(prefs.chatter, kind, always, ms);

  function react(r: Reaction) {
    reaction = r;
    bump += 1;
  }

  async function placeFor(nextMode: LayoutMode): Promise<void> {
    if (nextMode === "closed") {
      const room = noticeRoom;
      await placement.place({ chat: room, stageW, stageH, chatW: room ? NOTICE_W : chatW, chatH: room ? Math.max(stageH, NOTICE_H) : CHAT_H });
    } else if (nextMode === "hud") {
      await placement.place({ chat: true, stageW, stageH, chatW: HUD_W, chatH: HUD_H });
    } else {
      await placement.place({ chat: true, stageW, stageH, chatW, chatH: CHAT_H });
    }
  }

  // The text read at a Summon keypress belongs to that Summon only (ADR-0059 §2): any other
  // way of opening a panel, and closing one, drops it.
  async function openHud(focus = true): Promise<void> {
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false);
    menu = false;
    if (mode !== "hud") {
      selection = null;
      await placeFor("hud");
      mode = "hud";
    }
    if (focus) tick().then(() => hud?.focus());
  }

  async function openChat(focus = true, tab?: "chat" | "inbox"): Promise<void> {
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false);
    menu = false;
    unread = 0;
    if (mode === "closed") selection = null; // expanding the Summon HUD keeps it
    if (mode !== "chat") {
      await placeFor("chat");
      mode = "chat";
    }
    await tick();
    if (tab) chat?.openTab(tab);
    if (focus && tab !== "inbox") chat?.focus();
  }

  async function closePanel(): Promise<void> {
    if (mode === "closed") return;
    mode = "closed";
    confirmQuit = false;
    summonBlocked = null;
    selection = null;
    await tick();
    await placeFor("closed");
  }

  const toggleChat = () => (chatOpen ? closePanel() : openChat());

  async function toggleChatWidth(): Promise<void> {
    wideChat = !wideChat;
    if (chatOpen) await placeFor("chat");
  }

  async function handleSummon(payload: SummonEventPayload): Promise<void> {
    sleepCtrl.touch();
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false);
    menu = false;
    const allowSelection = prefs.summon_read_selection === true;
    if (allowSelection && payload.selection) {
      selection = {
        kind: "selection",
        text: payload.selection,
        ...(payload.app ? { app: payload.app } : {}),
        ...(payload.title ? { title: payload.title } : {}),
      };
      summonBlocked = null;
    } else {
      selection = null;
      summonBlocked = allowSelection ? (payload.blocked_reason ?? null) : null;
    }

    const cursorX = payload.cursor ? payload.cursor[0] : null;
    const cursorY = payload.cursor ? payload.cursor[1] : null;
    await placement.nearCursor({
      cursorX,
      cursorY,
      mode: "hud",
      stageW,
      stageH,
      panelW: HUD_W,
      panelH: HUD_H,
    });
    mode = "hud";
    if (core.connected && core.model.state === "standby") {
      void core.warmModel().catch(() => {});
    }
    try {
      const win = getCurrentWindow();
      await win.show();
      await win.setFocus();
    } catch {
      /* outside Tauri */
    }
    await tick();
    hud?.focus();
  }

  // ---- files dropped on the window (ADR-0049) ------------------------------------------------
  let dragOver = $state<{ onChat: boolean; count: number; images: number } | null>(null);
  const dropOnChat = $derived(dragOver?.onChat === true);
  let flight = $state<{ id: number; from: Point; to: Point; kinds: ("image" | "file")[]; land: () => void } | null>(null);
  let stageEl: HTMLDivElement | undefined = $state();
  type Point = { x: number; y: number };

  function landingPoint(onChat: boolean): Point {
    const box = onChat ? document.querySelector(".composer")?.getBoundingClientRect() : null;
    if (box) return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
    const stage = stageEl?.getBoundingClientRect();
    if (!stage) return { x: innerWidth / 2, y: innerHeight / 2 };
    return { x: stage.left + bodyX, y: stage.top + stageH - 8 - 24 * scale };
  }

  function fly(from: Point, onChat: boolean, paths: string[]): Promise<void> {
    const kinds = paths.map((p) => (isImageFile(p) ? "image" : "file") as "image" | "file");
    flight?.land();
    return new Promise((land) => (flight = { id: Date.now(), from, to: landingPoint(onChat), kinds, land }));
  }

  function overChat(pos: { x: number; y: number }): boolean {
    if (!chatOpen) return false;
    const el = document.elementFromPoint(pos.x / devicePixelRatio, pos.y / devicePixelRatio);
    return !!el?.closest('[aria-label="SPA chat"]');
  }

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
    isChatOpen: () => chatOpen,
    closeChat: async () => {
      await closePanel();
      if (noticeRoom) await placement.place({ chat: false, stageW, stageH, chatW, chatH: CHAT_H });
    },
    openChat: (focus = true) => openChat(focus),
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
        prefs = {
          sleep_after_minutes: s.companion.sleep_after_minutes ?? 5,
          sleep_corner: s.companion.sleep_corner ?? "bottom-right",
          scale: s.companion.scale === 2 ? 2 : 3,
          opacity: s.companion.opacity ?? 100,
          chatter: s.companion.chatter ?? "sometimes",
          summon_read_selection: Boolean(s.companion.summon_read_selection),
          summon_excluded_apps: Array.isArray(s.companion.summon_excluded_apps)
            ? s.companion.summon_excluded_apps
            : [],
          open_chat_on_approval: Boolean(s.companion.open_chat_on_approval),
        };
        look.set(s.companion.appearance);
        shortcuts.setFromSettings(s.companion);
        if (!prefs.summon_read_selection) selection = null;
      }
      updateCheckOn = s.update_check !== false;
      void updates.checkIfDue(updateCheckOn);
      void setSummonOptions(Boolean(prefs.summon_read_selection), prefs.summon_excluded_apps ?? []).catch(() => {});
      // The core's saved keys win over what Rust started with; only once per launch, because a
      // later Settings save stages and commits its own keys (a re-apply would race it).
      if (!savedApplied) {
        savedApplied = true;
        void shortcutApplySaved({ summon: shortcuts.value("summon"), stop_all: shortcuts.value("stop_all") })
          .then((entries) => shortcuts.setStatus(entries))
          .catch(() => {});
      }
      void core.listWatches().catch(() => {});
      void core.getInbox({ include_read: false, limit: 1 }).catch(() => {});
      if (!sleepCtrl.sleeping) await placeFor(mode);
    } catch {
      /* not connected yet; loaded on connect */
    }
  }

  onMount(() => {
    core.start();
    void placeFor("closed");
    const offs: Array<() => void> = [];
    // Rust may report its startup state before this listener exists: ask once as well.
    void shortcutStatus().then((s) => shortcuts.setStatus(s)).catch(() => {});
    offs.push(watchShortcutStatus());
    const un = [
      listen("kill-switch", () => core.control("agent.stop")),
      listen("sleep-now", () => sleepCtrl.sleep()),
      listen<SummonEventPayload>("summon-activated", (ev) => {
        void handleSummon(ev.payload);
      }),
      listen("show-first-chat", async () => {
        await openChat(false);
        await tick();
        chat?.showExample(FIRST_CHAT_EXAMPLE);
      }, { target: "main" }),
    ];
    offs.push(
      core.onEvent((method) => {
        if (isBackgroundEvent(method)) return;
        sleepCtrl.touch(method);
        if (method === "settings.changed") void loadPrefs();
        if (!chatOpen && (method === "agent.message" || method === "task.completed" || method === "task.failed")) {
          unread += 1;
        }
        if (method === "approval.requested" || method === "task.waiting") {
          if (prefs.open_chat_on_approval) {
            void openChat(false);
          } else if (mode === "closed") {
            void openHud(false);
          }
        } else if (sleepCtrl.sleeping && (method === "instruction.received" || method === "agent.stopped")) {
          void sleepCtrl.wake(true);
        }
      }),
    );
    let moveTimer: ReturnType<typeof setTimeout> | null = null;
    try {
      getCurrentWindow()
        .onMoved(() => {
          if (dragging || placement.shouldIgnoreMove()) return;
          if (moveTimer) clearTimeout(moveTimer);
          moveTimer = setTimeout(() => panelOpen && !dragging && void placeFor(mode), 300);
        })
        .then((f) => offs.push(f));
      getCurrentWebview()
        .onDragDropEvent((ev) => {
          const p = ev.payload;
          if (p.type === "enter") {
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
    const updateTick = setInterval(() => void updates.checkIfDue(updateCheckOn), 3_600_000);
    const idle = setInterval(() => {
      const after = prefs.sleep_after_minutes * 60_000;
      if (after > 0 && !sleepCtrl.sleeping && Date.now() - sleepCtrl.lastActive > after) sleepCtrl.sleep();
    }, 5_000);
    let remarkTimer: ReturnType<typeof setTimeout> | null = null;
    const planRemark = () => {
      const ms = nextRemark(prefs.chatter);
      remarkTimer = setTimeout(() => {
        const quiet =
          !sleepCtrl.sleeping &&
          !dragging &&
          !panelOpen &&
          !menu &&
          !confirmQuit &&
          !reaction &&
          !speech.said &&
          !core.activeNotice;
        if (quiet && !core.busy && !core.approvals.length && core.waiting === null) speak("idle", true);
        planRemark();
      }, ms ?? 60_000);
    };
    planRemark();
    const touch = () => sleepCtrl.touch();
    const key = (e: KeyboardEvent) => {
      touch();
      if (!matchesCombo(e, shortcuts.value("close_panel"))) return;
      if (menu) menu = false;
      else if (confirmQuit) confirmQuit = false;
      else void closePanel();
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
    if (core.connected) void loadPrefs();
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
      void startDrag();
    }
  }
  async function startDrag() {
    dragging = true;
    const how = pickNew("drag", DRAG);
    react(how);
    speak(how === "held" ? "scared" : how === "zoom" ? "zoom" : "carried");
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
    if (panelOpen) await placeFor(mode);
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
      chatTimer = setTimeout(() => void toggleChat(), 300);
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

  // ---- Proactive notice bubble mapping & actions (ADR-0060) -------------------------------
  function toBubbleNotice(item: ProactiveItem | null): ProactiveNotice | null {
    if (!item) return null;
    return {
      id: item.id,
      text: item.text || item.summary || item.title || "Proactive update",
      sourceKind: item.source_kind ?? "local",
      sourceDomain: item.source_domain ?? null,
      sourceLabel: item.source_label ?? null,
    };
  }

  const bubbleNotice = $derived(!panelOpen && !menu ? toBubbleNotice(core.activeNotice) : null);

  // ---- Global keys that didn't work at startup (ADR-0062 §4.9) -----------------------------
  // A card above the character, never a chat message. Stop everything shows first; × hides an
  // action's card until the next launch.
  const SHORT_NAME: Record<GlobalAction, string> = { summon: "Summon", stop_all: "Stop everything" };
  let hiddenProblems = $state<GlobalAction[]>([]);
  let probeResults = $state<Record<string, string | null>>({});
  let noticeDone = $state<{ problem: ShortcutProblem; text: string } | null>(null);
  let noticeWorking = $state(false);
  const problemEntry = $derived<StatusEntry | null>(
    shortcuts.broken
      .filter((e) => !hiddenProblems.includes(e.action))
      .sort((a, b) => (a.action === "stop_all" ? -1 : b.action === "stop_all" ? 1 : 0))[0] ?? null,
  );
  const shortcutProblem = $derived.by<ShortcutProblem | null>(() => {
    if (noticeDone) return noticeDone.problem;
    if (!problemEntry) return null;
    const saved = shortcuts.value(problemEntry.action);
    return { entry: problemEntry, saved, suggestion: probeResults[`${problemEntry.action}:${saved}`] ?? null };
  });
  // The room stays while the menu is open (the card hides, the window keeps its size); going
  // to sleep gives it back first (see closeChat below), so the walk moves a character-sized window.
  const noticeRoom = $derived(Boolean(shortcutProblem) && mode === "closed" && !sleepCtrl.sleeping);

  // Make room for the card when it shows, and give it back when it closes.
  $effect(() => {
    noticeRoom;
    if (untrack(() => mode === "closed" && !dragging && !sleepCtrl.sleeping)) void placeFor("closed");
  });

  $effect(() => {
    const entry = problemEntry;
    if (!entry) return;
    const saved = shortcuts.value(entry.action);
    const key = `${entry.action}:${saved}`;
    if (untrack(() => key in probeResults)) return;
    probeResults[key] = null;
    void shortcutProbe(entry.action, saved).then((found) => {
      probeResults[key] = found.find((c) => !shortcuts.owner(c, entry.action)) ?? null;
    });
  });

  function chooseShortcutKeys(action: GlobalAction): void {
    requestSettingsTab(`shortcuts#${action}`);
    void openSettings().catch(() => {});
  }

  /** "Use {suggestion}": the same path as Settings — stage, save, commit. */
  async function useShortcut(problem: ShortcutProblem, combo: string): Promise<void> {
    const action = problem.entry.action;
    noticeWorking = true;
    try {
      try {
        await shortcutStage(action, combo);
      } catch {
        chooseShortcutKeys(action);
        return;
      }
      let ok = false;
      try {
        const snap = await core.patchSettings({ companion: { shortcuts: { [action]: combo } } });
        shortcuts.setFromSettings(snap.settings?.companion);
        ok = true;
      } catch {
        /* the old keys stay */
      }
      if (ok) await shortcutCommit([action]).catch(() => {});
      else await shortcutAbort([action]).catch(() => {});
      if (!ok) {
        chooseShortcutKeys(action);
        return;
      }
      await shortcutStatus().then((s) => shortcuts.setStatus(s)).catch(() => {});
      noticeDone = { problem, text: `${SHORT_NAME[action]} is now ${displayCombo(combo)}.` };
      setTimeout(() => (noticeDone = null), 3000);
    } finally {
      noticeWorking = false;
    }
  }

  async function onNoticeOpen(n: ProactiveNotice): Promise<void> {
    await core.openNotice(n.id).catch(() => {});
    await openChat(true, "chat");
  }
  async function onNoticeSnooze(n: ProactiveNotice, minutes: number): Promise<void> {
    await core.snoozeNotice(n.id, minutes).catch(() => {});
  }
  async function onNoticeMute(n: ProactiveNotice): Promise<void> {
    const watchId = core.activeNotice?.watch_id;
    if (watchId) {
      await core.updateWatch({ watch_id: watchId, enabled: false }).catch(() => {});
    } else {
      await core.setWatchesPaused(true).catch(() => {});
    }
    await core.dismissNotice(n.id).catch(() => {});
  }
  function onNoticeCollapse(n: ProactiveNotice): void {
    core.clearActiveNotice(n.id);
  }
  async function onNoticeDismiss(n: ProactiveNotice): Promise<void> {
    await core.dismissNotice(n.id).catch(() => {});
  }

  async function toggleWatches(): Promise<void> {
    menu = false;
    await core.setWatchesPaused(!core.watchesPaused).catch(() => {});
  }

  // ---- Pure presence reducer (ADR-0021, ADR-0059) -----------------------------------------
  const presence = $derived(
    core.presence({
      sleeping: sleepCtrl.sleeping,
      sleepPhase: sleepCtrl.phase,
      ...(hudOpen && !core.busy ? { workPhase: "summoned" as const } : {}),
    }),
  );
  const inBed = $derived(sleepCtrl.phase === "bed");
  const sayTop = $derived(inBed ? stageH - 36 * scale : headTop);
  const showPeek = $derived(!panelOpen && !sleepCtrl.sleeping && !menu && !dragging && !speech.said && !bubbleNotice);
  const menuWatches = $derived(core.watchesActive ? !core.watchesPaused : null);
</script>

<main
  class:chat-left={placement.chatLeft}
  style="--stage-w:{stageW}px; --stage-h:{stageH}px; --chat-w:{chatW}px; --chat-h:{CHAT_H}px; --hud-w:{HUD_W}px; --hud-h:{HUD_H}px; --body-x:{bodyX}px; --head-top:{headTop}px; --say-top:{sayTop}px"
>
  {#if chatOpen}
    <ChatPanel
      bind:this={chat}
      bind:confirmQuit
      bind:selection
      left={placement.chatLeft}
      dropping={dropOnChat}
      wide={wideChat}
      onwidth={toggleChatWidth}
      onclose={closePanel}
    />
  {:else if noticeRoom && shortcutProblem}
    <div class="notice-room" class:hidden={menu}>
      <ShortcutNotice
        problem={shortcutProblem}
        tail={placement.chatLeft ? "right" : "left"}
        done={noticeDone?.text ?? null}
        working={noticeWorking}
        onuse={(combo) => void useShortcut(shortcutProblem!, combo)}
        onchoose={() => chooseShortcutKeys(shortcutProblem!.entry.action)}
        onclose={() => (hiddenProblems = [...hiddenProblems, shortcutProblem!.entry.action])}
      />
    </div>
  {:else if hudOpen}
    <ControlHud
      bind:this={hud}
      bind:selection
      left={placement.chatLeft}
      blockedReason={summonBlocked}
      onexpand={(opts) => void openChat(true, opts?.tab ?? "chat")}
      onclose={closePanel}
    />
  {/if}

  <div class="stage" class:asleep={inBed} class:walking={sleepCtrl.phase === "walk"} bind:this={stageEl}>
    {#if dragOver && !dragOver.onChat}
      <DropHint count={dragOver.count} images={dragOver.images} {scale} {inBed} {bodyX} {stageW} />
    {/if}
    {#if menu}
      <CharacterMenu
        chatOpen={chatOpen}
        canSleep={!core.busy && core.approvals.length === 0 && core.waiting === null}
        status={presence.label}
        tone={presence.badgeTone}
        busy={core.busy && !core.stopped}
        modelLabel={core.model.label ?? core.model.alias}
        isCloud={Boolean(core.model.cloud)}
        standby={core.standby}
        watchesActive={menuWatches}
        onToggleWatches={menuWatches !== null ? toggleWatches : null}
        onchat={() => { menu = false; void toggleChat(); }}
        onsleep={() => { menu = false; void sleepCtrl.sleep(); }}
        onstop={() => { menu = false; void core.control("agent.stop"); }}
        onsettings={() => { menu = false; void openSettings(); }}
        onquit={() => { menu = false; chatOpen ? (confirmQuit = true) : void quitApp(); }}
      />
    {/if}
    {#if bubbleNotice && !noticeRoom}
      <NoticeBubble
        notice={bubbleNotice}
        onopen={onNoticeOpen}
        onsnooze={onNoticeSnooze}
        onmute={onNoticeMute}
        oncollapse={onNoticeCollapse}
        ondismiss={onNoticeDismiss}
      />
    {:else}
      <SpeechBubble said={dragOver && !dragOver.onChat ? null : speech.said} />
    {/if}
    {#if showPeek}
      <ChatBadge
        alert={core.approvals.length > 0 || core.waiting !== null}
        {unread}
        noticeCount={core.unreadNotices}
        onclick={() => void openChat()}
      />
    {/if}
    <Character
      anim={presence.anim}
      prop={presence.prop}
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
      onactivate={() => (sleepCtrl.sleeping ? void sleepCtrl.wake() : void toggleChat())}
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
    flex-direction: row-reverse; /* panel on the right of the character */
  }
  main.chat-left { flex-direction: row; }
  .notice-room {
    flex: none; width: 236px; height: max(var(--stage-h), 176px); padding: 6px 4px;
    display: flex; align-items: center;
  }
  .notice-room.hidden { visibility: hidden; }

  .stage {
    position: relative; flex: none; width: var(--stage-w); height: var(--stage-h);
    display: flex; align-items: flex-end; justify-content: center; overflow: hidden;
  }
</style>
