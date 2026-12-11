<script lang="ts">
  // The welcome a new install opens with, in the settings window: hello, About you (saved to
  // the profile, ADR-0036), a starter model, how the user stays in charge (approvals, the stop
  // key, app windows through the bundled cua-driver, ADR-0039), then a first chat. Each step
  // can be skipped; the step reached is remembered, so closing the window resumes it.
  import { tick } from "svelte";
  import { core } from "../../core/client.svelte";
  import type { Reaction } from "../../core/types";
  import { shortcutLabel } from "../../platform/shortcuts.svelte";
  import { openFirstChat } from "../../platform/window";
  import Icon from "../../ui/Icon.svelte";
  import Sprite from "../character/Sprite.svelte";
  import Switch from "../settings/controls/Switch.svelte";
  import { MODE_TEXT } from "../settings/format";
  import ModelPage from "../settings/pages/ModelPage.svelte";
  import type { SettingsStore } from "../settings/store.svelte";
  import { FIRST_CHAT_EXAMPLE, markFirstChatTried, setWelcomeStep, welcomeStep } from "../settings/walkthrough";

  let { store, ondone }: { store: SettingsStore; ondone: () => void } = $props();

  const STEPS = ["Hello", "About you", "Your model", "You're in charge", "Ready"];
  const resumed = welcomeStep();
  let step = $state(typeof resumed === "number" ? Math.min(resumed, STEPS.length - 1) : 0);
  let reaction = $state<Reaction | null>(null);
  let heading = $state<HTMLElement>();
  let scroller = $state<HTMLElement>();

  async function go(next: number): Promise<void> {
    step = next;
    setWelcomeStep(next);
    reaction = "wave"; // answers the user's own click, never agent work (ADR-0021)
    await tick();
    scroller?.scrollTo({ top: 0 });
    heading?.focus();
  }

  function finish(): void {
    setWelcomeStep("done");
    ondone();
  }

  // ---- About you ---------------------------------------------------------------------------
  type Field = { key: string; label: string; limit: number; choices: string[]; value: string };
  let fields = $state<Record<string, Field>>({});
  let saved: Record<string, string> = {};
  let aboutError = $state("");
  let savingAbout = $state(false);
  let aboutSaved = $state(false);

  $effect(() => {
    if (!core.connected || Object.keys(fields).length) return;
    void core.request("profile.get").then((r) => {
      fields = Object.fromEntries(r.fields.map((f: Field) => [f.key, f]));
      saved = Object.fromEntries(r.fields.map((f: Field) => [f.key, f.value]));
      aboutSaved = Object.values(saved).some(Boolean);
    }).catch(() => {});
  });

  const STYLES: [string, string][] = [
    ["Short and simple", "Keep replies short and simple."],
    ["Friendly, with detail", "Be friendly and explain things in a bit more detail."],
    ["Step by step", "When there is something to do, give me numbered steps."],
  ];
  const name = $derived((fields.preferred_name?.value || fields.name?.value || "").trim());

  async function saveAbout(): Promise<void> {
    aboutError = "";
    savingAbout = true;
    try {
      for (const f of Object.values(fields)) {
        if (f.value === saved[f.key]) continue;
        const r = await core.request("profile.set", { key: f.key, value: f.value });
        saved[f.key] = f.value = r.value;
      }
      aboutSaved = Object.values(saved).some(Boolean);
      await go(2);
    } catch (e) {
      aboutError = String((e as Error).message);
    } finally {
      savingAbout = false;
    }
  }

  // ---- Model and app windows ---------------------------------------------------------------
  const ready = $derived(core.connected && core.model.state === "ready");
  const modelLine = $derived(
    ready ? "Ready on this PC" :
    core.model.state === "starting" || core.model.state === "measuring" ? "Starting up" :
    core.model.state === "missing" ? "Not set up yet" : "Needs a look in Settings → Model",
  );
  let computerError = $state("");
  async function setUse(key: "computer_use" | "browser_use", on: boolean): Promise<void> {
    computerError = "";
    store.s[key] = on;
    await store.save();
    if (store.error) {
      computerError = store.error;
      store.discard();
    }
  }

  // Nothing is picked until the user picks here (ADR-0041 §5); the default stays Manual.
  let picked = $state<"manual" | "auto" | null>(null);
  let pickingMode = $state(false);
  let modeError = $state("");
  async function pickMode(mode: "manual" | "auto"): Promise<void> {
    pickingMode = true;
    modeError = "";
    try {
      await core.setApprovalMode(mode);
      picked = mode;
    } catch {
      modeError = "Could not change how SPA asks. Try again, or use the mode button in the chat.";
    } finally {
      pickingMode = false;
    }
  }

  // ---- First chat --------------------------------------------------------------------------
  let opening = $state(false);
  let chatError = $state("");
  async function firstChat(): Promise<void> {
    opening = true;
    chatError = "";
    try {
      markFirstChatTried();
      setWelcomeStep("done");
      await openFirstChat();
    } catch {
      setWelcomeStep(4);
      chatError = "Could not open the chat. Double-click the character on your desktop instead.";
    } finally {
      opening = false;
    }
  }
</script>

<div class="welcome">
  <aside class="side" aria-label="Welcome steps">
    <div class="brand"><b>SPA</b><span>Small Personal Agent</span></div>
    <button class="buddy" aria-label="Poke SPA" onclick={() => (reaction = "giggle")}>
      <Sprite anim="idle" {reaction} scale={3} onreactionend={() => (reaction = null)} />
    </button>
    <ol class="steps">
      {#each STEPS as label, i}
        <li class:done={i < step} class:current={i === step} aria-current={i === step ? "step" : undefined}>
          <button type="button" class="step-btn" onclick={() => go(i)}>
            <span class="dot" aria-hidden="true">{#if i < step}<Icon name="check" size={9} />{:else}{i + 1}{/if}</span>
            <span>{label}</span>
          </button>
        </li>
      {/each}
    </ol>
    <p class="promise"><Icon name="shield" size={12} /> Runs on this PC. Your chats stay here.</p>
  </aside>

  <section class="pane">
    <div class="compact" aria-hidden="true">
      {#each STEPS as _, i}<span class:on={i <= step}></span>{/each}
    </div>
    <div class="scroll" bind:this={scroller}>
      {#if step === 0}
        <p class="kicker">Welcome</p>
        <h1 bind:this={heading} tabindex="-1">Hi, I'm SPA.<br />Glad you're here.</h1>
        <p class="lead">I'm a small AI agent that lives on your desktop. I can answer questions, draft text, sort out files and work in your apps, and the AI runs right here on your PC.</p>
        <ul class="points stack">
          <li><span class="ic"><Icon name="shield" size={16} /></span><div><b>Private by default</b><span>Your chats, files and notes stay on this computer. Drop files or screenshots right onto me or the chat.</span></div></li>
          <li><span class="ic"><Icon name="tools" size={16} /></span><div><b>You hold the wheel</b><span>Choose Manual or Auto mode, or set Ask first / Never ask on any individual tool. Stop me anytime.</span></div></li>
          <li><span class="ic"><Icon name="globe" size={16} /></span><div><b>Apps, browser &amp; skills</b><span>Optionally let me help in your apps or my own browser window, learn reusable fixes, and undo file tasks in one click.</span></div></li>
          <li><span class="ic"><Icon name="shirt" size={16} /></span><div><b>Make me yours</b><span>Tell me how you like replies and customize my hair, outfit, accessories and bed in Settings → Appearance.</span></div></li>
        </ul>
        <p class="hint">Setup takes about two minutes, plus the model download.</p>
      {:else if step === 1}
        <p class="kicker">Step 1 of 4</p>
        <h1 bind:this={heading} tabindex="-1">Tell me about you</h1>
        <p class="lead">I read this at the start of every chat. Everything is optional and stays on this PC.</p>
        {#if Object.keys(fields).length}
          <div class="form">
            <label class="wide">
              <span>What should I call you?</span>
              <input bind:value={fields.preferred_name.value} maxlength={fields.preferred_name.limit} placeholder="Sam" autocomplete="given-name" />
            </label>
            <label>
              <span>Full name</span>
              <input bind:value={fields.name.value} maxlength={fields.name.limit} placeholder="Sam Example" autocomplete="name" />
            </label>
            <div class="label">
              <span id="pronouns">Pronouns</span>
              <div class="seg" role="radiogroup" aria-labelledby="pronouns">
                {#each [["he/him", "He / him"], ["she/her", "She / her"], ["", "Rather not say"]] as [v, l]}
                  <button type="button" role="radio" aria-checked={fields.pronouns.value === v} class:on={fields.pronouns.value === v} onclick={() => (fields.pronouns.value = v)}>{l}</button>
                {/each}
              </div>
            </div>
            <label>
              <span>What do you do?</span>
              <input bind:value={fields.job_title.value} maxlength={fields.job_title.limit} placeholder="Student, designer, nurse…" autocomplete="organization-title" />
            </label>
            <label>
              <span>Where are you? <small>For times, weather and places</small></span>
              <input bind:value={fields.location.value} maxlength={fields.location.limit} placeholder="Cairo, Egypt" />
            </label>
            <label>
              <span>Languages you use</span>
              <input bind:value={fields.languages.value} maxlength={fields.languages.limit} placeholder="Arabic, English" />
            </label>
            <label>
              <span>Things you like</span>
              <input bind:value={fields.interests.value} maxlength={fields.interests.limit} placeholder="Football, cooking, sci-fi" />
            </label>
            <div class="label wide">
              <span id="style">How should I reply?</span>
              <div class="chips" role="group" aria-labelledby="style">
                {#each STYLES as [label, text]}
                  <button type="button" class="chip-btn" aria-pressed={fields.reply_style.value === text} class:on={fields.reply_style.value === text}
                    onclick={() => (fields.reply_style.value = fields.reply_style.value === text ? "" : text)}>{label}</button>
                {/each}
              </div>
              <textarea bind:value={fields.reply_style.value} maxlength={fields.reply_style.limit} rows="2" placeholder="Or say it in your own words."></textarea>
            </div>
            <label class="wide">
              <span>Anything else I should know? <small>Only you can change this, never a web page or file I read</small></span>
              <textarea bind:value={fields.about.value} maxlength={fields.about.limit} rows="3" placeholder="I'm learning to code and keep my projects in Documents\Code."></textarea>
            </label>
          </div>
          {#if aboutError}<p class="err" role="alert">{aboutError}</p>{/if}
          <p class="hint">Passwords, keys and card numbers are never saved. You can change all of this later in Settings → About you.</p>
        {:else}
          <p class="hint">{core.connected ? "Loading…" : "Waiting for SPA to start…"}</p>
        {/if}
      {:else if step === 2}
        <p class="kicker">Step 2 of 4</p>
        <h1 bind:this={heading} tabindex="-1">Pick a brain for me</h1>
        <p class="lead">I think with a language model that runs on your PC, with no account and no cloud. Choose a starter model; I check every file before I use it.</p>
        <div class="model"><ModelPage {store} guided /></div>
        {#if !ready}<p class="hint">You can go on while it downloads. I'll be ready when it finishes.</p>{/if}
      {:else if step === 3}
        <p class="kicker">Step 3 of 4</p>
        <h1 bind:this={heading} tabindex="-1">You're in charge</h1>
        <p class="lead">Here's how you keep the wheel. You can change all of it later in Settings.</p>
        <h2 class="ask-title" id="ask-title">How often should I ask?</h2>
        <div class="modes" role="radiogroup" aria-labelledby="ask-title">
          {#each [["manual", "Manual", "I ask before I change, send or click anything risky."], ["auto", "Auto", "I just do it. " + MODE_TEXT.auto.replace("Works without asking. Still asks", "I still ask")]] as [v, title, text]}
            <button type="button" role="radio" aria-checked={picked === v} class:on={picked === v} disabled={!core.connected || pickingMode} onclick={() => void pickMode(v as "manual" | "auto")}>
              <b>{title}</b><span>{text}</span>
            </button>
          {/each}
        </div>
        {#if modeError}<p class="err" role="alert">{modeError}</p>{/if}
        <ul class="points">
          <li><span class="ic"><Icon name="stop" size={16} /></span><div><b>Stop me anytime</b><span>Use the stop button in the chat{#if shortcutLabel("stop_all")}, or press <kbd>{shortcutLabel("stop_all")}</kbd> anywhere{/if}.</span></div></li>
          <li><span class="ic"><Icon name="folder" size={16} /></span><div><b>Allowed folders</b><span>{(store.s?.allowed_folders ?? []).length ? `I may write here without asking: ${store.s.allowed_folders.map((f: string) => f.split(/[\\/]/).pop()).join(", ")}.` : "No folders are open to me yet; I ask before writing anywhere."}</span></div></li>
          <li><span class="ic"><Icon name="list" size={16} /></span><div><b>Everything is logged</b><span>Settings → Activity log shows every action and every approval.</span></div></li>
        </ul>
        <div class="apps">
          <div>
            <b>Let me use your app windows</b>
            <span>I can read windows as text and click or type in them, for example "in Calculator, work out 37 × 24". The helper for this, cua-driver, comes with SPA. It's off until you turn it on.</span>
          </div>
          <Switch on={!!store.s?.computer_use} set={(v) => void setUse("computer_use", v)} label="Let SPA use app windows" disabled={!store.s || store.saving} />
        </div>
        <div class="apps">
          <div>
            <b>Let me use websites</b>
            <span>I open pages in my own browser window, separate from yours, and never type passwords or card details. Sign in there from Settings → Browser.</span>
          </div>
          <Switch on={!!store.s?.browser_use} set={(v) => void setUse("browser_use", v)} label="Let SPA use websites" disabled={!store.s || store.saving} />
        </div>
        {#if computerError}<p class="err" role="alert">{computerError}</p>{/if}
      {:else}
        <p class="kicker">All set</p>
        <h1 bind:this={heading} tabindex="-1">{name ? `Nice to meet you, ${name}!` : "You're all set!"}</h1>
        <p class="lead">Double-click me on your desktop whenever you need something. Here's where things stand:</p>
        <ul class="status">
          <li><span class="mark" class:ok={aboutSaved}><Icon name={aboutSaved ? "check" : "minus"} size={10} /></span><b>About you</b><span>{aboutSaved ? "Saved" : "Skipped. Add it in Settings → About you"}</span></li>
          <li><span class="mark" class:ok={ready}><Icon name={ready ? "check" : "minus"} size={10} /></span><b>Model</b><span>{modelLine}</span></li>
          <li><span class="mark" class:ok={!!store.s?.computer_use}><Icon name={store.s?.computer_use ? "check" : "minus"} size={10} /></span><b>App windows</b><span>{store.s?.computer_use ? "On" : "Off. Turn it on in Settings → Computer use"}</span></li>
          <li><span class="mark" class:ok={!!store.s?.browser_use}><Icon name={store.s?.browser_use ? "check" : "minus"} size={10} /></span><b>Websites</b><span>{store.s?.browser_use ? "On" : "Off. Turn it on in Settings → Browser"}</span></li>
        </ul>
        {#if ready}
          <div class="try"><span>Try asking</span><q>{FIRST_CHAT_EXAMPLE}</q></div>
        {:else}
          <p class="hint">Chat opens once the model is ready. Getting started in Settings shows its progress.</p>
        {/if}
        {#if chatError}<p class="err" role="alert">{chatError}</p>{/if}
      {/if}
    </div>

    <footer class="foot">
      {#if step > 0}<button class="ghost" onclick={() => go(step - 1)}>Back</button>{/if}
      <span class="grow"></span>
      {#if step === 0}
        <button class="ghost" onclick={finish}>Skip setup</button>
        <button class="primary" onclick={() => go(1)}>Let's get started</button>
      {:else if step === 1}
        <button class="ghost" onclick={() => go(2)}>Skip for now</button>
        <button class="primary" onclick={saveAbout} disabled={savingAbout || !Object.keys(fields).length}>{savingAbout ? "Saving…" : "Save and continue"}</button>
      {:else if step === 2}
        <button class="primary" onclick={() => go(3)}>{ready ? "Continue" : "Continue for now"}</button>
      {:else if step === 3}
        <button class="primary" onclick={() => go(4)}>Continue</button>
      {:else}
        <button class="ghost" onclick={finish}>Go to settings</button>
        {#if ready}<button class="primary" onclick={firstChat} disabled={opening}>{opening ? "Opening…" : "Open my first chat"}</button>{/if}
      {/if}
    </footer>
  </section>
</div>

<style>
  .welcome { display: grid; grid-template-columns: clamp(210px, 26vw, 250px) minmax(0, 1fr); height: 100dvh; background: var(--paper); }
  .side { display: flex; flex-direction: column; gap: 14px; background: var(--navy); color: var(--cream); padding: 22px 18px 18px; min-height: 0; }
  .brand b { display: block; color: var(--gold-soft); font-size: 18px; letter-spacing: .12em; }
  .brand span { color: #d7ccaf; font-size: 12px; }
  .buddy { align-self: center; padding: 0; border: 0; box-shadow: none; background: radial-gradient(closest-side, #34405c 70%, transparent 72%); width: 168px; height: 168px; display: grid; place-items: center; overflow: hidden; cursor: pointer; }
  .buddy:hover:not(:disabled) { background: radial-gradient(closest-side, #3e4c6e 70%, transparent 72%); box-shadow: none; }
  .buddy:active:not(:disabled) { transform: none; }
  .buddy :global(canvas) { margin: -40px 0 0 22px; }
  .buddy:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }
  .steps { list-style: none; margin: 4px 0 0; padding: 0; display: grid; gap: 3px; }
  .steps li { padding: 0; color: #b9b09c; font-size: 13px; }
  .step-btn {
    width: 100%; display: flex; align-items: center; gap: 10px; padding: 7px 8px;
    border: 0; background: transparent; color: inherit; font-weight: inherit;
    text-align: left; justify-content: flex-start; box-shadow: none; min-height: 34px;
  }
  .step-btn:hover:not(:disabled) { background: var(--navy-2); color: var(--cream); box-shadow: none; }
  .step-btn:active:not(:disabled) { transform: none; }
  .steps li.current .step-btn { color: var(--navy); background: var(--cream); font-weight: 750; box-shadow: inset 3px 0 0 var(--gold); }
  .steps li.done { color: #e8dcbc; }
  .dot { display: grid; place-items: center; width: 20px; height: 20px; flex: none; border: 2px solid currentColor; font-size: 11px; font-weight: 700; }
  .steps li.current .dot { border-color: var(--gold); background: var(--gold-soft); }
  .steps li.done .dot { background: var(--gold); border-color: var(--gold); color: var(--navy); }
  .promise { margin: auto 0 0; display: flex; gap: 7px; align-items: flex-start; color: #d7ccaf; font-size: 12px; line-height: 1.45; }
  .pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .compact { display: none; }
  .scroll { flex: 1; min-height: 0; overflow-y: auto; padding: clamp(22px, 4vw, 44px) clamp(20px, 5vw, 56px) 24px; container: page / inline-size; }
  .kicker { margin: 0 0 6px; color: #8a6d1f; font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
  h1 { margin: 0; color: var(--navy); font-size: clamp(26px, 4.2vw, 40px); line-height: 1.08; letter-spacing: -.035em; text-wrap: balance; }
  h1:focus { outline: none; }
  .lead { margin: 12px 0 0; max-width: 58ch; color: var(--ink); font-size: 14.5px; line-height: 1.55; }
  .hint { margin: 14px 0 0; color: var(--muted); font-size: 12.5px; line-height: 1.5; }
  .err { margin: 12px 0 0; color: var(--dest); font-size: 13px; }
  .points { list-style: none; margin: 22px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
  .points.stack { grid-template-columns: minmax(0, 620px); }
  .ask-title { margin: 22px 0 0; color: var(--navy); font-size: 15px; }
  .modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin-top: 10px; max-width: 760px; }
  .modes button { display: flex; flex-direction: column; justify-content: flex-start; align-items: stretch; text-align: left; padding: 14px; background: #fffdf7; border: 2px solid var(--line); color: var(--ink); font: inherit; cursor: pointer; }
  .modes button:hover:not(:disabled):not(.on) { border-color: var(--navy); background: var(--gold-soft); }
  .modes button.on { border-color: var(--navy); background: var(--navy); color: var(--cream); }
  .modes button:disabled { cursor: default; opacity: .6; }
  .modes b { display: block; font-size: 14px; color: inherit; }
  .modes span { display: block; margin-top: 4px; font-size: 12.5px; line-height: 1.5; color: inherit; opacity: .85; }
  .points li { display: flex; gap: 12px; padding: 14px; background: var(--surface); border: 2px solid var(--line); }
  .points .ic { display: grid; place-items: center; width: 34px; height: 34px; flex: none; background: var(--cream); color: var(--navy); border: 2px solid var(--gold-soft); }
  .points b { display: block; color: var(--navy); font-size: 14px; }
  .points span { display: block; margin-top: 3px; color: var(--muted); font-size: 12.5px; line-height: 1.5; }
  .points kbd { display: inline; }
  .form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px 18px; margin-top: 20px; max-width: 680px; }
  .form .wide { grid-column: 1 / -1; }
  .form label, .form .label { display: flex; flex-direction: column; gap: 6px; font-size: 13px; font-weight: 650; color: var(--ink); }
  .form small { font-weight: 400; color: var(--muted); }
  .form textarea { resize: vertical; font: inherit; font-weight: 400; line-height: 1.45; }
  .seg { align-self: flex-start; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip-btn { background: #fffdf7; border: 2px solid var(--line); padding: 6px 12px; font-weight: 600; }
  .chip-btn.on { background: var(--navy); border-color: var(--navy); color: var(--cream); }
  .chip-btn:hover:not(.on) { background: var(--gold-soft); border-color: var(--navy); }
  .model { margin-top: 18px; display: flex; flex-direction: column; gap: 14px; }
  .apps { display: flex; align-items: center; gap: 18px; margin-top: 18px; padding: 16px; background: var(--cream); border: 2px solid var(--gold-soft); max-width: 760px; }
  .apps b { display: block; color: var(--navy); font-size: 14.5px; }
  .apps span { display: block; margin-top: 4px; color: var(--ink); font-size: 12.5px; line-height: 1.5; }
  .status { list-style: none; margin: 20px 0 0; padding: 0; max-width: 560px; border-top: 1px solid var(--line); }
  .status li { display: grid; grid-template-columns: auto 110px minmax(0, 1fr); align-items: center; gap: 12px; padding: 11px 0; border-bottom: 1px solid var(--line); font-size: 13.5px; }
  .status b { color: var(--navy); }
  .status span:last-child { color: var(--muted); }
  .mark { display: grid; place-items: center; width: 20px; height: 20px; background: var(--line); color: var(--muted); }
  .mark.ok { background: var(--ok); color: #fff; }
  .try { display: grid; gap: 3px; margin-top: 20px; padding: 14px 16px; background: var(--cream); max-width: 560px; }
  .try span { font-size: 12px; color: var(--muted); }
  .try q { color: var(--navy); font-weight: 650; }
  .foot { display: flex; align-items: center; gap: 8px; padding: 12px clamp(20px, 5vw, 56px); border-top: 2px solid var(--line); background: var(--surface); }
  .grow { flex: 1; }
  .foot .primary { min-width: 150px; }
  @media (max-width: 640px) {
    .welcome { grid-template-columns: minmax(0, 1fr); }
    .side { display: none; }
    .compact { display: flex; gap: 6px; padding: 14px 20px 0; }
    .compact span { flex: 1; height: 4px; background: var(--line); }
    .compact span.on { background: var(--gold); }
    .form { grid-template-columns: 1fr; }
  }
  @container page (max-width: 470px) {
    .status li { grid-template-columns: auto minmax(0, 1fr); }
    .status li span:last-child { grid-column: 2; }
    .apps { flex-direction: column; align-items: flex-start; }
  }
</style>
