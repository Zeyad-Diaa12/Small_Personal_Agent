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
  import {
    MENU_ROOM_W,
    NOTICE_DEFAULT_H,
    NOTICE_ROOM_W,
    SHORTCUT_DEFAULT_H,
    computeSideCardVertical,
    computeSideRoomRequest,
    headCenterFromBottom,
    shouldStackOverlay,
  } from "../features/character/overlayLayout";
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
    pointerEvent,
    primaryButtonDown,
    quitApp,
    setSummonOptions,
    type LayoutMode,
  } from "../platform/window";

  const CHAT_W_MIN = 340;
  const CHAT_W_MAX = 960;
  const CHAT_W_DEFAULT = 440;
  const CHAT_W_WIDE = 620;
  const CHAT_H_MIN = 400;
  const CHAT_H_MAX = 960;
  const CHAT_H_DEFAULT = 580;
  const CHAT_H_WIDE = 680;
  const CHAT_SIZE_KEY = "spa.chat.size";
  const HUD_W = 336;
  const HUD_H = 380;
  const clamp = (v: number, lo: number, hi: number) => Math.round(Math.min(hi, Math.max(lo, v)));
  function loadChatSize(): { w: number; h: number } {
    try {
      const raw = localStorage.getItem(CHAT_SIZE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        const w = Number(parsed?.w);
        const h = Number(parsed?.h);
        if (Number.isFinite(w) && Number.isFinite(h)) {
          return { w: clamp(w, CHAT_W_MIN, CHAT_W_MAX), h: clamp(h, CHAT_H_MIN, CHAT_H_MAX) };
        }
      }
    } catch {
      /* ignore */
    }
    return { w: CHAT_W_DEFAULT, h: CHAT_H_DEFAULT };
  }
  function saveChatSize(w: number, h: number): void {
    try {
      localStorage.setItem(CHAT_SIZE_KEY, JSON.stringify({ w, h }));
    } catch {
      /* ignore */
    }
  }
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
  const initialSize = loadChatSize();
  let chatW = $state(initialSize.w);
  let chatH = $state(initialSize.h);
  let compactSize = $state<{ w: number; h: number }>({ w: CHAT_W_DEFAULT, h: CHAT_H_DEFAULT });
  const wideChat = $derived(chatW >= CHAT_W_WIDE - 20);
  const chatOpen = $derived(mode === "chat");
  const hudOpen = $derived(mode === "hud");
  const panelOpen = $derived(mode !== "closed");

  let setupShown = false;
  let chat: ChatPanel | undefined = $state();
  let hud: ControlHud | undefined = $state();
  let confirmQuit = $state(false);
  let menu = $state(false);
  let menuHeight = $state(0);
  let noticeHeight = $state(0);
  let shortcutHeight = $state(0);
  let viewportW = $state(typeof innerWidth === "number" ? innerWidth : 0);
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

  async function placeFor(
    nextMode: LayoutMode,
    overlayOverride?: "menu" | "shortcut" | "notice" | null,
  ): Promise<void> {
    if (nextMode === "closed") {
      const overlay = overlayOverride !== undefined ? overlayOverride : sideOverlay;
      const measuredH =
        overlay === "menu"
          ? menuHeight
          : overlay === "shortcut"
            ? shortcutHeight
            : overlay === "notice"
              ? noticeHeight
              : 0;
      const req = computeSideRoomRequest({
        overlay,
        stageH,
        measuredH,
        fallbackChatW: chatW,
        fallbackChatH: chatH,
      });
      await placement.place({ chat: req.chat, stageW, stageH, chatW: req.chatW, chatH: req.chatH });
    } else if (nextMode === "hud") {
      await placement.place({ chat: true, stageW, stageH, chatW: HUD_W, chatH: HUD_H });
    } else {
      await placement.place({ chat: true, stageW, stageH, chatW, chatH });
    }
  }

  async function closeMenu(restoreFocus = false): Promise<void> {
    if (!menu) return;
    menu = false;
    menuHeight = 0;
    if (mode === "closed" && !dragging && sleepCtrl.phase !== "walk") {
      await placeFor("closed");
    }
    if (restoreFocus) {
      await tick();
      stageEl?.querySelector<HTMLElement>(".character")?.focus({ preventScroll: true });
    }
  }

  // The text read at a Summon keypress belongs to that Summon only (ADR-0059 §2): any other
  // way of opening a panel, and closing one, drops it.
  async function openHud(focus = true): Promise<void> {
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false, true);
    menu = false;
    if (mode !== "hud") {
      selection = null;
      await placeFor("hud");
      mode = "hud";
    }
    if (focus) tick().then(() => hud?.focus());
  }

  async function openChat(focus = true, tab?: "chat" | "inbox"): Promise<void> {
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false, true);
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

  async function resizeChat(nextW: number, nextH: number, persist = false): Promise<void> {
    const w = clamp(nextW, CHAT_W_MIN, CHAT_W_MAX);
    const h = clamp(nextH, CHAT_H_MIN, CHAT_H_MAX);
    if (w !== chatW || h !== chatH) {
      chatW = w;
      chatH = h;
      if (chatOpen) await placeFor("chat");
    }
    if (persist) saveChatSize(chatW, chatH);
  }

  async function toggleChatWidth(): Promise<void> {
    if (wideChat) {
      await resizeChat(compactSize.w, compactSize.h, true);
    } else {
      compactSize = { w: chatW, h: chatH };
      await resizeChat(CHAT_W_WIDE, Math.max(chatH, CHAT_H_WIDE), true);
    }
  }

  async function handleSummon(payload: SummonEventPayload): Promise<void> {
    sleepCtrl.rise(); // straight to the cursor, not back to its old spot first
    menu = false;
    // Summon always starts a fresh chat when idle so prior chat history/taint never bleeds in.
    if (core.connected && !core.busy && (core.chatId !== null || core.chat.length > 0)) {
      await core.request("chats.new").catch(() => {});
    }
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
    if (sleepCtrl.sleeping) await sleepCtrl.wake(false, true);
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
      if (sideOverlay !== null) await placement.place({ chat: false, stageW, stageH, chatW, chatH });
    },
    openChat: (focus = true) => openChat(focus),
    clearMenu: () => {
      menu = false;
      menuHeight = 0;
    },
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
      core.onEvent((method, params) => {
        if (method === "computer.pointer") void pointerEvent(params).catch(() => {});
      }),
    );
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
    const onResize = () => {
      viewportW = innerWidth;
    };
    const onOutsidePointer = (e: PointerEvent) => {
      if (!menu) return;
      const target = e.target as Element | null;
      if (target?.closest(".menu") || target?.closest(".character")) return;
      void closeMenu();
    };
    const onOutsideContext = (e: MouseEvent) => {
      if (!menu) return;
      const target = e.target as Element | null;
      if (target?.closest(".menu") || target?.closest(".character")) return;
      e.preventDefault();
      void closeMenu();
    };
    const onWindowBlur = () => {
      if (menu) void closeMenu();
    };
    const key = (e: KeyboardEvent) => {
      touch();
      if (!matchesCombo(e, shortcuts.value("close_panel"))) return;
      if (menu) void closeMenu(true);
      else if (confirmQuit) confirmQuit = false;
      else void closePanel();
    };
    addEventListener("keydown", key);
    addEventListener("pointermove", touch, { passive: true });
    addEventListener("pointerdown", onOutsidePointer, true);
    addEventListener("contextmenu", onOutsideContext, true);
    addEventListener("blur", onWindowBlur);
    addEventListener("resize", onResize, { passive: true });
    return () => {
      un.forEach((p) => p.then((f) => f()));
      offs.forEach((f) => f());
      clearInterval(idle);
      clearInterval(updateTick);
      if (remarkTimer) clearTimeout(remarkTimer);
      speech.dispose();
      removeEventListener("keydown", key);
      removeEventListener("pointermove", touch);
      removeEventListener("pointerdown", onOutsidePointer, true);
      removeEventListener("contextmenu", onOutsideContext, true);
      removeEventListener("blur", onWindowBlur);
      removeEventListener("resize", onResize);
    };
  });

  $effect(() => {
    if (core.connected) {
      void loadPrefs();
      void core.refreshAttention();
      void core.request("proactive.redeliver", {}).catch(() => {});
    }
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
    if (menu) void closeMenu();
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
  async function onContext(e: MouseEvent): Promise<void> {
    e.preventDefault();
    sleepCtrl.touch();
    if (sleepCtrl.phase === "walk") return;
    if (menu) {
      await closeMenu();
      return;
    }
    if (mode === "closed") {
      await placeFor("closed", "menu");
    }
    menu = true;
  }

  // ---- Proactive notice bubble mapping & actions (ADR-0060) -------------------------------
  function toBubbleNotice(item: ProactiveItem | null): ProactiveNotice | null {
    if (!item) return null;
    // Display minimization (ADR-0060 Wave 2): for MCP/email notices, never flash message bodies
    // on the desktop bubble — show only the minimized HUD title/subtitle until opened.
    let displayText: string;
    if (item.invitation) {
      displayText = item.invitation;
    } else if (item.source_kind === "mcp" && item.hud_subtitle) {
      displayText = item.hud_subtitle;
    } else if (item.hud_title || item.hud_subtitle) {
      displayText = item.hud_subtitle
        ? `${item.hud_title || item.title || ""}: ${item.hud_subtitle}`.replace(/^:\s*/, "")
        : (item.hud_title ?? item.title ?? "Proactive update");
    } else if (item.source_kind === "mcp") {
      displayText = item.title || item.source_label || "New MCP update";
    } else {
      displayText = item.text || item.summary || item.title || "Proactive update";
    }
    return {
      id: item.id,
      text: displayText,
      sourceKind: item.source_kind ?? "local",
      sourceDomain: item.source_domain ?? null,
      sourceLabel: item.source_label ?? null,
    };
  }

  const bubbleNotice = $derived(!panelOpen && !menu && !sleepCtrl.sleeping ? toBubbleNotice(core.activeNotice) : null);

  // ---- Global keys that didn't work at startup (ADR-0062 §4.9) -----------------------------
  // A card beside the character, never a chat message. Stop everything shows first; × hides an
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

  // One reserved side-room slot when closed: menu (even while sleeping in bed), shortcut
  // notice, or proactive notice. Keeps the character stationary and unclipped.
  const sideOverlay = $derived<"menu" | "shortcut" | "notice" | null>(
    mode !== "closed" || sleepCtrl.phase === "walk"
      ? null
      : menu
        ? "menu"
        : shortcutProblem && !sleepCtrl.sleeping
          ? "shortcut"
          : bubbleNotice && !sleepCtrl.sleeping
            ? "notice"
            : null,
  );
  const sideRoomReq = $derived(
    computeSideRoomRequest({
      overlay: sideOverlay,
      stageH,
      measuredH:
        sideOverlay === "menu"
          ? menuHeight
          : sideOverlay === "shortcut"
            ? shortcutHeight
            : sideOverlay === "notice"
              ? noticeHeight
              : 0,
      fallbackChatW: chatW,
      fallbackChatH: chatH,
    }),
  );
  const stackOverlay = $derived(
    sideOverlay !== null &&
      shouldStackOverlay(viewportW, stageW, sideOverlay === "menu" ? MENU_ROOM_W : NOTICE_ROOM_W),
  );

  // Reserve side room when an overlay appears or changes height, and give it back when cleared.
  let lastSidePlace = "";
  $effect(() => {
    const key = `${sideOverlay ?? "none"}:${sideRoomReq.chatW}:${sideRoomReq.chatH}:${stageW}:${stageH}`;
    if (key === lastSidePlace) return;
    lastSidePlace = key;
    if (untrack(() => mode === "closed" && !dragging && sleepCtrl.phase !== "walk")) {
      void placeFor("closed");
    }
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

  function noticeIds(id: string): string[] {
    const item = core.activeNotice;
    return item?.id !== id ? [] : item.bundled ? item.item_ids ?? [] : [id];
  }

  $effect(() => {
    if (!core.connected || sideOverlay !== "notice" || !bubbleNotice || !noticeHeight) return;
    const id = bubbleNotice.id;
    let frame = 0;
    function acknowledge() {
      cancelAnimationFrame(frame);
      if (document.hidden) return;
      frame = requestAnimationFrame(() => {
        const ids = noticeIds(id);
        if (ids.length && !document.hidden && sideOverlay === "notice") {
          void core.request("proactive.presented", { item_ids: ids }).catch(() => {});
        }
      });
    }
    document.addEventListener("visibilitychange", acknowledge);
    acknowledge();
    return () => {
      document.removeEventListener("visibilitychange", acknowledge);
      cancelAnimationFrame(frame);
    };
  });

  async function onNoticeOpen(n: ProactiveNotice): Promise<void> {
    if (core.activeNotice?.bundled) {
      await openChat(true, "inbox");
      core.clearActiveNotice(n.id);
      return;
    }
    try {
      await core.openNotice(n.id);
      await openChat(true, "chat");
    } catch {
      // Preserve the current conversation and unread item if activation was refused.
      return;
    }
  }
  async function onNoticeSnooze(n: ProactiveNotice, minutes: number): Promise<void> {
    await Promise.all(noticeIds(n.id).map(id => core.snoozeNotice(id, minutes)))
      .then(() => core.clearActiveNotice(n.id)).catch(() => {});
  }
  async function onNoticeMute(n: ProactiveNotice): Promise<void> {
    const item = core.activeNotice;
    if (item?.id !== n.id || !item.watch_id) return;
    try {
      await core.updateWatch({ watch_id: item.watch_id, revision: item.watch_revision, enabled: false });
      await core.dismissNotice(n.id);
    } catch {
      // A changed automation needs a fresh decision. Keep the update in Inbox.
      await openChat(true, "inbox");
    }
  }
  function onNoticeCollapse(n: ProactiveNotice): void {
    core.clearActiveNotice(n.id);
  }
  async function onNoticeDismiss(n: ProactiveNotice): Promise<void> {
    await Promise.all(noticeIds(n.id).map(id => core.dismissNotice(id)))
      .then(() => core.clearActiveNotice(n.id)).catch(() => {});
  }

  async function toggleWatches(): Promise<void> {
    await closeMenu();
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
  const headFromBottom = $derived(headCenterFromBottom(scale, inBed));
  const noticeLayout = $derived(
    computeSideCardVertical({
      roomH: sideRoomReq.chatH,
      cardH:
        sideOverlay === "shortcut"
          ? shortcutHeight || SHORTCUT_DEFAULT_H
          : noticeHeight || NOTICE_DEFAULT_H,
      headFromBottom,
    }),
  );
  const showPeek = $derived(!panelOpen && !sleepCtrl.sleeping && !menu && !dragging && !speech.said && !bubbleNotice);
  const menuWatches = $derived(core.watchesActive ? !core.watchesPaused : null);
</script>

{#snippet characterMenu()}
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
    onchat={() => { void closeMenu(); void toggleChat(); }}
    onsleep={() => { void closeMenu(); void sleepCtrl.sleep(); }}
    onstop={() => { void closeMenu(); void core.control("agent.stop"); }}
    onsettings={() => { void closeMenu(); void openSettings(); }}
    onquit={() => { void closeMenu(); chatOpen ? (confirmQuit = true) : void quitApp(); }}
    onclose={() => void closeMenu(true)}
    onheight={(h) => { if (Math.abs(h - menuHeight) > 1) menuHeight = h; }}
  />
{/snippet}

<main
  class:chat-left={placement.chatLeft}
  class:stack-overlay={stackOverlay}
  style="--stage-w:{stageW}px; --stage-h:{stageH}px; --chat-w:{chatW}px; --chat-h:{chatH}px; --hud-w:{HUD_W}px; --hud-h:{HUD_H}px; --body-x:{bodyX}px; --head-top:{headTop}px; --say-top:{sayTop}px; --head-bottom:{headFromBottom}px; --side-w:{sideRoomReq.chatW}px; --side-h:{sideRoomReq.chatH}px"
>
  {#if panelOpen}
    <div class="side-slot" class:left={placement.chatLeft}>
      {#if chatOpen}
        <ChatPanel
          bind:this={chat}
          bind:confirmQuit
          bind:selection
          left={placement.chatLeft}
          dropping={dropOnChat}
          wide={wideChat}
          width={chatW}
          height={chatH}
          onresize={resizeChat}
          onwidth={toggleChatWidth}
          onclose={closePanel}
        />
      {:else if hudOpen}
        <ControlHud
          pendingActions={core.pendingActions}
          bind:this={hud}
          bind:selection
          left={placement.chatLeft}
          blockedReason={summonBlocked}
          onexpand={(opts) => void openChat(true, opts?.tab ?? "chat")}
          onclose={closePanel}
        />
      {/if}
      {#if menu}
        <div class="menu-overlay" class:left={placement.chatLeft}>
          {@render characterMenu()}
        </div>
      {/if}
    </div>
  {:else if sideOverlay === "menu"}
    <div class="menu-room" class:left={placement.chatLeft} class:stacked={stackOverlay}>
      {@render characterMenu()}
    </div>
  {:else if sideOverlay === "shortcut" && shortcutProblem}
    <div
      class="notice-room"
      class:left={placement.chatLeft}
      style="padding-bottom:{noticeLayout.cardBottom}px"
    >
      <ShortcutNotice
        problem={shortcutProblem}
        tail={placement.chatLeft ? "right" : "left"}
        tailBottom={noticeLayout.tailFromCardBottom}
        done={noticeDone?.text ?? null}
        working={noticeWorking}
        onuse={(combo) => void useShortcut(shortcutProblem!, combo)}
        onchoose={() => chooseShortcutKeys(shortcutProblem!.entry.action)}
        onclose={() => (hiddenProblems = [...hiddenProblems, shortcutProblem!.entry.action])}
        onheight={(h) => { if (Math.abs(h - shortcutHeight) > 1) shortcutHeight = h; }}
      />
    </div>
  {:else if sideOverlay === "notice" && bubbleNotice}
    <div
      class="notice-room"
      class:left={placement.chatLeft}
      style="padding-bottom:{noticeLayout.cardBottom}px"
    >
      <NoticeBubble
        notice={bubbleNotice}
        tail={placement.chatLeft ? "right" : "left"}
        tailBottom={noticeLayout.tailFromCardBottom}
        onopen={onNoticeOpen}
        onsnooze={onNoticeSnooze}
        onmute={core.activeNotice?.bundled ? undefined : onNoticeMute}
        oncollapse={onNoticeCollapse}
        ondismiss={onNoticeDismiss}
        onheight={(h) => { if (Math.abs(h - noticeHeight) > 1) noticeHeight = h; }}
      />
    </div>
  {/if}

  <div class="stage" class:asleep={inBed} class:walking={sleepCtrl.phase === "walk"} bind:this={stageEl}>
    {#if dragOver && !dragOver.onChat}
      <DropHint count={dragOver.count} images={dragOver.images} {scale} {inBed} {bodyX} {stageW} />
    {/if}
    {#if !bubbleNotice && !menu}
      <SpeechBubble said={dragOver && !dragOver.onChat ? null : speech.said} {bodyX} {stageW} {sayTop} />
    {/if}
    {#if showPeek}
      <ChatBadge
        alert={core.approvals.length > 0 || core.waiting !== null}
        {unread}
        noticeCount={core.unreadNotices}
        pendingActions={core.pendingActions}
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
  main.stack-overlay {
    flex-direction: column;
    align-items: center;
    justify-content: flex-end;
  }

  .side-slot {
    position: relative;
    flex: none;
    display: flex;
    align-items: flex-end;
  }
  .menu-overlay {
    position: absolute;
    z-index: 20;
    bottom: 8px;
    left: 10px;
    width: 224px;
    max-width: calc(100% - 16px);
  }
  .menu-overlay.left {
    left: auto;
    right: 10px;
  }

  .menu-room {
    flex: none;
    width: var(--side-w, 240px);
    max-height: 100vh;
    padding: 6px 6px 6px 10px;
    display: flex;
    align-items: flex-end;
    justify-content: flex-start;
  }
  .menu-room.left {
    padding: 6px 10px 6px 6px;
    justify-content: flex-end;
  }
  .menu-room.stacked {
    width: min(236px, calc(100vw - 12px));
    padding: 6px;
    justify-content: center;
  }

  .notice-room {
    flex: none;
    width: var(--side-w, 264px);
    height: var(--side-h, var(--stage-h));
    max-height: 100vh;
    padding: 6px 6px 6px 10px;
    display: flex;
    align-items: flex-end;
  }
  .notice-room.left {
    padding: 6px 10px 6px 6px;
  }

  .stage {
    position: relative; flex: none; width: var(--stage-w); height: var(--stage-h);
    display: flex; align-items: flex-end; justify-content: center; overflow: hidden;
  }
</style>
