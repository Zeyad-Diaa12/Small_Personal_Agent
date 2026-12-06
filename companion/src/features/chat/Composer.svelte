<script lang="ts">
  // The message box. Enter sends, Shift+Enter adds a line; it grows up to 120px. Typing "/"
  // suggests the skills that are turned on (ADR-0032); Tab or a click picks one. Images and
  // files attach with the paper clip, Ctrl+V or a drop on the chat (ADR-0049).
  import { onDestroy, onMount, tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import { pickAttachments, readImage } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import { MODE_TEXT } from "../settings/format";
  import { MAX_FILES, MAX_IMAGES, baseName, fileDraft, isImageFile, release, shrinkImage, toWire, type Draft } from "./attachments";

  let text = $state("");
  let drafts = $state<Draft[]>([]);
  let reading = $state(0); // images still being shrunk
  let notice = $state("");
  let dropping = $state(false);
  let sees: boolean | null = null; // whether the model in use can see images; asked when needed

  const NO_VISION = "This model can't see images. Turn on “Let SPA see screenshots” in Settings › Model.";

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

  let unlistenDrop: (() => void) | undefined;
  onMount(() => {
    // Files dropped on the window come from the shell with their full paths (ADR-0049).
    import("@tauri-apps/api/webview")
      .then(({ getCurrentWebview }) =>
        getCurrentWebview().onDragDropEvent((ev) => {
          const p = ev.payload;
          if (p.type === "over" || p.type === "enter") dropping = ready && !core.busy;
          else if (p.type === "leave") dropping = false;
          else if (p.type === "drop") {
            dropping = false;
            if (ready && !core.busy && p.paths.length) addPaths(p.paths);
          }
        }),
      )
      .then((stop) => (unlistenDrop = stop))
      .catch(() => {}); // outside the companion shell (tests in a browser): no drops
    return core.onEvent((m) => { if (m === "settings.changed" || m === "model.status") sees = null; });
  });
  onDestroy(() => {
    unlistenDrop?.();
    drafts.forEach(release);
  });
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

  const ready = $derived(core.connected && core.model.state === "ready");
  const placeholder = $derived(
    core.stopped ? "Stopped" : core.busy ? "Working on it…" : !ready ? "Waiting for the model…" : "Ask SPA anything",
  );

  export function focus() {
    input?.focus();
  }

  export async function draft(value: string) {
    if (!text.trim()) text = value;
    await tick();
    autosize();
    focus();
  }

  /** Send ``value`` (the box's text by default) as a new instruction. */
  export async function send(value = text) {
    const t = value.trim();
    if ((!t && !drafts.length) || reading || core.busy || !core.connected) return;
    const sent = drafts;
    text = "";
    drafts = [];
    notice = "";
    await tick();
    autosize();
    await core.submit(t, sent.map(toWire));
    sent.forEach(release);
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === "Tab" && matches.length) {
      e.preventDefault();
      pickSkill(matches[0].name);
      return;
    }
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
</script>

<div class="foot">
  {#if matches.length}
    <div class="skills" role="listbox" aria-label="Skills">
      {#each matches as k (k.name)}
        <button role="option" aria-selected="false" onclick={() => pickSkill(k.name)}>
          <b>/{k.name}</b><span>{k.description}</span>
        </button>
      {/each}
      <p class="hint"><kbd>Tab</kbd> picks the first</p>
    </div>
  {/if}
  <form class="composer" class:disabled={!ready || core.busy} class:dropping onsubmit={(e) => { e.preventDefault(); send(); }}>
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
        disabled={!ready || core.busy} onclick={pick}
      >
        <Icon name="clip" size={14} />
      </button>
      <textarea
        bind:this={input}
        bind:value={text}
        rows="1"
        placeholder={dropping ? "Drop to attach" : placeholder}
        aria-label="Message to SPA"
        disabled={!ready || core.busy}
        onkeydown={onKey}
        oninput={autosize}
        onpaste={onPaste}
      ></textarea>
      <button class="send" aria-label="Send" disabled={!ready || core.busy || reading > 0 || (!text.trim() && !drafts.length)}>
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
    <p class="keys"><kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line</p>
  </div>
  {#if modeOpen}
    <div class="modes" role="menu" aria-label="Approvals">
      <button role="menuitemradio" aria-checked={core.approvalMode === "manual"} class:on={core.approvalMode === "manual"} onclick={() => pickMode("manual")}>
        <b>Manual</b><span>{MODE_TEXT.manual}</span>
      </button>
      <button role="menuitemradio" aria-checked={core.approvalMode === "auto"} class:on={core.approvalMode === "auto"} onclick={() => pickMode("auto")}>
        <b>Auto</b><span>{MODE_TEXT.auto}</span>
      </button>
    </div>
  {/if}
</div>

<style>
  .foot { flex: none; padding: 10px 12px 8px; border-top: 2px solid var(--cream); background: var(--paper); }
  .composer { display: flex; flex-direction: column; border: 2px solid var(--navy); background: #fff; }
  .composer.disabled { border-color: var(--line); }
  .composer.dropping { border-style: dashed; border-color: var(--gold); background: var(--gold-soft); }
  .row { display: flex; align-items: flex-end; }
  .attach {
    width: 32px; height: 36px; padding: 0; margin: 2px 0 2px 2px; display: grid; place-items: center; flex: none;
    border: 0; background: none; color: var(--muted);
  }
  .attach:hover:not(:disabled) { color: var(--navy); background: var(--gold-soft); }
  .attach:disabled { color: var(--line); }
  .drafts { list-style: none; margin: 0; padding: 6px 6px 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .drafts li {
    display: flex; align-items: center; gap: 5px; max-width: 100%; min-width: 0; height: 30px; padding: 0 2px 0 6px;
    background: var(--paper); border: 2px solid var(--line); font-size: 11.5px; color: var(--navy);
  }
  .drafts li.image { padding-left: 2px; }
  .drafts img { width: 24px; height: 22px; object-fit: cover; image-rendering: auto; flex: none; }
  .drafts li :global(svg) { color: var(--gold); flex: none; }
  .drafts span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 150px; }
  .drafts .busy { color: var(--muted); padding-right: 6px; }
  .x { width: 20px; height: 20px; padding: 0; display: grid; place-items: center; border: 0; background: none; color: var(--muted); flex: none; }
  .x:hover { color: var(--dest, #b3412e); background: #fff; }
  .notice { margin: 6px 0 0; font-size: 11.5px; line-height: 1.4; color: #6e2a1f; }
  .composer:focus-within { box-shadow: 3px 3px 0 var(--gold-soft); }
  textarea {
    flex: 1; resize: none; border: 0; background: transparent; padding: 10px; font-size: 13px;
    line-height: 1.4; max-height: 120px; outline: none;
  }
  textarea:focus { outline: none; }
  .send { width: 36px; height: 36px; padding: 0; display: grid; place-items: center; border: 0; background: var(--navy); color: var(--cream); margin: 2px; flex: none; }
  .send:hover:not(:disabled) { background: #2c3b5e; }
  .send:disabled { background: var(--line); color: #fff; opacity: 1; }
  .foot { position: relative; }
  .under { display: flex; align-items: center; gap: 8px; margin-top: 6px; min-width: 0; }
  .mode {
    display: inline-flex; align-items: center; gap: 4px; padding: 1px 6px; font-size: 10.5px; font-weight: 700;
    border: 2px solid var(--line); background: #fff; color: var(--navy); flex: none; text-transform: uppercase; letter-spacing: 0.05em;
  }
  .mode.auto { background: var(--gold-soft); border-color: var(--gold); }
  .mode:hover:not(:disabled) { border-color: var(--navy); }
  .modes {
    position: absolute; left: 12px; right: 12px; bottom: calc(100% - 4px); z-index: 5; display: flex; flex-direction: column;
    background: #fff; border: 2px solid var(--navy); box-shadow: 4px 4px 0 var(--line);
  }
  .modes button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; text-align: left; padding: 8px 10px; border: 0; background: none; }
  .modes button + button { border-top: 2px solid var(--cream); }
  .modes button.on { background: var(--gold-soft); box-shadow: inset 4px 0 0 var(--gold); }
  .modes button:hover:not(.on) { background: var(--paper); }
  .modes b { font-size: 12.5px; color: var(--navy); }
  .skills {
    position: absolute; left: 12px; right: 12px; bottom: calc(100% - 4px); z-index: 4; display: flex; flex-direction: column;
    background: #fff; border: 2px solid var(--navy); box-shadow: 4px 4px 0 var(--line); max-height: 220px; overflow-y: auto;
  }
  .skills button { display: flex; flex-direction: column; align-items: flex-start; gap: 1px; text-align: left; padding: 6px 10px; border: 0; background: none; min-width: 0; }
  .skills button + button { border-top: 2px solid var(--cream); }
  .skills button:hover, .skills button:focus-visible { background: var(--gold-soft); }
  .skills b { font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; color: var(--navy); }
  .skills span { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .skills .hint { margin: 0; padding: 4px 10px; font-size: 10.5px; color: var(--muted); border-top: 2px solid var(--cream); }
  .modes span { font-size: 11.5px; color: var(--muted); line-height: 1.4; font-weight: 400; }
  /* One line: as flex items the words and keys wrapped into a stack beside the mode button. */
  .keys { margin: 0 0 0 auto; font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .keys kbd { font: inherit; font-weight: 700; color: var(--navy); padding: 0 4px; background: var(--cream); }
</style>
