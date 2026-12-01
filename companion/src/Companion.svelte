<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount, tick } from "svelte";
  import Icon from "./lib/Icon.svelte";
  import RichText from "./lib/RichText.svelte";
  import Sprite from "./lib/Sprite.svelte";
  import { core, type Anim, type Approval, type ChatItem, type CompanionPrefs, type Reaction } from "./lib/core.svelte";

  // ---- layout: the window is only as big as the character, plus the chat when it is open ---
  const CHAT_W = 360;
  const CHAT_H = 540;
  let prefs = $state<CompanionPrefs>({ sleep_after_minutes: 5, sleep_corner: "bottom-right", scale: 3 });
  const scale = $derived(prefs.scale);
  const stageW = $derived(64 * scale + 8);
  const stageH = $derived(72 * scale + 14);
  // The body is the left 48 of the sprite's 64 columns (the rest is room for props), so
  // everything that belongs to the character is centred on the body, not on the window.
  const bodyX = $derived(4 + 24 * scale);
  const headTop = $derived(stageH - 8 - 47 * scale);

  let open = $state(false);
  let chatLeft = $state(true); // chat on the character's left (character on the right half)
  let text = $state("");
  let log: HTMLDivElement | undefined = $state();
  let input: HTMLTextAreaElement | undefined = $state();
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

  const NIGHT = ["Nap time!", "Sweet dreams!", "Zzz… o'clock", "Five more minutes…", "Recharging…", "Nighty night!", "Snooze mode!", "Bedtime!", "Dreaming of bytes…", "Off to dreamland!"];
  const MORNING = ["I'm up!", "Yawn… hi!", "Ready!", "Back to work!", "Good morning!"];
  const pick = (list: string[]) => list[Math.floor(Math.random() * list.length)];
  let sayTimer: ReturnType<typeof setTimeout> | null = null;
  function say(t: string, ms = 2800) {
    said = { text: t, id: Date.now() };
    if (sayTimer) clearTimeout(sayTimer);
    sayTimer = setTimeout(() => (said = null), ms);
  }

  const RISK: Record<string, { label: string; tone: string }> = {
    read_only: { label: "Read-only", tone: "ok" },
    reversible: { label: "Can be undone", tone: "rev" },
    sensitive: { label: "Sends data out", tone: "sens" },
    destructive: { label: "Cannot be undone", tone: "dest" },
    unknown: { label: "Unknown risk", tone: "unk" },
  };
  const SCOPE: Record<string, string> = { once: "Allow once", task: "For this task", always: "Always" };
  const SUGGESTIONS = [
    "What's on my Desktop?",
    "Sort the PDFs in Documents into a folder",
    "Remember that I prefer short answers",
  ];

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

  async function place(chat: boolean) {
    const left = await ownMove(() =>
      invoke<boolean>("place_window", { chat, stageW, stageH, chatW: CHAT_W, chatH: CHAT_H }),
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
    if (focus) tick().then(() => input?.focus());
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
    if (sleeping || dragging || core.busy || core.approvals.length || confirmQuit) return;
    menu = false;
    reopenAfterWake = open;
    await closeChat();
    sleeping = true;
    reaction = null;
    phase = "walk";
    await ownMove(() => invoke("sleep_move", { corner: prefs.sleep_corner, animate: !reduced })).catch(() => {});
    if (!sleeping || waking) return; // woken on the way
    phase = "bed";
    say(pick(NIGHT));
  }

  let waking = false;
  async function wake(withChat = false) {
    if (!sleeping || waking) return;
    waking = true;
    touch();
    if (phase === "bed") {
      phase = null;
      react("yawn");
      say(pick(MORNING), 1800);
      await wait(reduced ? 0 : 900);
    }
    phase = "walk";
    await ownMove(() => invoke("wake_move", { animate: !reduced })).catch(() => {});
    phase = null;
    sleeping = false;
    waking = false;
    if (withChat || reopenAfterWake) await openChat(!withChat);
  }

  async function loadPrefs() {
    try {
      const s = await core.request("settings.get");
      if (s.companion) prefs = s.companion;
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
      removeEventListener("keydown", key);
      removeEventListener("pointermove", touch);
    };
  });

  $effect(() => {
    if (core.connected) loadPrefs();
  });

  $effect(() => {
    core.chat.length;
    core.approvals.length;
    core.busy;
    tick().then(() => log?.scrollTo({ top: log.scrollHeight, behavior: reduced ? "auto" : "smooth" }));
  });

  // ---- pointer on the character ------------------------------------------------------------
  let down: { x: number; y: number } | null = null;
  let streak = 0;
  let lastClick = 0;
  let lastSingle: Reaction = "giggle";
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
    react("held");
    getCurrentWindow().startDragging().catch(() => {});
    // The OS owns the drag, so the page gets no pointer-up and the window may sit still while
    // the button is held: ask whether the button is still down, and only then let go.
    await wait(120);
    while (await invoke<boolean>("primary_button_down").catch(() => false)) await wait(80);
    dragging = false;
    react("land");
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
      streak = 0;
    } else if (streak >= 3) {
      if (reaction !== "petted") react("petted");
    } else if (streak === 2) {
      chatTimer = setTimeout(toggleChat, 300); // a double click opens or closes the chat
    } else {
      lastSingle = lastSingle === "poked" ? "giggle" : Math.random() < 0.5 ? "poked" : "giggle";
      react(lastSingle);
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

  // ---- chat --------------------------------------------------------------------------------
  async function send(value = text) {
    const t = value.trim();
    if (!t || core.busy || !core.connected) return;
    text = "";
    await tick();
    autosize();
    await core.submit(t);
  }
  function onKey(e: KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    }
  }
  function autosize() {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
  }
  function respond(a: Approval, answer: "approve" | "reject", scope = "once") {
    core.respond(a, answer, scope).catch((err) => core.add({ kind: "error", text: "Could not answer", detail: String(err) }));
  }
  function argRows(args: Record<string, unknown>) {
    return Object.entries(args).map(([k, v]) => [k.replaceAll("_", " "), typeof v === "string" ? v : JSON.stringify(v)]);
  }
  async function newChat() {
    await core.request("chat.clear").catch(() => {});
    core.chat = [];
    input?.focus();
  }
  const label = (tool: string) => tool.replace(/^[^_]+__/, "").replaceAll("_", " ");
  const tailOf = (s: string, n = 34) => (s.length > n ? `…${s.slice(-n)}` : s);

  // Consecutive tool steps are shown together, as one small timeline.
  type Row = { kind: "tools"; items: ChatItem[]; key: string } | { kind: "one"; item: ChatItem; key: string };
  const rows = $derived.by(() => {
    const out: Row[] = [];
    core.chat.forEach((item, i) => {
      const key = `${item.time}:${i}`;
      const last = out[out.length - 1];
      if (item.kind === "tool") {
        if (last?.kind === "tools") last.items.push(item);
        else out.push({ kind: "tools", items: [item], key });
      } else out.push({ kind: "one", item, key });
    });
    return out;
  });

  const connecting = $derived(!core.connected);
  const ready = $derived(core.connected && core.model.state === "ready");
  const modelLine = $derived(
    connecting ? "waking up"
    : core.model.state === "ready" ? (core.model.alias ?? "ready")
    : core.model.state === "starting" ? `loading ${core.model.alias ?? "the model"}`
    : core.model.state === "missing" ? "no model set up"
    : core.model.state === "error" ? "model problem" : core.model.state,
  );
  const statusLine = $derived(
    core.stopped ? "Stopped" : core.approvals.length ? "Waiting for you" : core.busy ? (core.status || "Working") : `${modelLine} · on this computer`,
  );
  const placeholder = $derived(
    core.stopped ? "Stopped" : core.busy ? "Working on it…" : !ready ? "Waiting for the model…" : "Ask SPA anything",
  );
  const anim = $derived<Anim>(phase === "walk" ? "walk" : phase === "bed" ? "bed" : sleeping ? "idle" : core.anim);
  const inBed = $derived(phase === "bed");
  // In bed the head lies lower: the speech pop-up sits above wherever the head is.
  const sayTop = $derived(inBed ? stageH - 36 * scale : headTop);
  const showPeek = $derived(!open && !sleeping && !menu && !dragging && !said);
</script>

<main
  class:chat-left={chatLeft}
  style="--stage-w:{stageW}px; --stage-h:{stageH}px; --chat-w:{CHAT_W}px; --chat-h:{CHAT_H}px; --body-x:{bodyX}px; --head-top:{headTop}px; --say-top:{sayTop}px"
>
  {#if open}
    <div class="bubble">
      <section class="panel" aria-label="SPA chat">
        <header data-tauri-drag-region>
          <span class="avatar" aria-hidden="true"><Sprite anim={core.anim} scale={1} /></span>
          <span class="who" data-tauri-drag-region>
            <b data-tauri-drag-region>SPA <span class="dot" class:ready class:busy={core.busy} class:off={connecting || core.stopped}></span></b>
            <small data-tauri-drag-region title={core.model.detail}>{statusLine}</small>
          </span>
          <span class="tools">
            <button class="ic" title="New chat" aria-label="New chat" onclick={newChat} disabled={core.busy}><Icon name="plus" size={14} /></button>
            <button class="ic" title="Settings" aria-label="Settings" onclick={() => invoke("open_settings")}><Icon name="gear" size={14} /></button>
            <button class="ic" title="Hide chat (Esc)" aria-label="Hide chat" onclick={closeChat}><Icon name="minus" size={14} /></button>
            <button class="ic" title="Quit SPA" aria-label="Quit SPA" onclick={() => (confirmQuit = true)}><Icon name="close" size={14} /></button>
          </span>
        </header>

        {#if confirmQuit}
          <div class="quit" role="alertdialog" aria-label="Quit SPA?">
            <span>Quit SPA? The agent and the model stop too.</span>
            <span class="row">
              <button class="ghost" onclick={() => (confirmQuit = false)}>Stay</button>
              <button class="danger" onclick={() => invoke("quit_app")}>Quit</button>
            </span>
          </div>
        {/if}

        <div class="log" bind:this={log} role="log" aria-live="polite">
          {#if connecting}
            <p class="hint">{core.error ? "Starting the agent core. The first start can take a few seconds." : "Connecting…"}</p>
          {:else if core.model.state === "missing" || core.model.state === "error"}
            <div class="notice">
              <b>{core.model.state === "missing" ? "No model is set up yet" : "The model could not start"}</b>
              <p>{core.model.detail}</p>
              <button class="primary" onclick={() => invoke("open_settings")}>Open model settings</button>
            </div>
          {:else if core.model.state === "starting" && core.chat.length === 0}
            <p class="hint">Loading the model on this computer…</p>
          {/if}

          {#if ready && core.chat.length === 0}
            <div class="welcome">
              <p class="hello">Hi! I'm SPA.</p>
              <p class="sub">I work on this computer and ask before anything risky.</p>
              <div class="chips">
                {#each SUGGESTIONS as s}
                  <button class="chip" onclick={() => send(s)}><Icon name="send" size={10} />{s}</button>
                {/each}
              </div>
            </div>
          {/if}

          {#each rows as row (row.key)}
            {#if row.kind === "tools"}
              <ol class="steps">
                {#each row.items as item}
                  <li class="step {item.status}" title={item.detail}>
                    <span class="mark">
                      {#if item.status === "running"}<span class="dots"><i></i><i></i><i></i></span>
                      {:else if item.status === "failed"}<Icon name="cross" size={11} />
                      {:else}<Icon name="check" size={11} />{/if}
                    </span>
                    <span class="name">{label(item.text)}</span>
                    {#if item.detail}<span class="arg">{tailOf(item.detail)}</span>{/if}
                  </li>
                {/each}
              </ol>
            {:else if row.item.kind === "user"}
              <div class="msg user">{row.item.text}</div>
            {:else if row.item.kind === "agent"}
              <div class="msg agent"><RichText text={row.item.text} /></div>
            {:else if row.item.kind === "error"}
              <div class="msg error" role="alert">
                <b>{row.item.text}</b>
                {#if row.item.detail}<p>{row.item.detail}</p>{/if}
                {#if row.item.raw}
                  <details><summary>Details</summary><code>{row.item.raw}</code></details>
                {/if}
              </div>
            {:else}
              <div class="info"><span>{row.item.text}</span></div>
            {/if}
          {/each}

          {#each core.approvals as a (a.approval_id)}
            {@const r = RISK[a.risk] ?? RISK.unknown}
            <div class="approval tone-{r.tone}" role="group" aria-label="Approval needed">
              <div class="ahead">
                <Icon name="shield" size={14} />
                <span>Allow <b>{label(a.tool)}</b>?</span>
                <span class="risk">{r.label}</span>
              </div>
              <div class="abody">
                <p class="why">{a.reason}{#if a.data_egress} · {a.data_egress}{/if}</p>
                <dl>
                  {#each argRows(a.arguments) as [k, v]}
                    <dt>{k}</dt><dd>{v}</dd>
                  {/each}
                </dl>
                <div class="actions">
                  <button class="ghost" onclick={() => respond(a, "reject")}>Reject</button>
                  <span class="grow"></span>
                  {#each [...a.scopes].reverse() as s, i}
                    <button class:primary={i === a.scopes.length - 1} onclick={() => respond(a, "approve", s)}>{SCOPE[s] ?? s}</button>
                  {/each}
                </div>
              </div>
            </div>
          {/each}

          {#if core.busy && core.approvals.length === 0}
            <div class="msg agent thinking" aria-label={core.status}>
              <span class="dots"><i></i><i></i><i></i></span><span>{core.status || "Working"}</span>
            </div>
          {/if}
        </div>

        {#if core.stopped}
          <div class="bar stopped">
            <span>Stopped. Nothing runs until you resume.</span>
            <button class="primary" onclick={() => core.request("agent.resume")}><Icon name="play" size={11} /> Resume</button>
          </div>
        {:else if core.busy}
          <div class="bar">
            {#if core.paused}
              <button class="ghost" onclick={() => core.request("task.resume")}><Icon name="play" size={11} /> Resume</button>
            {:else}
              <button class="ghost" onclick={() => core.request("task.pause")}><Icon name="pause" size={11} /> Pause</button>
            {/if}
            <button class="ghost" onclick={() => core.request("task.cancel")}><Icon name="cross" size={11} /> Cancel</button>
            <span class="grow"></span>
            <button class="danger" title="Stop everything (Ctrl+Alt+Shift+K)" onclick={() => core.request("agent.stop")}>
              <Icon name="stop" size={11} /> Stop all
            </button>
          </div>
        {/if}

        {#if !core.stopped}
          <div class="foot">
            <form class="composer" class:disabled={!ready || core.busy} onsubmit={(e) => { e.preventDefault(); send(); }}>
              <textarea
                bind:this={input}
                bind:value={text}
                rows="1"
                {placeholder}
                aria-label="Message to SPA"
                disabled={!ready || core.busy}
                onkeydown={onKey}
                oninput={autosize}
              ></textarea>
              <button class="send" aria-label="Send" disabled={!ready || core.busy || !text.trim()}>
                <Icon name="send" size={14} />
              </button>
            </form>
            <p class="keys"><kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>Esc</kbd> hide</p>
          </div>
        {/if}
      </section>
      <span class="tail" aria-hidden="true"></span>
    </div>
  {/if}

  <div class="stage" class:asleep={inBed} class:walking={phase === "walk"}>
    {#if menu}
      <div class="menu" role="menu">
        <button role="menuitem" onclick={() => { menu = false; toggleChat(); }}><Icon name="chat" size={12} />{open ? "Hide chat" : "Open chat"}</button>
        <button role="menuitem" onclick={() => { menu = false; sleep(); }} disabled={core.busy || core.approvals.length > 0}><Icon name="moon" size={12} />Sleep now</button>
        <button role="menuitem" onclick={() => { menu = false; invoke("open_settings"); }}><Icon name="gear" size={12} />Settings</button>
        <button role="menuitem" class="bad" onclick={() => { menu = false; open ? (confirmQuit = true) : invoke("quit_app"); }}><Icon name="close" size={12} />Quit SPA</button>
      </div>
    {/if}
    {#if said}
      {#key said.id}
        <div class="say" role="status">{said.text}</div>
      {/key}
    {/if}
    {#if showPeek}
      <button
        class="peek"
        class:alert={core.approvals.length > 0}
        class:news={unread > 0}
        title={core.approvals.length ? "SPA needs your approval" : "Open chat"}
        aria-label={core.approvals.length ? "SPA needs your approval. Open chat." : unread ? `Open chat, ${unread} new` : "Open chat"}
        onclick={() => openChat()}
      >
        {#if core.approvals.length}<Icon name="shield" size={14} />
        {:else}<span class="pdots" aria-hidden="true"><i></i><i></i><i></i></span>{/if}
        {#if unread > 0 && !core.approvals.length}<span class="count">{unread > 9 ? "9+" : unread}</span>{/if}
      </button>
    {/if}
    <div
      class="character"
      role="button"
      tabindex="0"
      aria-label={sleeping ? "SPA is asleep. Click to wake it." : "SPA. Double-click to open or close the chat, right-click for more."}
      onpointerdown={onDown}
      onpointermove={onMove}
      onpointerup={onUp}
      onpointerenter={onEnter}
      oncontextmenu={onContext}
      onkeydown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sleeping ? wake() : toggleChat(); } }}
    >
      {#key bump}
        <div class="motion m-{reaction ?? 'none'}" class:carried={dragging}>
          <Sprite {anim} prop={sleeping ? null : core.prop} {reaction} {scale} loop={reaction === "held" && dragging} onreactionend={() => (reaction = null)} />
        </div>
      {/key}
      <span class="shadow" class:far={dragging} aria-hidden="true" style="left:{7 * scale}px; width:{34 * scale}px"></span>
    </div>
  </div>
</main>

<style>
  /* ---- frame ----------------------------------------------------------------------------- */
  main {
    height: 100vh; width: 100vw; display: flex; align-items: flex-end;
    flex-direction: row-reverse; /* chat on the right of the character */
  }
  main.chat-left { flex-direction: row; }

  .stage {
    position: relative; flex: none; width: var(--stage-w); height: var(--stage-h);
    display: flex; align-items: flex-end; justify-content: center; overflow: hidden;
  }
  .character { position: relative; cursor: grab; touch-action: none; outline: none; padding-bottom: 8px; transition: padding 300ms ease-out, opacity 700ms ease-out, filter 700ms ease-out; }
  .character:active { cursor: grabbing; }
  .character:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .motion { position: relative; z-index: 1; transform-origin: 37.5% 100%; }
  .shadow {
    position: absolute; bottom: 4px; height: 8px; background: rgba(18, 26, 44, 0.22); border-radius: 50%;
    transition: scale 200ms ease-out, opacity 200ms ease-out;
  }
  .shadow.far { scale: 0.7 1; opacity: 0.5; }

  /* Asleep in bed: the bed stands on the window's bottom edge (the taskbar in a bottom
     corner), and the whole scene dims a little. */
  .stage.asleep .character { padding-bottom: 0; opacity: 0.72; filter: saturate(0.7) brightness(0.95); }
  .stage.asleep .character:hover { opacity: 0.92; }
  .stage.asleep .shadow { opacity: 0; }
  .stage.walking .motion { animation: stroll 480ms steps(4) infinite; }
  @keyframes stroll { 0%, 100% { translate: 0 0; } 25% { translate: 0 -3px; } 50% { translate: 0 0; } 75% { translate: 0 -3px; } }

  /* Reactions move in whole art pixels (3px at x3), so they stay pixel-crisp. */
  .m-poked { animation: hop 420ms steps(6) both; }
  .m-giggle { animation: wiggle 600ms steps(6) both; }
  .m-petted { animation: bob 880ms steps(8) both; }
  .m-dizzy { animation: sway 1100ms steps(10) both; }
  .m-held.carried { animation: dangle 880ms steps(8) infinite; }
  .m-land { animation: squash 420ms steps(5) both; }
  .m-wave { animation: bob 700ms steps(6) both; }
  .m-yawn { animation: stretch 900ms steps(6) both; }
  @keyframes hop { 0%, 100% { translate: 0 0; } 30% { translate: 0 -12px; scale: 0.97 1.04; } 60% { translate: 0 -6px; } 85% { translate: 0 0; scale: 1.04 0.96; } }
  @keyframes wiggle { 0%, 100% { translate: 0 0; } 20%, 60% { translate: -3px 0; } 40%, 80% { translate: 3px 0; } }
  @keyframes bob { 0%, 100% { translate: 0 0; } 25%, 75% { translate: 0 -6px; } 50% { translate: 0 -3px; } }
  @keyframes sway { 0%, 100% { translate: 0 0; } 20% { translate: -6px 0; } 40% { translate: 3px 0; } 60% { translate: -3px 0; } 80% { translate: 6px 0; } }
  /* carried by the scruff: lifted, swinging side to side, a little stretch at each end */
  @keyframes dangle {
    0%, 100% { translate: -6px -12px; scale: 1 1.03; }
    25% { translate: 0 -15px; scale: 1 1; }
    50% { translate: 6px -12px; scale: 1 1.03; }
    75% { translate: 0 -9px; scale: 1.02 0.98; }
  }
  @keyframes squash { 0% { scale: 1.08 0.9; } 50% { scale: 0.96 1.05; } 100% { scale: 1 1; } }
  @keyframes stretch { 0% { translate: 0 0; } 40% { translate: 0 -6px; scale: 0.97 1.05; } 100% { translate: 0 0; } }

  /* Speech pop-up above the head (goodnight / good morning words). */
  .say {
    position: absolute; z-index: 5; left: var(--body-x); top: calc(var(--say-top) - 52px); translate: -50% 0;
    max-width: calc(var(--stage-w) - 12px); white-space: nowrap; padding: 5px 10px; font-size: 12px; font-weight: 800;
    color: var(--navy); background: #fff; border: 2px solid var(--navy); box-shadow: 2px 2px 0 rgba(18, 26, 44, 0.3);
    animation: say-in 260ms steps(4) both;
  }
  .say::after {
    content: ""; position: absolute; left: calc(50% - 5px); bottom: -8px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  @keyframes say-in { 0% { opacity: 0; translate: -50% 6px; scale: 0.8; } 100% { opacity: 1; translate: -50% 0; scale: 1; } }

  /* The chat badge: a small pixel speech bubble above the head. */
  .peek {
    position: absolute; z-index: 3; left: var(--body-x); top: calc(var(--head-top) - 40px); translate: -50% 0;
    min-width: 34px; height: 26px; padding: 0 8px; border: 2px solid var(--navy); background: #fff; color: var(--navy);
    display: grid; place-items: center; box-shadow: 2px 2px 0 rgba(18, 26, 44, 0.3);
    opacity: 0; transition: opacity 160ms ease-out, translate 160ms ease-out;
  }
  .peek::after {
    content: ""; position: absolute; left: calc(50% - 5px); bottom: -8px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .peek::before {
    content: ""; position: absolute; left: calc(50% - 3px); bottom: -4px; width: 6px; height: 3px; background: #fff; z-index: 1;
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .stage:hover .peek, .peek:focus-visible, .peek.news, .peek.alert { opacity: 1; }
  .peek:hover { background: var(--gold-soft); translate: -50% -2px; }
  .peek:hover::before { background: var(--gold-soft); }
  .peek.news { animation: nudge 1.6s steps(2) infinite; }
  .peek.alert { background: var(--gold); animation: nudge 1s steps(2) infinite; }
  .peek.alert::before { background: var(--gold); }
  .pdots { display: inline-flex; gap: 3px; }
  .pdots i { width: 4px; height: 4px; background: currentColor; }
  .count {
    position: absolute; top: -9px; right: -9px; min-width: 16px; height: 16px; padding: 0 3px; font-size: 10px; font-weight: 800;
    line-height: 12px; text-align: center; background: var(--dest); color: #fff; border: 2px solid #fff;
  }
  @keyframes nudge { 50% { translate: -50% -3px; } }

  .menu {
    position: absolute; z-index: 6; top: 6px; left: 8px; right: 8px; display: flex; flex-direction: column;
    background: var(--paper); border: 2px solid var(--navy); box-shadow: 3px 3px 0 rgba(18, 26, 44, 0.35); padding: 3px;
  }
  .menu button { border: 0; background: transparent; justify-content: flex-start; display: flex; gap: 8px; align-items: center; padding: 6px 8px; text-align: left; font-weight: 600; }
  .menu button:hover:not(:disabled) { background: var(--gold-soft); }
  .menu .bad { color: var(--dest); }

  /* ---- chat panel: a pixel speech bubble beside the character ------------------------------ */
  .bubble {
    position: relative; flex: none; width: var(--chat-w); height: var(--chat-h);
    padding: 6px 14px 26px 6px; filter: drop-shadow(3px 3px 0 rgba(18, 26, 44, 0.28));
    animation: pop 200ms cubic-bezier(0.16, 1, 0.3, 1) both;
  }
  main:not(.chat-left) .bubble { padding: 6px 6px 26px 14px; }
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
  }

  /* the tail points at the character's head, from the side of the bubble facing it */
  .tail {
    position: absolute; bottom: calc(var(--stage-h) - var(--head-top) - 36px); width: 10px; height: 16px; background: var(--navy);
    clip-path: polygon(0 0, 100% 50%, 0 100%);
  }
  main.chat-left .tail { right: 5px; }
  main:not(.chat-left) .tail { left: 5px; clip-path: polygon(100% 0, 0 50%, 100% 100%); }

  header {
    display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 6px 0 10px; flex: none;
    background: var(--navy); color: var(--cream);
  }
  .avatar { width: 34px; height: 34px; flex: none; overflow: hidden; background: #2c3b5e; box-shadow: inset 0 0 0 2px #3b4c74; position: relative; }
  .avatar :global(canvas) { position: absolute; left: -7px; top: -24px; }
  .who { display: flex; flex-direction: column; min-width: 0; flex: 1; line-height: 1.25; gap: 1px; }
  .who b { font-size: 14px; letter-spacing: 0.06em; display: flex; align-items: center; gap: 7px; }
  .who small { font-size: 11.5px; color: #b9b1a0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 7px; height: 7px; background: var(--gold); flex: none; }
  .dot.ready { background: #8fd18f; }
  .dot.busy { background: var(--gold); animation: blink 1s steps(2) infinite; }
  .dot.off { background: #8a826f; }
  @keyframes blink { 50% { opacity: 0.35; } }
  .tools { display: flex; gap: 2px; }
  .ic { width: 30px; height: 30px; padding: 0; display: grid; place-items: center; border: 0; background: transparent; color: var(--cream); }
  .ic:hover:not(:disabled) { background: rgba(244, 236, 216, 0.14); }
  .ic:disabled { opacity: 0.35; }

  .quit {
    display: flex; flex-direction: column; gap: 8px; padding: 10px 14px; font-size: 12.5px;
    background: #fbe9e5; border-bottom: 2px solid var(--dest); color: #6e2a1f;
  }
  .row { display: flex; gap: 8px; justify-content: flex-end; }

  .log {
    flex: 1; overflow-y: auto; padding: 16px 14px 12px; display: flex; flex-direction: column; gap: 12px;
    background-image: radial-gradient(rgba(31, 42, 68, 0.06) 1px, transparent 1px); background-size: 12px 12px;
  }
  .log > * { animation: enter 160ms ease-out both; flex: none; }
  @keyframes enter { from { opacity: 0; translate: 0 4px; } }
  .hint { margin: 0; color: var(--muted); font-size: 12.5px; }
  .notice { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; padding: 12px; background: #fff; box-shadow: inset 0 0 0 2px var(--line); font-size: 12.5px; }
  .notice p { margin: 0; color: var(--muted); }

  .welcome { margin: auto 0 4px; display: flex; flex-direction: column; gap: 4px; }
  .hello { margin: 0; font-size: 19px; font-weight: 800; color: var(--navy); }
  .sub { margin: 0 0 12px; color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .chips { display: flex; flex-direction: column; gap: 6px; align-items: stretch; }
  .chip {
    display: flex; justify-content: flex-start; align-items: center; gap: 8px; font-weight: 500; font-size: 12.5px; padding: 8px 10px;
    border: 2px solid var(--line); background: #fff; text-align: left; color: var(--ink);
  }
  .chip :global(svg) { color: var(--gold); }
  .chip:hover { border-color: var(--navy); background: var(--gold-soft); }

  /* messages: pixel-cornered cards */
  .msg {
    --c: 3px;
    font-size: 13px; line-height: 1.55; max-width: 88%; overflow-wrap: anywhere; padding: 9px 12px;
    clip-path: polygon(0 var(--c), var(--c) var(--c), var(--c) 0, calc(100% - var(--c)) 0, calc(100% - var(--c)) var(--c), 100% var(--c),
      100% calc(100% - var(--c)), calc(100% - var(--c)) calc(100% - var(--c)), calc(100% - var(--c)) 100%, var(--c) 100%,
      var(--c) calc(100% - var(--c)), 0 calc(100% - var(--c)));
  }
  .msg.user { align-self: flex-end; background: var(--navy); color: var(--cream); white-space: pre-wrap; }
  .msg.agent { align-self: flex-start; background: #fff; color: var(--ink); box-shadow: inset 0 0 0 2px var(--line); }
  .msg.error { align-self: stretch; max-width: none; background: #fbe9e5; box-shadow: inset 4px 0 0 var(--dest); padding-left: 14px; color: #6e2a1f; }
  .msg.error b { display: block; font-size: 13px; }
  .msg.error p { margin: 3px 0 0; font-size: 12.5px; }
  .thinking { display: inline-flex; gap: 8px; align-items: center; font-size: 12px; color: var(--muted); }
  details { margin-top: 6px; font-size: 11.5px; }
  summary { cursor: pointer; color: var(--dest); font-weight: 600; width: max-content; }
  details code { display: block; margin-top: 4px; padding: 6px 8px; background: rgba(255, 255, 255, 0.6); white-space: pre-wrap; word-break: break-all; font-size: 11px; max-height: 120px; overflow: auto; }
  .info { align-self: stretch; display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: var(--muted); }
  .info::before, .info::after { content: ""; flex: 1; height: 2px; background: var(--line); opacity: 0.6; }

  /* tool steps: a small timeline */
  .steps { list-style: none; margin: 0; padding: 2px 0 2px 2px; display: flex; flex-direction: column; gap: 6px; position: relative; align-self: stretch; }
  .steps::before { content: ""; position: absolute; left: 9px; top: 10px; bottom: 10px; width: 2px; background: var(--line); }
  .step { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); min-width: 0; position: relative; }
  .mark {
    display: grid; place-items: center; width: 16px; height: 16px; flex: none; background: var(--paper);
    box-shadow: inset 0 0 0 2px var(--line); color: var(--muted);
  }
  .step.ok .mark { color: #fff; background: var(--ok); box-shadow: none; }
  .step.failed .mark { color: #fff; background: var(--dest); box-shadow: none; }
  .step.running .mark { color: var(--navy); box-shadow: inset 0 0 0 2px var(--navy); }
  .step.running .dots { gap: 1px; }
  .step.running .dots i { width: 2px; height: 2px; }
  .step.failed { color: #6e2a1f; }
  .name { font-weight: 700; color: var(--ink); flex: none; }
  .name::first-letter { text-transform: uppercase; }
  .arg { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; padding: 1px 6px; background: rgba(31, 42, 68, 0.06); }

  .dots { display: inline-flex; gap: 3px; }
  .dots i { width: 4px; height: 4px; background: currentColor; animation: dot 900ms steps(2) infinite; }
  .dots i:nth-child(2) { animation-delay: 150ms; }
  .dots i:nth-child(3) { animation-delay: 300ms; }
  @keyframes dot { 50% { opacity: 0.2; } }

  .approval { background: #fff; border: 2px solid var(--navy); box-shadow: 3px 3px 0 var(--line); }
  .ahead { display: flex; align-items: center; gap: 8px; padding: 8px 10px; color: #fff; background: var(--unk); font-size: 13px; }
  .tone-ok .ahead { background: var(--ok); }
  .tone-rev .ahead { background: var(--rev); }
  .tone-sens .ahead { background: var(--sens); }
  .tone-dest .ahead { background: var(--dest); }
  .risk { margin-left: auto; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; background: rgba(0, 0, 0, 0.18); padding: 2px 6px; white-space: nowrap; }
  .abody { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 8px; }
  .why { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.45; overflow-wrap: anywhere; }
  dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 4px 10px; font-size: 12px; padding: 8px 10px; background: var(--paper); }
  dt { color: var(--muted); text-transform: capitalize; }
  dd { margin: 0; font-family: "Cascadia Mono", Consolas, monospace; font-size: 11.5px; overflow-wrap: anywhere; color: var(--ink); }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 2px; }
  .grow { flex: 1; }

  .bar { display: flex; gap: 6px; align-items: center; padding: 8px 12px; border-top: 2px solid var(--line); background: var(--cream); flex: none; }
  .bar.stopped { background: #fbe9e5; border-top-color: var(--dest); font-size: 12.5px; color: #6e2a1f; justify-content: space-between; }
  .bar button { display: inline-flex; gap: 6px; align-items: center; }

  .foot { flex: none; padding: 10px 12px 8px; border-top: 2px solid var(--cream); background: var(--paper); }
  .composer { display: flex; align-items: flex-end; border: 2px solid var(--navy); background: #fff; }
  .composer.disabled { border-color: var(--line); }
  .composer:focus-within { box-shadow: 3px 3px 0 var(--gold-soft); }
  textarea {
    flex: 1; resize: none; border: 0; background: transparent; padding: 10px; font-size: 13px;
    line-height: 1.4; max-height: 120px; outline: none;
  }
  textarea:focus { outline: none; }
  .send { width: 36px; height: 36px; padding: 0; display: grid; place-items: center; border: 0; background: var(--navy); color: var(--cream); margin: 2px; flex: none; }
  .send:hover:not(:disabled) { background: #2c3b5e; }
  .send:disabled { background: var(--line); color: #fff; opacity: 1; }
  .keys { margin: 6px 2px 0; font-size: 10.5px; color: #9a927f; display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
  .keys kbd { font: inherit; font-weight: 700; color: var(--muted); padding: 0 4px; background: var(--cream); }

  button.ghost { background: transparent; border-color: var(--line); }
  button.ghost:hover:not(:disabled) { border-color: var(--navy); background: var(--gold-soft); }
  button.danger { background: var(--dest); border-color: var(--dest); color: #fff; }
  button.danger:hover:not(:disabled) { background: #8c3123; }

  @media (prefers-reduced-motion: reduce) {
    .motion, .bubble, .dot.busy, .dots i, .peek, .say, .log > *, .stage.walking .motion { animation: none !important; }
    .character { transition: none; }
  }
</style>
