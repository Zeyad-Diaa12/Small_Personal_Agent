<script lang="ts">
  // Settings › Shortcuts (ADR-0062): the keys for every SPA action in one place. Each change
  // saves at once. Global keys follow register-before-release: stage the new key next to the
  // old one, save, then commit (or abort), so a key that fails never leaves the action without
  // its old keys. Stop everything always keeps keys.
  import { listen } from "@tauri-apps/api/event";
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import {
    ACTION_MAP,
    ACTIONS,
    DEFAULT_SHORTCUTS,
    GLOBAL_ACTIONS,
    displayCombo,
    refusalText,
    shortcutAbort,
    shortcutCheck,
    shortcutCommit,
    shortcutProbe,
    shortcutRecording,
    shortcutStage,
    shortcutStageAll,
    shortcutStatus,
    shortcuts,
    type ActionId,
    type GlobalAction,
    type PressedPayload,
    type Recorded,
    type SendWith,
    type ShortcutError,
  } from "../../../platform/shortcuts.svelte";
  import KeyRecorder from "../controls/KeyRecorder.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();

  type RowMsg =
    | { kind: "error"; text: string }
    | { kind: "ok"; text: string }
    | { kind: "spa"; other: ActionId; combo: string }
    | { kind: "taken"; combo: string; suggestions: string[]; oldWorks: boolean; probing?: boolean }
    | { kind: "stall" };

  const isGlobal = (id: ActionId): id is GlobalAction => id === "summon" || id === "stop_all";
  const GROUPS: { title: string; ids: ActionId[] }[] = [
    { title: "Anywhere on your PC", ids: ["summon", "stop_all"] },
    { title: "Inside SPA", ids: ["search_settings", "close_panel", "complete_command"] },
  ];

  let recordingId = $state<ActionId | null>(null);
  let busy = $state<ActionId | "all" | null>(null);
  let msgs = $state<Partial<Record<ActionId, RowMsg>>>({});
  let saved = $state<Partial<Record<ActionId | "send_with", boolean>>>({});
  const savedTimers: Record<string, ReturnType<typeof setTimeout>> = {};
  /** Probes already run for a broken key, so a page visit runs each once. */
  const probed = new Set<string>();

  const offline = $derived(!core.connected);
  const sendWith = $derived<SendWith>(shortcuts.map.send_with);
  const broken = $derived(shortcuts.broken);

  const banner = $derived.by(() => {
    if (!broken.length) return "";
    if (broken.length > 1) return `${broken.length} shortcuts aren't working. Pick new keys below.`;
    const b = broken[0];
    const savedKeys = displayCombo(shortcuts.value(b.action));
    if (b.state === "temporary") {
      return `Stop everything is using ${displayCombo(b.combo)} for now, because another app is using ${savedKeys}.`;
    }
    return `${ACTION_MAP[b.action].label} isn't working. Another app is using ${savedKeys}.`;
  });

  function flashSaved(id: ActionId | "send_with"): void {
    saved[id] = true;
    clearTimeout(savedTimers[id]);
    savedTimers[id] = setTimeout(() => (saved[id] = false), 1500);
  }

  function setMsg(id: ActionId, m: RowMsg | null): void {
    if (m) msgs[id] = m;
    else delete msgs[id];
  }

  async function refreshStatus(): Promise<void> {
    try {
      shortcuts.setStatus(await shortcutStatus());
    } catch {
      /* outside the app: no live state */
    }
  }

  // ---- recording --------------------------------------------------------------------------

  function startRecording(id: ActionId): void {
    if (offline || busy) return;
    recordingId = id;
    // Old words on other rows go; a key another app holds stays until it is fixed.
    for (const other of Object.keys(msgs) as ActionId[]) {
      if (msgs[other]?.kind !== "taken") setMsg(other, null);
    }
    setMsg(id, null);
    void shortcutRecording(true);
  }

  function stopRecording(): void {
    if (recordingId === null) return;
    recordingId = null;
    void shortcutRecording(false);
  }

  function cancel(id: ActionId): void {
    if (recordingId !== id) return;
    stopRecording();
    if (msgs[id]?.kind === "stall") setMsg(id, null);
  }

  function recorded(id: ActionId, r: Recorded): void {
    stopRecording();
    if (r.kind === "refused") {
      setMsg(id, { kind: "error", text: refusalText(r.rule, r.combo, { char: r.char }) });
      return;
    }
    void apply(id, r.combo);
  }

  function clearKeys(id: ActionId): void {
    if (!ACTION_MAP[id].canTurnOff) {
      setMsg(id, { kind: "error", text: refusalText("R10", "", { current: shortcuts.value(id) }) });
      return; // keeps recording
    }
    stopRecording();
    void apply(id, "");
  }

  // ---- saving -----------------------------------------------------------------------------

  /** Stage each global change, save all of them in one patch, then commit or abort. */
  async function save(
    changes: Partial<Record<ActionId, string>>,
  ): Promise<{ ok: true } | { ok: false; action?: GlobalAction; error?: ShortcutError }> {
    const staged: GlobalAction[] = [];
    for (const id of Object.keys(changes) as ActionId[]) {
      if (!isGlobal(id)) continue;
      try {
        await shortcutStage(id, changes[id] || null);
        staged.push(id);
      } catch (e) {
        if (staged.length) await shortcutAbort(staged).catch(() => {});
        return { ok: false, action: id, error: e as ShortcutError };
      }
    }
    const ok = await store.patch({ companion: { shortcuts: changes } }, "Shortcut saved");
    if (staged.length) {
      if (ok) await shortcutCommit(staged).catch(() => {});
      else await shortcutAbort(staged).catch(() => {});
      await refreshStatus();
    }
    return ok ? { ok: true } : { ok: false };
  }

  async function showTaken(id: GlobalAction, err: ShortcutError, oldWorks: boolean): Promise<void> {
    const combo = err.combo;
    if (err.code === "refused") {
      setMsg(id, { kind: "error", text: `Windows didn't accept ${displayCombo(combo)}. Pick different keys.` });
      return;
    }
    setMsg(id, { kind: "taken", combo, suggestions: [], oldWorks, probing: true });
    const suggestions = await shortcutProbe(id, combo);
    const now = msgs[id];
    if (now?.kind === "taken" && now.combo === combo) setMsg(id, { kind: "taken", combo, suggestions, oldWorks });
  }

  function showFailure(id: ActionId, err: ShortcutError | undefined, oldWorks: boolean): void {
    if (!err) {
      setMsg(id, { kind: "error", text: "Couldn't save the shortcut. Your old keys still work." });
    } else if (err.code === "invalid") {
      const text = err.message
        ?? (err.rule && /^R([1-9]|10)$/.test(err.rule) ? refusalText(err.rule, err.combo, { current: shortcuts.value(id) }) : null)
        ?? "Those keys can't be used here. Pick different keys.";
      setMsg(id, { kind: "error", text });
    } else if (err.code === "in_use_by_spa") {
      const other = shortcuts.owner(err.combo, id);
      if (other) setMsg(id, { kind: "spa", other, combo: err.combo });
      else setMsg(id, { kind: "error", text: "Couldn't save the shortcut. Your old keys still work." });
    } else if (isGlobal(id)) {
      void showTaken(id, err, oldWorks);
    } else {
      setMsg(id, { kind: "error", text: "Couldn't save the shortcut. Your old keys still work." });
    }
  }

  /** The one path every new key takes: check, SPA conflicts, stage, save, commit. */
  async function apply(id: ActionId, wanted: string): Promise<void> {
    const current = shortcuts.value(id);
    const oldWorks = !isGlobal(id) || shortcuts.status[id]?.state === "working";
    if (wanted === current && (!isGlobal(id) || oldWorks)) {
      setMsg(id, null);
      return;
    }
    busy = id;
    try {
      let combo = wanted;
      if (combo) {
        try {
          combo = await shortcutCheck(id, combo);
        } catch (e) {
          showFailure(id, e as ShortcutError, oldWorks);
          return;
        }
        const other = shortcuts.owner(combo, id);
        if (other) {
          setMsg(id, { kind: "spa", other, combo });
          return;
        }
      }
      const res = await save({ [id]: combo });
      if (!res.ok) {
        showFailure(id, res.error, oldWorks);
        return;
      }
      flashSaved(id);
      setMsg(id, combo ? null : { kind: "ok", text: `${ACTION_MAP[id].label} is off.` });
    } finally {
      busy = null;
    }
  }

  /** "Use here instead": this row takes the keys, the other action becomes not set. */
  async function moveHere(id: ActionId, other: ActionId, combo: string): Promise<void> {
    busy = id;
    try {
      const res = await save({ [id]: combo, [other]: "" });
      if (!res.ok) {
        showFailure(id, res.action === other ? undefined : res.error, true);
        return;
      }
      flashSaved(id);
      const name = ACTION_MAP[other].label;
      setMsg(id, { kind: "ok", text: `Moved from ${name}. ${name} is now not set.` });
      setMsg(other, null);
    } finally {
      busy = null;
    }
  }

  function reset(id: ActionId): void {
    stopRecording();
    void apply(id, DEFAULT_SHORTCUTS[id]);
  }

  async function resetAll(): Promise<void> {
    shortcuts.confirmResetAll = false;
    shortcuts.pageMessage = "";
    stopRecording();
    busy = "all";
    try {
      const globalDefaults: Partial<Record<GlobalAction, string>> = {};
      for (const g of GLOBAL_ACTIONS) {
        if (!shortcuts.isDefault(g)) globalDefaults[g] = DEFAULT_SHORTCUTS[g];
      }
      let results: Partial<Record<GlobalAction, ShortcutError | null>> = {};
      if (Object.keys(globalDefaults).length) {
        try {
          results = await shortcutStageAll(globalDefaults);
        } catch {
          shortcuts.pageMessage = "Couldn't save the shortcut. Your old keys still work.";
          return;
        }
      }
      const failed = (Object.keys(globalDefaults) as GlobalAction[]).filter((g) => results[g]);
      const stagedOk = (Object.keys(globalDefaults) as GlobalAction[]).filter((g) => !results[g]);
      const changes: Record<string, string> = { send_with: DEFAULT_SHORTCUTS.send_with };
      for (const a of ACTIONS) {
        if (!failed.includes(a.id as GlobalAction)) changes[a.id] = DEFAULT_SHORTCUTS[a.id];
      }
      const ok = await store.patch({ companion: { shortcuts: changes } }, "Shortcut saved");
      if (stagedOk.length) {
        if (ok) await shortcutCommit(stagedOk).catch(() => {});
        else await shortcutAbort(stagedOk).catch(() => {});
      }
      if (failed.length) await shortcutAbort(failed).catch(() => {});
      await refreshStatus();
      if (!ok) {
        shortcuts.pageMessage = "Couldn't save the shortcut. Your old keys still work.";
        return;
      }
      msgs = {};
      for (const g of failed) void showTaken(g, results[g]!, true);
      shortcuts.pageMessage = failed.length
        ? `${failed.length} ${failed.length === 1 ? "shortcut" : "shortcuts"} couldn't go back to their default. See the rows marked Not working.`
        : "Shortcuts reset.";
    } finally {
      busy = null;
    }
  }

  async function setSendWith(v: SendWith): Promise<void> {
    if (v === sendWith) return;
    if (await store.patch({ companion: { shortcuts: { send_with: v } } }, "Shortcut saved")) flashSaved("send_with");
  }

  // ---- live state -------------------------------------------------------------------------

  // A broken global key shows the conflict state with free keys, once per visit.
  $effect(() => {
    for (const b of broken) {
      const key = `${b.action}:${shortcuts.value(b.action)}`;
      if (probed.has(key) || msgs[b.action]) continue;
      probed.add(key);
      void showTaken(b.action, { code: b.code ?? "taken", combo: shortcuts.value(b.action) }, b.state === "temporary");
    }
  });

  onMount(() => {
    void refreshStatus();
    let off: (() => void) | null = null;
    let gone = false;
    try {
      // While recording, Rust reports presses of SPA's own global keys instead of acting on them.
      void listen<PressedPayload>("shortcut-pressed", (ev) => {
        const id = recordingId;
        if (!id || !ev.payload) return;
        stopRecording();
        if (ev.payload.action === id) {
          setMsg(id, null);
          return;
        }
        setMsg(id, { kind: "spa", other: ev.payload.action, combo: ev.payload.combo });
      }, { target: "settings" })
        .then((f) => (gone ? f() : (off = f)))
        .catch(() => {});
    } catch {
      /* outside the app */
    }
    return () => {
      gone = true;
      off?.();
      stopRecording();
      for (const t of Object.values(savedTimers)) clearTimeout(t);
    };
  });

  const hintId = (id: string) => `sc-msg-${id}`;
</script>

{#if shortcuts.confirmResetAll}
  <div class="confirm" role="group" aria-label="Reset all shortcuts">
    <span>Put every shortcut back to its default?</span>
    <button type="button" class="primary" disabled={offline || busy !== null} onclick={resetAll}>Reset all</button>
    <button type="button" class="ghost" onclick={() => (shortcuts.confirmResetAll = false)}>Cancel</button>
  </div>
{/if}
{#if shortcuts.pageMessage}
  <p class="page-msg" role="status">{shortcuts.pageMessage}</p>
{/if}

{#if banner}
  <div class="callout warn" role="status">
    <span class="glyph" aria-hidden="true">!</span>
    <span>{banner}</span>
  </div>
{/if}

{#each GROUPS as group (group.title)}
  <h2 class="group">{group.title}</h2>
  <section class="panel flush sc-card">
    {#each group.ids as id (id)}
      {@const a = ACTION_MAP[id]}
      {@const msg = msgs[id]}
      {@const st = isGlobal(id) ? shortcuts.status[id] : undefined}
      {@const rec = recordingId === id}
      {@const bad = msg?.kind === "error" || msg?.kind === "taken" || msg?.kind === "spa" || st?.state === "not_working" || st?.state === "none"}
      <div class="srow" class:bad data-anchor={id}>
        <div class="lbl">
          <b>
            {a.label}
            {#if id === "stop_all"}<span class="chip">Always on</span>{/if}
            {#if st?.state === "not_working" || st?.state === "none"}<span class="chip bad">Not working</span>{/if}
            {#if st?.state === "temporary"}<span class="chip warn">Temporary</span>{/if}
          </b>
          <small>{a.help}</small>
        </div>
        <div class="cap-cell">
          <span class="tick" aria-live="polite">{saved[id] ? "Saved" : ""}</span>
          <KeyRecorder
            label={a.label}
            value={shortcuts.value(id)}
            recording={rec}
            disabled={offline || (busy !== null && busy !== id) || busy === id}
            describedby={msg || rec ? hintId(id) : undefined}
            onstart={() => startRecording(id)}
            oncancel={() => cancel(id)}
            onrecorded={(r) => recorded(id, r)}
            onclear={() => clearKeys(id)}
            onstall={() => setMsg(id, { kind: "stall" })}
          />
        </div>
        <div class="reset-cell">
          {#if !shortcuts.isDefault(id)}
            <button
              type="button"
              class="textbtn"
              title={`Back to ${displayCombo(a.default)}`}
              disabled={offline || busy !== null}
              onclick={() => reset(id)}>Reset</button>
          {/if}
        </div>
        {#if rec || msg}
          <div class="msg" id={hintId(id)} role={msg?.kind === "error" || msg?.kind === "spa" || msg?.kind === "taken" ? "alert" : undefined}>
            {#if msg?.kind === "stall"}
              <p>Nothing arrived. Another app may be using those keys. Try different keys.</p>
            {:else if msg?.kind === "error"}
              <p class="err">{msg.text}</p>
            {:else if msg?.kind === "ok"}
              <p class="ok">{msg.text}</p>
            {:else if msg?.kind === "spa"}
              {#if msg.other === "stop_all"}
                <p class="err">Already used by Stop everything. Pick different keys.</p>
              {:else}
                <p class="err">
                  Already used by {ACTION_MAP[msg.other].label}.
                  <button type="button" class="ghost sm" disabled={offline || busy !== null} onclick={() => moveHere(id, msg.other, msg.combo)}>Use here instead</button>
                </p>
              {/if}
            {:else if msg?.kind === "taken"}
              {#if msg.probing}
                <p class="err">Another app is using {displayCombo(msg.combo)}.</p>
              {:else if msg.suggestions.length}
                <p class="err">Another app is using {displayCombo(msg.combo)}. These are free on this PC:</p>
                <div class="suggest">
                  {#each msg.suggestions as s (s)}
                    <button type="button" class="keycap ghost-cap" disabled={offline || busy !== null} onclick={() => apply(id, s)}>{displayCombo(s)}</button>
                  {/each}
                  <span>or press different keys.</span>
                </div>
              {:else}
                <p class="err">Another app is using {displayCombo(msg.combo)}. Press different keys.</p>
              {/if}
              {#if msg.oldWorks && !msg.probing}<p>Your old keys still work.</p>{/if}
            {/if}
            {#if rec && msg?.kind !== "stall"}
              <p class="hint">{a.canTurnOff ? "Press the new keys · Esc to cancel · Backspace to turn off" : "Press the new keys · Esc to cancel"}</p>
              {#if a.default === "Esc" || a.default === "Tab"}
                <p class="hint">Esc and Tab can't be recorded. Use Reset to get {a.default} back.</p>
              {/if}
            {/if}
          </div>
        {/if}
      </div>
    {/each}
    {#if group.ids.includes("search_settings")}
      <div class="srow" data-anchor="send_with">
        <div class="lbl">
          <b>Send a message</b>
          <small>The other key adds a new line.</small>
        </div>
        <div class="cap-cell wide">
          <span class="tick" aria-live="polite">{saved.send_with ? "Saved" : ""}</span>
          <div class="seg" role="radiogroup" aria-label="Send a message">
            {#each [["enter", "Enter sends"], ["ctrl_enter", "Ctrl+Enter sends"]] as [v, text] (v)}
              <button
                type="button"
                role="radio"
                aria-checked={sendWith === v}
                class:on={sendWith === v}
                disabled={offline}
                data-focus={sendWith === v ? "" : undefined}
                onclick={() => setSendWith(v as SendWith)}>{text}</button>
            {/each}
          </div>
        </div>
      </div>
    {/if}
  </section>
{/each}

<details class="more">
  <summary>Keys that always work the same</summary>
  <p class="why">These follow how Windows and keyboard users expect every app to behave.</p>
  <ul class="fixed">
    <li><kbd>Esc</kbd><span>Clears the search box in Settings</span></li>
    <li><kbd>Enter</kbd><span>Opens the first search result</span></li>
    <li><span class="k"><kbd>Shift+Enter</kbd> or <kbd>Enter</kbd></span><span>Adds a line in the chat box, depending on how you send</span></li>
    <li><span class="k"><kbd>Tab</kbd> and arrow keys</span><span>Move between controls</span></li>
    <li><span class="k"><kbd>Ctrl+C</kbd>, <kbd>Ctrl+V</kbd>, <kbd>Ctrl+Z</kbd> and other editing keys</span><span>Work as in any app</span></li>
  </ul>
</details>

<details class="more">
  <summary>Mouse and the character</summary>
  <ul class="fixed">
    <li><kbd>Click</kbd><span>a surprise each time: a poke, a giggle, a jump, a laugh, a cheer or hearts</span></li>
    <li><kbd>Double-click</kbd><span>opens or closes the chat</span></li>
    <li><kbd>Three quick clicks</kbd><span>a pat on the head</span></li>
    <li><kbd>Lots of clicks</kbd><span>makes it dizzy</span></li>
    <li><kbd>Drag</kbd><span>picks it up: some days it flails, some days it enjoys the ride. The chat follows to the side facing the middle of the screen</span></li>
    <li><kbd>Right-click</kbd><span>menu: chat, sleep, watches, settings, quit</span></li>
  </ul>
  <p class="why">These only answer your mouse. What the character does on its own always shows what the agent is really doing.</p>
</details>

<style>
  h2.group { margin: 8px 0 -6px; font-size: 15px; font-weight: 700; line-height: 1.3; color: var(--navy); }
  h2.group:first-of-type { margin-top: 0; }
  .sc-card { box-shadow: var(--shadow-card); }
  .srow {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto 56px;
    gap: 8px 12px;
    align-items: center;
    min-height: 52px;
    padding: 12px 16px;
    border-top: 2px solid var(--cream);
    transition: outline-color 300ms ease-out;
  }
  .srow:first-child { border-top: 0; }
  .srow.bad { box-shadow: inset 3px 0 0 var(--dest); }
  .lbl b { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; font-size: 13.5px; font-weight: 650; line-height: 1.35; }
  .lbl small { font-size: 12.5px; line-height: 1.5; max-width: 60ch; }
  .cap-cell { display: flex; align-items: center; justify-content: flex-end; gap: 8px; }
  .cap-cell.wide { grid-column: 2 / 4; }
  .tick { min-width: 38px; text-align: right; font-size: 11px; font-weight: 700; color: var(--ok-ink); }
  .reset-cell { display: flex; justify-content: flex-start; }
  .msg { grid-column: 1 / -1; display: grid; gap: 6px; font-size: 12.5px; line-height: 1.5; color: var(--muted); }
  .msg p { margin: 0; display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; }
  .msg .err { color: var(--dest-ink); }
  .msg .ok { color: var(--ok-ink); }
  .msg .hint { color: var(--warn-ink); font-weight: 600; }
  .suggest { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .suggest span { color: var(--muted); }
  .sm { min-height: 28px !important; padding: 3px 9px; font-size: 11.5px; }
  .confirm {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px;
    padding: 10px 14px; border: 2px solid var(--line-strong); background: var(--surface-raised);
    font-size: 13px; font-weight: 650; color: var(--ink);
  }
  .confirm span { flex: 1 1 200px; }
  .page-msg { margin: 0; font-size: 12.5px; color: var(--ink); }
  .more { border: 2px solid var(--line); background: var(--surface); }
  .more summary {
    cursor: pointer; padding: 12px 16px; font-size: 13.5px; font-weight: 650; color: var(--navy);
    list-style-position: inside;
  }
  .more summary:hover { background: var(--cream); }
  .more[open] summary { border-bottom: 2px solid var(--cream); }
  .why { margin: 10px 16px; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
  .fixed { list-style: none; margin: 0; padding: 0 16px 6px; }
  .fixed li {
    display: grid; grid-template-columns: minmax(120px, 200px) minmax(0, 1fr); gap: 12px; align-items: baseline;
    padding: 8px 0; border-top: 2px solid var(--cream); font-size: 12.5px; line-height: 1.5;
  }
  .fixed li:first-child { border-top: 0; }
  .fixed li > kbd { justify-self: start; }
  .fixed .k { color: var(--muted); }
  @container page (max-width: 440px) {
    .srow { grid-template-columns: auto auto minmax(0, 1fr); }
    .srow .lbl { grid-column: 1 / -1; }
    .cap-cell { justify-content: flex-start; }
    .cap-cell .tick { order: 2; min-width: 0; text-align: left; }
    .cap-cell.wide { grid-column: 1 / -1; }
    .fixed li { grid-template-columns: minmax(0, 1fr); gap: 2px; }
  }
  @media (prefers-reduced-motion: reduce) {
    .srow { transition: none; }
  }
</style>
