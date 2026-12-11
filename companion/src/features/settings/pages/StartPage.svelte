<script lang="ts">
  // Getting started: What's New spotlight, a live checklist of what makes SPA useful,
  // the model setup inline until a model runs, and day-to-day usage tips.
  import { core } from "../../../core/client.svelte";
  import { shortcutLabel } from "../../../platform/shortcuts.svelte";
  import { openFirstChat } from "../../../platform/window";
  import Icon from "../../../ui/Icon.svelte";
  import { isDefault, normalize } from "../../character/appearance";
  import { LATEST_RELEASE } from "../../whatsnew/releases";
  import type { Tab } from "../format";
  import type { SettingsStore } from "../store.svelte";
  import { FIRST_CHAT_EXAMPLE, firstChatTried, markFirstChatTried } from "../walkthrough";
  import ModelPage from "./ModelPage.svelte";

  let {
    store,
    onopen,
    onwelcome,
    onwhatsnew,
  }: {
    store: SettingsStore;
    onopen: (tab: Tab) => void;
    onwelcome: () => void;
    onwhatsnew?: () => void;
  } = $props();

  const ready = $derived(core.connected && core.model.state === "ready");
  let profiled = $state(false);
  let defaultsCount = $state(0);
  let tried = $state(firstChatTried());
  let opening = $state(false);
  let chatError = $state("");

  const customizedLook = $derived(
    store.s?.companion?.appearance ? !isDefault(normalize(store.s.companion.appearance)) : false,
  );

  $effect(() => {
    if (!core.connected) return;
    void core.request("profile.get")
      .then((r) => (profiled = r.fields.some((f: { value: string }) => f.value)))
      .catch(() => {});
    void core.request("defaults.list")
      .then((r) => (defaultsCount = (r.defaults ?? []).length))
      .catch(() => {});
  });

  type Item = {
    icon: string;
    title: string;
    text: string;
    done: boolean;
    optional?: boolean;
    action?: [string, () => void];
    disabled?: boolean;
  };
  const items = $derived<Item[]>([
    {
      icon: "person",
      title: "Tell SPA about you",
      text: profiled ? "SPA knows what to call you and how you like replies." : "Your name, what you do and how you like replies. SPA reads it in every chat.",
      done: profiled, action: [profiled ? "Edit" : "Add", () => onopen("you")],
    },
    {
      icon: "cpu",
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
      icon: "shirt",
      title: "Make the companion yours",
      text: customizedLook ? "You've customized your companion's look and style." : "Pick hair, outfit, accessories, colours, and a bed in the Appearance studio.",
      done: customizedLook, optional: true, action: ["Customize", () => onopen("appearance")],
    },
    {
      icon: "monitor",
      title: "Let SPA use app windows",
      text: store.s?.computer_use ? "SPA can read and use your apps' windows, and follows your tool approval rules." : "Off. SPA can click and type in your apps once you turn this on. cua-driver comes with SPA.",
      done: !!store.s?.computer_use, optional: true, action: ["Open", () => onopen("computer")],
    },
    {
      icon: "globe",
      title: "Let SPA use websites",
      text: store.s?.browser_use ? "SPA uses websites in its own browser window with a normal sign-in window when needed." : "Off. SPA can read pages, click and type in its own browser window once you turn this on.",
      done: !!store.s?.browser_use, optional: true, action: ["Open", () => onopen("browser")],
    },
    {
      icon: "apps",
      title: "Set default apps & skills",
      text: defaultsCount > 0 ? `${defaultsCount} default ${defaultsCount === 1 ? "app/site" : "apps/sites"} configured.` : "Pick your favourite apps or websites for tasks, and explore reusable skills.",
      done: defaultsCount > 0, optional: true, action: ["Configure", () => onopen("defaults")],
    },
    {
      icon: "chat",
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

{#if onwhatsnew}
  <section class="panel spotlight" aria-labelledby="whatsnew-spotlight">
    <div class="spot-top">
      <div class="spot-title">
        <span class="badge"><Icon name="sparkle" size={10} /> What's new · v{LATEST_RELEASE.version}</span>
        <h2 id="whatsnew-spotlight">{LATEST_RELEASE.headline}</h2>
      </div>
      <button type="button" class="primary" onclick={onwhatsnew}>See all updates</button>
    </div>
    <ul class="spot-pills">
      {#each LATEST_RELEASE.items.slice(0, 3) as feat}
        <li>
          <Icon name={feat.icon} size={12} />
          <span>{feat.title}</span>
        </li>
      {/each}
    </ul>
  </section>
{/if}

<section class="panel summary" aria-labelledby="checklist-title">
  <div class="top">
    <h2 id="checklist-title">{count === required.length ? "SPA is ready to help" : "A few steps to make SPA yours"}</h2>
    <span class="count">{count} of {required.length} required done</span>
  </div>
  <div class="bar" role="progressbar" aria-valuemin={0} aria-valuemax={required.length} aria-valuenow={count} aria-label="Setup progress">
    <span style:width="{(count / required.length) * 100}%"></span>
  </div>
  <ol class="checklist">
    {#each items as item, i}
      <li class:done={item.done}>
        <span class="mark" aria-hidden="true">{#if item.done}<Icon name="check" size={10} />{:else}{i + 1}{/if}</span>
        <div class="text">
          <b>
            <Icon name={item.icon} size={13} />
            {item.title}
            {#if item.optional}<em>optional</em>{/if}
          </b>
          <span>{item.text}</span>
        </div>
        {#if item.action}
          <button type="button" class="ghost" onclick={item.action[1]} disabled={item.disabled}>{item.action[0]}</button>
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
      <dt><Icon name="chat" size={14} /> Chat &amp; drag files</dt>
      <dd>Double-click the desktop character to chat, or drop images and files straight onto SPA or the message box.</dd>
    </div>
    <div>
      <dt><Icon name="tools" size={14} /> Control every tool</dt>
      <dd>Pick Manual or Auto mode, or set <b>Ask first</b> / <b>Never ask</b> on any tool (including CUA) in Tools.</dd>
    </div>
    <div>
      <dt><Icon name="bolt" size={14} /> Undo &amp; learn</dt>
      <dd>Task reports let you undo file changes in one click, and SPA learns fixes and drafts skills with your OK.</dd>
    </div>
    <div>
      <dt><Icon name="stop" size={14} /> Pause or stop</dt>
      <dd>{#if shortcutLabel("stop_all")}Use the controls in chat, or press <kbd>{shortcutLabel("stop_all")}</kbd> from anywhere to stop SPA.{:else}Use the controls in chat or the tray menu to stop SPA.{/if}</dd>
    </div>
  </dl>
  <p>Local chats work offline after setup. Web tools and remote integrations need a connection.</p>
</section>

<div class="actions">
  <button type="button" class="ghost" onclick={onwelcome}><Icon name="face" size={12} /> Replay welcome tour</button>
  {#if onwhatsnew}
    <button type="button" class="ghost" onclick={onwhatsnew}><Icon name="sparkle" size={12} /> What's new in v{LATEST_RELEASE.version}</button>
  {/if}
</div>

<style>
  .spotlight {
    border-color: var(--gold) !important;
    background: linear-gradient(180deg, var(--warn-soft) 0%, var(--surface-raised) 55%) !important;
    display: flex; flex-direction: column; gap: 10px;
  }
  .spot-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .spot-title { display: flex; flex-direction: column; gap: 5px; min-width: 0; flex: 1; }
  .spot-title h2 { margin: 0; font-size: 15px; line-height: 1.3; color: var(--navy); }
  .badge {
    display: inline-flex; align-items: center; gap: 5px; width: max-content;
    padding: 2px 7px; font-size: 10.5px; font-weight: 800; text-transform: uppercase;
    letter-spacing: 0.05em; background: var(--navy); color: var(--gold);
  }
  .spot-pills { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 7px; }
  .spot-pills li {
    display: flex; align-items: center; gap: 7px; padding: 6px 9px;
    background: var(--surface-raised); border: 2px solid var(--cream);
    font-size: 12px; font-weight: 650; color: var(--navy); line-height: 1.3;
  }
  .spot-pills li :global(svg) { color: var(--brown); }

  .summary { padding-bottom: 6px; }
  .top { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; }
  .top h2 { margin: 0; font-size: 17px; }
  .count { color: var(--muted); font-size: 12px; font-weight: 700; padding: 1px 7px; background: var(--cream); font-variant-numeric: tabular-nums; }
  .bar { height: 7px; margin: 10px 0 4px; background: var(--cream); border: 1px solid var(--line); }
  .bar span { display: block; height: 100%; background: var(--gold); transition: width .4s steps(6); }
  .checklist { list-style: none; margin: 6px 0 0; padding: 0; }
  .checklist li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 12px 0; border-top: 2px solid var(--cream); }
  .checklist li:first-child { border-top: 0; }
  .mark {
    display: grid; place-items: center; width: 24px; height: 24px; background: var(--cream);
    border: 1px solid var(--line); color: var(--navy); font-size: 12px; font-weight: 800; font-variant-numeric: tabular-nums;
  }
  .done .mark { background: var(--ok); border-color: var(--ok); color: #fff; }
  .anchor { display: grid; gap: inherit; scroll-margin-top: 12px; }
  .text { display: grid; gap: 2px; min-width: 0; }
  .text b { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; color: var(--navy); font-size: 13.5px; }
  .done .text b { color: var(--ink); }
  .text em { font-style: normal; font-weight: 700; font-size: 10px; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); padding: 1px 5px; background: var(--cream); }
  .text span { color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .err { color: var(--dest); }

  .guide { padding: 4px 0 0; }
  .guide h2 { margin: 0 0 10px; color: var(--navy); font-size: 15.5px; }
  .guide dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 0; }
  .guide dl div {
    padding: 11px 13px; background: var(--surface-raised); border: 2px solid var(--line);
    box-shadow: 0 2px 0 rgba(31, 42, 68, 0.05);
  }
  .guide dt { display: flex; gap: 7px; align-items: center; color: var(--navy); font-weight: 750; font-size: 13px; }
  .guide dd { margin: 4px 0 0; font-size: 12.5px; line-height: 1.45; color: var(--muted); }
  .guide p { margin: 10px 0 0; font-size: 12.5px; color: var(--muted); }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  @container page (max-width: 520px) {
    .guide dl { grid-template-columns: 1fr; }
    .checklist li { grid-template-columns: auto minmax(0, 1fr); }
    .checklist li > button { grid-column: 2; justify-self: start; }
  }
</style>
