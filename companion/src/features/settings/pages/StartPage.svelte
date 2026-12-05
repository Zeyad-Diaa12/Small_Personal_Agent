<script lang="ts">
  // Getting started: a checklist of what makes SPA useful, each line from real state (the
  // profile, the model, the computer use setting, a first chat), the model setup inline until a
  // model runs, and the welcome screens again on request.
  import { core } from "../../../core/client.svelte";
  import { openFirstChat } from "../../../platform/window";
  import Icon from "../../../ui/Icon.svelte";
  import type { Tab } from "../format";
  import type { SettingsStore } from "../store.svelte";
  import { FIRST_CHAT_EXAMPLE, firstChatTried, markFirstChatTried } from "../walkthrough";
  import ModelPage from "./ModelPage.svelte";

  let { store, onopen, onwelcome }: { store: SettingsStore; onopen: (tab: Tab) => void; onwelcome: () => void } = $props();

  const ready = $derived(core.connected && core.model.state === "ready");
  let profiled = $state(false);
  let tried = $state(firstChatTried());
  let opening = $state(false);
  let chatError = $state("");

  $effect(() => {
    if (!core.connected) return;
    void core.request("profile.get")
      .then((r) => (profiled = r.fields.some((f: { value: string }) => f.value)))
      .catch(() => {});
  });

  type Item = { title: string; text: string; done: boolean; optional?: boolean; action?: [string, () => void]; disabled?: boolean };
  const items = $derived<Item[]>([
    {
      title: "Tell SPA about you",
      text: profiled ? "SPA knows what to call you and how you like replies." : "Your name, what you do and how you like replies. SPA reads it in every chat.",
      done: profiled, action: [profiled ? "Edit" : "Add", () => onopen("you")],
    },
    {
      title: "Set up a model",
      text: ready
        ? core.model.cloud ? `${core.model.label} is in use: your chats go to ${core.model.cloud}.` : `${core.model.alias ?? "Your model"} runs on this PC.`
        : "SPA needs a local model to think with. Choose one below.",
      done: ready,
      action: ready
        ? ["Model settings", () => onopen("model")]
        : ["Choose", () => document.getElementById("choose-model")?.scrollIntoView({ behavior: "smooth", block: "start" })],
    },
    {
      title: "Let SPA use app windows",
      text: store.s?.computer_use ? "SPA can read and use your apps' windows, and asks before it clicks or types." : "Off. SPA can click and type in your apps once you turn this on. cua-driver comes with SPA.",
      done: !!store.s?.computer_use, optional: true, action: ["Open", () => onopen("computer")],
    },
    {
      title: "Let SPA use websites",
      text: store.s?.browser_use ? "SPA uses websites in its own browser window. Sign in there to the sites you want it to use." : "Off. SPA can read pages, click and type in its own browser window once you turn this on.",
      done: !!store.s?.browser_use, optional: true, action: ["Open", () => onopen("browser")],
    },
    {
      title: "Try your first chat",
      text: tried ? "You've chatted with SPA. Double-click the character any time." : `Ask something like "${FIRST_CHAT_EXAMPLE}"`,
      done: tried, action: ["Open chat", tryChat], disabled: !ready || opening,
    },
  ]);
  const required = $derived(items.filter((i) => !i.optional));
  const count = $derived(required.filter((i) => i.done).length);

  async function tryChat(): Promise<void> {
    opening = true;
    chatError = "";
    try {
      markFirstChatTried();
      tried = true;
      await openFirstChat();
    } catch {
      chatError = "Could not open chat. Double-click the SPA character on your desktop to open it.";
    } finally {
      opening = false;
    }
  }
</script>

<section class="panel summary" aria-labelledby="checklist-title">
  <div class="top">
    <h2 id="checklist-title">{count === required.length ? "SPA is ready to help" : "A few steps to make SPA yours"}</h2>
    <span class="count">{count} of {required.length} done</span>
  </div>
  <div class="bar" role="progressbar" aria-valuemin={0} aria-valuemax={required.length} aria-valuenow={count} aria-label="Setup progress">
    <span style:width="{(count / required.length) * 100}%"></span>
  </div>
  <ol class="checklist">
    {#each items as item, i}
      <li class:done={item.done}>
        <!-- A step number or a check, never an empty box: that read as a checkbox to tick. -->
        <span class="mark" aria-hidden="true">{#if item.done}<Icon name="check" size={10} />{:else}{i + 1}{/if}</span>
        <div class="text">
          <b>{item.title}{#if item.optional}<em>optional</em>{/if}</b>
          <span>{item.text}</span>
        </div>
        {#if item.action}
          <button class="ghost" onclick={item.action[1]} disabled={item.disabled}>{item.action[0]}</button>
        {/if}
        <span class="sr">{item.done ? "Done" : "Not done"}</span>
      </li>
    {/each}
  </ol>
  {#if chatError}<p class="note err" role="alert">{chatError}</p>{/if}
</section>

{#if !ready}
  <div id="choose-model" class="anchor"><ModelPage {store} guided /></div>
{/if}

<section class="guide" aria-labelledby="controls-title">
  <h2 id="controls-title">Use SPA day to day</h2>
  <dl>
    <div>
      <dt><Icon name="face" size={15} /> Open a chat</dt>
      <dd>Double-click the desktop character. Type a request and press Enter to send it.</dd>
    </div>
    <div>
      <dt><Icon name="shield" size={15} /> Review actions</dt>
      <dd>In Manual mode, the default, SPA shows what it wants to do and waits for your OK. Activity log lists everything it did.</dd>
    </div>
    <div>
      <dt><Icon name="stop" size={15} /> Pause or stop</dt>
      <dd>Use the controls in chat. Press <kbd>Ctrl+Alt+Shift+K</kbd> to stop SPA from anywhere.</dd>
    </div>
  </dl>
  <p>Local chats work offline after setup. Web tools and remote integrations need a connection.</p>
</section>

<div class="actions">
  <button class="ghost" onclick={onwelcome}><Icon name="face" size={12} /> See the welcome again</button>
</div>

<style>
  .summary { padding-bottom: 6px; }
  .top { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; }
  .top h2 { margin: 0; font-size: 17px; }
  .count { color: var(--muted); font-size: 12.5px; font-variant-numeric: tabular-nums; }
  .bar { height: 6px; margin: 10px 0 4px; background: var(--cream); }
  .bar span { display: block; height: 100%; background: var(--gold); transition: width .4s steps(6); }
  .checklist { list-style: none; margin: 6px 0 0; padding: 0; }
  .checklist li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 12px 0; border-top: 2px solid var(--cream); }
  .checklist li:first-child { border-top: 0; }
  .mark {
    display: grid; place-items: center; width: 24px; height: 24px; background: var(--cream);
    color: var(--navy); font-size: 12px; font-weight: 800; font-variant-numeric: tabular-nums;
  }
  .done .mark { background: var(--ok); color: #fff; }
  .anchor { display: grid; gap: inherit; scroll-margin-top: 12px; }
  .text { display: grid; gap: 2px; min-width: 0; }
  .text b { display: flex; align-items: baseline; gap: 8px; color: var(--navy); font-size: 13.5px; }
  .done .text b { color: var(--ink); }
  .text em { font-style: normal; font-weight: 600; font-size: 10.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }
  .text span { color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .err { color: var(--dest); }
  .guide { padding: 12px 0 0; }
  .guide h2 { margin: 0; color: var(--navy); font-size: 16px; }
  .guide dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 18px; margin: 9px 0 0; }
  .guide dl div { border-top: 1px solid var(--line); padding: 9px 0 0; }
  .guide dt { display: flex; gap: 7px; align-items: center; color: var(--navy); font-weight: 650; font-size: 13px; }
  .guide dd, .guide p { margin: 4px 0 0; font-size: 13px; line-height: 1.45; color: var(--muted); }
  .guide p { margin-top: 12px; }
  kbd { font: inherit; color: var(--navy); white-space: nowrap; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  @container page (max-width: 470px) {
    .guide dl { grid-template-columns: 1fr; }
    .checklist li { grid-template-columns: auto minmax(0, 1fr); }
    .checklist li > button { grid-column: 2; justify-self: start; }
  }
</style>
