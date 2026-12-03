<script lang="ts">
  // The message box. Enter sends, Shift+Enter adds a line; it grows up to 120px. Typing "/"
  // suggests the skills that are turned on (ADR-0032); Tab or a click picks one.
  import { onMount, tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";

  let text = $state("");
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
    if (!t || core.busy || !core.connected) return;
    text = "";
    await tick();
    autosize();
    await core.submit(t);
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
        <b>Manual</b><span>Asks before anything risky, by risk level.</span>
      </button>
      <button role="menuitemradio" aria-checked={core.approvalMode === "auto"} class:on={core.approvalMode === "auto"} onclick={() => pickMode("auto")}>
        <b>Auto</b><span>Works without asking. Still asks before running programs or commands and before payments. Once a chat has read web pages, other apps or the clipboard, it also asks before anything that can't be undone or that sends data off this computer.</span>
      </button>
    </div>
  {/if}
</div>

<style>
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
  .keys { margin: 0; font-size: 10.5px; color: #9a927f; display: flex; gap: 4px; align-items: center; flex-wrap: wrap; min-width: 0; }
  .keys kbd { font: inherit; font-weight: 700; color: var(--muted); padding: 0 4px; background: var(--cream); }
</style>
