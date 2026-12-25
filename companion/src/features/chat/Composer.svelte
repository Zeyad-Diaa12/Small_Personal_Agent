<script lang="ts">
  // The message box. Enter sends and Shift+Enter adds a line, or Ctrl+Enter sends and Enter adds
  // a line, as the user chose in Settings › Shortcuts (ADR-0062); it grows up to 120px. Typing "/"
  // suggests the skills that are turned on (ADR-0032); the Complete key (Tab) or a click picks one. Images and
  // files attach with the paper clip, Ctrl+V or a drop on the chat (ADR-0049).
  // Supports sending while the local model is in RAM-saving standby (ADR-0058) and triggers
  // speculative `core.warmModel()` on focus/first keystroke.
  import { onDestroy, onMount, tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { SelectionAttachment } from "../../core/types";
  import { matchesCombo, shortcutLabel, shortcuts } from "../../platform/shortcuts.svelte";
  import { pickAttachments, readImage } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import SelectionChip from "../hud/SelectionChip.svelte";
  import { MODE_TEXT } from "../settings/format";
  import { MAX_FILES, MAX_IMAGES, baseName, fileDraft, isImageFile, release, shrinkImage, toWire, type Draft } from "./attachments";

  let text = $state("");
  let drafts = $state<Draft[]>([]);
  let reading = $state(0); // images still being shrunk
  let notice = $state("");
  // Files are being dragged over the chat (the companion window watches drops, ADR-0049).
  let {
    dropping = false,
    selection = $bindable<SelectionAttachment | null>(null),
  }: {
    dropping?: boolean;
    selection?: SelectionAttachment | null;
  } = $props();
  let sees: boolean | null = null; // whether the model in use can see images; asked when needed
  let warmedForStandby = false;

  const ctrlSends = $derived(shortcuts.map.send_with === "ctrl_enter");
  const completeKeys = $derived(shortcutLabel("complete_command"));

  const NO_VISION = "This model can't see images. Turn on “Let SPA see screenshots” in Settings › Model.";

  $effect(() => {
    if (core.model.state !== "standby") warmedForStandby = false;
  });

  function maybeWarm(): void {
    if (core.connected && core.model.state === "standby" && !warmedForStandby) {
      warmedForStandby = true;
      void core.warmModel().catch(() => {});
    }
  }

  async function canSee(): Promise<boolean> {
    if (sees === null) sees = await core.request("model.vision").then((v: any) => v?.ready === true, () => false);
    return sees;
  }

  const count = (kind: Draft["kind"]) => drafts.filter((d) => d.kind === kind).length;

  async function addImage(blob: Blob, name: string): Promise<void> {
    if (count("image") + reading >= MAX_IMAGES) { notice = `Attach at most ${MAX_IMAGES} images to one message.`; return; }
    reading++;
    try {
      drafts = [...drafts, await shrinkImage(blob, name)];
    } catch (e) {
      notice = (e as Error).message;
    } finally {
      reading--;
    }
  }

  function addFile(path: string): void {
    if (count("file") >= MAX_FILES) { notice = `Attach at most ${MAX_FILES} files to one message.`; return; }
    if (!drafts.some((d) => d.path === path)) drafts = [...drafts, fileDraft(path)];
  }

  /** Picked or dropped paths: images go as pictures when the model can see, else as files. */
  async function addPaths(paths: string[]): Promise<void> {
    notice = "";
    for (const path of paths) {
      if (isImageFile(path) && (await canSee())) {
        try {
          await addImage(new Blob([await readImage(path)]), baseName(path));
        } catch (e) {
          notice = String((e as Error).message ?? e);
        }
      } else addFile(path);
    }
    input?.focus();
  }

  async function pick(): Promise<void> {
    try {
      await addPaths(await pickAttachments());
    } catch (e) {
      notice = `Could not open the file picker: ${String((e as Error).message ?? e)}`;
    }
  }

  async function onPaste(e: ClipboardEvent): Promise<void> {
    const files = [...(e.clipboardData?.files ?? [])];
    if (!files.length) return; // plain text pastes as usual
    e.preventDefault();
    notice = "";
    const images = files.filter((f) => f.type.startsWith("image/"));
    if (images.length < files.length) notice = "To attach a file, use the paper clip or drop it on the chat.";
    if (!images.length) return;
    if (!(await canSee())) { notice = NO_VISION; return; }
    for (const f of images) await addImage(f, f.name && f.name !== "image.png" ? f.name : "Pasted image");
  }

  function remove(d: Draft): void {
    release(d);
    drafts = drafts.filter((x) => x.id !== d.id);
    notice = "";
    input?.focus();
  }

  /** Files dropped on the window (the companion window routes them here) or picked. */
  export function attach(paths: string[]): Promise<void> {
    return addPaths(paths);
  }

  onMount(() => core.onEvent((m) => { if (m === "settings.changed" || m === "model.status") sees = null; }));
  onDestroy(() => drafts.forEach(release));
  let input: HTMLTextAreaElement | undefined = $state();
  let modeOpen = $state(false);
  let skills = $state<{ name: string; description: string }[]>([]);
  let skillsLoaded = false;

  async function loadSkills(): Promise<void> {
    skillsLoaded = true;
    try {
      const got = (await core.request("skills.list")).skills as any[];
      skills = got.filter((k) => k.enabled).map((k) => ({ name: k.name, description: k.description }));
    } catch {
      skills = [];
    }
  }
  onMount(() => core.onEvent((m) => { if (m === "skills.changed" || m === "settings.changed") skillsLoaded = false; }));

  // "/" and the start of a name, nothing after it yet.
  const slash = $derived(/^\/([a-z0-9-]*)$/.exec(text));
  const matches = $derived(slash ? skills.filter((k) => k.name.startsWith(slash[1])).slice(0, 6) : []);
  $effect(() => {
    if (slash && !skillsLoaded && core.connected) loadSkills();
  });

  function pickSkill(name: string) {
    text = `/${name} `;
    input?.focus();
  }

  async function pickMode(mode: "manual" | "auto") {
    modeOpen = false;
    if (mode === core.approvalMode) return;
    try {
      await core.setApprovalMode(mode);
    } catch (err) {
      core.add({ kind: "error", text: "Could not change approvals", detail: String(err) });
    }
  }

  // Allow typing and clicking Send when model is in "standby" or "warming" (ADR-0058).
  // Only disable when disconnected, stopped, missing, error, or measuring speed.
  const usable = $derived(
    core.connected &&
      !core.stopped &&
      !["missing", "error", "measuring", "unknown"].includes(core.model.state),
  );
  const placeholder = $derived(
    core.stopped ? "Stopped"
    : core.busy ? "Working on it…"
    : core.model.state === "standby" ? "Ask SPA anything (wakes model)"
    : core.model.state === "warming" ? "Warming local model…"
    : !usable ? "Waiting for the model…"
    : "Ask SPA anything",
  );

  export function focus() {
    input?.focus();
  }

  /** Put ``value`` in an empty box, never sending it. False when other text is there. */
  export async function draft(value: string): Promise<boolean> {
    const free = !text.trim() || text === value;
    if (free) text = value;
    await tick();
    autosize();
    focus();
    return free;
  }

  /** Send ``value`` (the box's text by default) as a new instruction. */
  export async function send(value = text) {
    const t = value.trim();
    const sel = selection;
    if ((!t && !drafts.length && !sel) || reading || core.busy || !usable) return;
    const sent = drafts;
    text = "";
    drafts = [];
    selection = null;
    notice = "";
    await tick();
    autosize();
    await core.submit(t, sent.map(toWire), sel);
    sent.forEach(release);
  }

  function onKey(e: KeyboardEvent) {
    if (matches.length && matchesCombo(e, shortcuts.value("complete_command"))) {
      e.preventDefault();
      pickSkill(matches[0].name);
      return;
    }
    // The other Enter adds a line, which the textarea does by itself.
    if (e.key !== "Enter" || e.isComposing || e.altKey || e.metaKey) return;
    if (ctrlSends ? e.ctrlKey && !e.shiftKey : !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  function autosize() {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (modeOpen && matchesCombo(e, shortcuts.value("close_panel"))) {
      e.stopPropagation();
      modeOpen = false;
    }
  }}
  onclick={(e) => {
    if (modeOpen && !(e.target as HTMLElement | null)?.closest(".mode, .modes")) {
      modeOpen = false;
    }
  }}
/>

<div class="foot">
  {#if matches.length}
    <div class="skills" role="listbox" aria-label="Skills">
      {#each matches as k (k.name)}
        <button role="option" aria-selected="false" onclick={() => pickSkill(k.name)}>
          <b>/{k.name}</b><span>{k.description}</span>
        </button>
      {/each}
      {#if completeKeys}<p class="hint"><kbd>{completeKeys}</kbd> picks the first</p>{/if}
    </div>
  {/if}
  <form class="composer" class:disabled={!usable || core.busy} class:dropping onsubmit={(e) => { e.preventDefault(); send(); }}>
    {#if selection}
      <div class="sel-wrap">
        <SelectionChip {selection} onremove={() => (selection = null)} />
      </div>
    {/if}
    {#if drafts.length || reading}
      <ul class="drafts" aria-label="Attached">
        {#each drafts as d (d.id)}
          <li class:image={d.kind === "image"} title={d.path ?? d.name}>
            {#if d.thumb}<img src={d.thumb} alt="" />{:else}<Icon name="file" size={11} />{/if}
            <span>{d.name}</span>
            <button type="button" class="x" aria-label={`Remove ${d.name}`} onclick={() => remove(d)}><Icon name="close" size={9} /></button>
          </li>
        {/each}
        {#if reading}<li class="busy">Reading image…</li>{/if}
      </ul>
    {/if}
    <div class="row">
      <button
        type="button" class="attach" aria-label="Attach images or files" title="Attach images or files (or paste, or drop)"
        disabled={!usable || core.busy} onclick={pick}
      >
        <Icon name="clip" size={14} />
      </button>
      <textarea
        bind:this={input}
        bind:value={text}
        rows="1"
        placeholder={dropping ? "Drop to attach" : placeholder}
        aria-label="Message to SPA"
        disabled={!usable || core.busy}
        onfocus={maybeWarm}
        onkeydown={onKey}
        oninput={() => { maybeWarm(); autosize(); }}
        onpaste={onPaste}
      ></textarea>
      <button class="send" aria-label="Send" disabled={!usable || core.busy || reading > 0 || (!text.trim() && !drafts.length && !selection)}>
        <Icon name="send" size={14} />
      </button>
    </div>
  </form>
  {#if notice}<p class="notice" role="status">{notice}</p>{/if}
  <div class="under">
    <button
      class="mode" class:auto={core.approvalMode === "auto"} aria-haspopup="menu" aria-expanded={modeOpen}
      title="How SPA asks before acting" onclick={() => (modeOpen = !modeOpen)} disabled={!core.connected}
    >
      <Icon name="shield" size={11} />{core.approvalMode === "auto" ? "Auto" : "Manual"}<Icon name="chevron" size={9} />
    </button>
    {#if ctrlSends}
      <p class="keys"><kbd>Ctrl+Enter</kbd> to send · <kbd>Enter</kbd> for a new line</p>
    {:else}
      <p class="keys"><kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line</p>
    {/if}
  </div>
  {#if modeOpen}
    <div class="modes" role="menu" aria-label="Approvals">
      <button role="menuitemradio" aria-checked={core.approvalMode === "manual"} class:on={core.approvalMode === "manual"} onclick={() => pickMode("manual")}>
        <span class="mhead"><b>Manual</b>{#if core.approvalMode === "manual"}<Icon name="check" size={11} />{/if}</span>
        <span>{MODE_TEXT.manual}</span>
      </button>
      <button role="menuitemradio" aria-checked={core.approvalMode === "auto"} class:on={core.approvalMode === "auto"} onclick={() => pickMode("auto")}>
        <span class="mhead"><b>Auto</b>{#if core.approvalMode === "auto"}<Icon name="check" size={11} />{/if}</span>
        <span>{MODE_TEXT.auto}</span>
      </button>
    </div>
  {/if}
</div>

<style>
  .foot { position: relative; flex: none; padding: 10px 12px 9px; border-top: 2px solid var(--line); background: var(--paper); }
  .composer { display: flex; flex-direction: column; border: 2px solid var(--navy); background: var(--surface-raised); transition: box-shadow 120ms ease-out, border-color 120ms ease-out; }
  .composer.disabled { border-color: var(--line); background: var(--surface); }
  .composer.dropping { border-style: dashed; border-color: var(--gold); background: var(--gold-soft); }
  .sel-wrap { padding: 6px 6px 0; display: flex; flex-wrap: wrap; gap: 5px; }
  .row { display: flex; align-items: flex-end; }
  .attach {
    width: 34px; height: 36px; padding: 0; margin: 2px 0 2px 2px; display: grid; place-items: center; flex: none;
    border: 0; background: transparent; color: var(--muted); box-shadow: none;
  }
  .attach:hover:not(:disabled) { color: var(--navy); background: var(--gold-soft); box-shadow: none; }
  .attach:disabled { color: var(--line); }
  .drafts { list-style: none; margin: 0; padding: 6px 6px 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .drafts li {
    display: flex; align-items: center; gap: 5px; max-width: 100%; min-width: 0; height: 30px; padding: 0 2px 0 6px;
    background: var(--paper); border: 2px solid var(--line); font-size: 11.5px; color: var(--navy);
  }
  .drafts li.image { padding-left: 2px; }
  .drafts img { width: 24px; height: 22px; object-fit: cover; image-rendering: auto; flex: none; }
  .drafts li :global(svg) { color: var(--brown); flex: none; }
  .drafts span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 150px; }
  .drafts .busy { color: var(--muted); padding-right: 6px; }
  .x { width: 20px; height: 20px; padding: 0; display: grid; place-items: center; border: 0; background: none; color: var(--muted); flex: none; box-shadow: none; }
  .x:hover { color: var(--dest); background: var(--surface-raised); box-shadow: none; }
  .notice { margin: 6px 0 0; font-size: 11.5px; line-height: 1.4; color: var(--dest-ink); }
  .composer:focus-within { box-shadow: 2px 2px 0 var(--gold); }
  textarea {
    flex: 1; resize: none; border: 0; background: transparent; padding: 9px 10px; font-size: 13px;
    line-height: 1.45; max-height: 120px; outline: none; box-shadow: none;
  }
  textarea:focus { outline: none; box-shadow: none; }
  .send { width: 36px; height: 36px; padding: 0; display: grid; place-items: center; border: 0; background: var(--navy); color: var(--cream); margin: 2px; flex: none; box-shadow: none; }
  .send:hover:not(:disabled) { background: var(--navy-2); box-shadow: none; }
  .send:disabled { background: var(--line); color: #fff; opacity: 1; }
  .under { display: flex; align-items: center; gap: 8px; margin-top: 7px; min-width: 0; }
  .mode {
    display: inline-flex; align-items: center; gap: 5px; padding: 2px 7px; font-size: 10.5px; font-weight: 800;
    border: 2px solid var(--line); background: var(--surface-raised); color: var(--navy); flex: none;
    text-transform: uppercase; letter-spacing: 0.05em; box-shadow: none;
  }
  .mode.auto { background: var(--gold-soft); border-color: var(--gold); }
  .mode:hover:not(:disabled) { border-color: var(--navy); box-shadow: none; }
  .modes {
    position: absolute; left: 12px; right: 12px; bottom: calc(100% - 4px); z-index: 5; display: flex; flex-direction: column;
    background: var(--surface-raised); border: 2px solid var(--navy); box-shadow: var(--shadow-pop);
  }
  .modes button { display: flex; flex-direction: column; align-items: stretch; gap: 2px; text-align: left; padding: 9px 11px; border: 0; background: none; box-shadow: none; }
  .modes button + button { border-top: 2px solid var(--cream); }
  .modes button.on { background: var(--gold-soft); }
  .modes button:hover:not(.on) { background: var(--paper); box-shadow: none; }
  .modes button:active:not(:disabled) { transform: none; }
  .mhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--navy); }
  .modes b { font-size: 12.5px; color: var(--navy); }
  .skills {
    position: absolute; left: 12px; right: 12px; bottom: calc(100% - 4px); z-index: 4; display: flex; flex-direction: column;
    background: var(--surface-raised); border: 2px solid var(--navy); box-shadow: var(--shadow-pop); max-height: 220px; overflow-y: auto;
  }
  .skills button { display: flex; flex-direction: column; align-items: flex-start; gap: 1px; text-align: left; padding: 7px 10px; border: 0; background: none; min-width: 0; box-shadow: none; }
  .skills button + button { border-top: 2px solid var(--cream); }
  .skills button:hover, .skills button:focus-visible { background: var(--gold-soft); box-shadow: none; }
  .skills button:active:not(:disabled) { transform: none; }
  .skills b { font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; color: var(--navy); }
  .skills span { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .skills .hint { margin: 0; padding: 5px 10px; font-size: 10.5px; color: var(--muted); border-top: 2px solid var(--cream); background: var(--paper); }
  .modes span:not(.mhead) { font-size: 11.5px; color: var(--muted); line-height: 1.4; font-weight: 400; }
  /* One line: as flex items the words and keys wrapped into a stack beside the mode button. */
  .keys { margin: 0 0 0 auto; font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .keys kbd { font: inherit; font-weight: 700; color: var(--navy); padding: 1px 4px; background: var(--cream); border: 1px solid var(--line); }
</style>
