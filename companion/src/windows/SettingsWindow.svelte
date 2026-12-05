<script lang="ts">
  // The settings window: sidebar, page header, the current page, and the save bar.
  // Only the user changes settings, here (ADR-0012 §7). Saved by the core.
  import { onMount, tick, type Component } from "svelte";
  import { core } from "../core/client.svelte";
  import Sprite from "../features/character/Sprite.svelte";
  import "../features/settings/form.css";
  import { NAV, TITLES, type Tab } from "../features/settings/format";
  import AboutPage from "../features/settings/pages/AboutPage.svelte";
  import AboutYouPage from "../features/settings/pages/AboutYouPage.svelte";
  import DefaultAppsPage from "../features/settings/pages/DefaultAppsPage.svelte";
  import ActivityPage from "../features/settings/pages/ActivityPage.svelte";
  import AppearancePage from "../features/settings/pages/AppearancePage.svelte";
  import CompanionPage from "../features/settings/pages/CompanionPage.svelte";
  import ComputerPage from "../features/settings/pages/ComputerPage.svelte";
  import BrowserPage from "../features/settings/pages/BrowserPage.svelte";
  import FoldersPage from "../features/settings/pages/FoldersPage.svelte";
  import McpPage from "../features/settings/pages/McpPage.svelte";
  import SkillsPage from "../features/settings/pages/SkillsPage.svelte";
  import MemoryPage from "../features/settings/pages/MemoryPage.svelte";
  import StartPage from "../features/settings/pages/StartPage.svelte";
  import { restartWelcome, walkthroughState, setWalkthroughState, welcomeDone } from "../features/settings/walkthrough";
  import Welcome from "../features/welcome/Welcome.svelte";
  import ModelPage from "../features/settings/pages/ModelPage.svelte";
  import ToolsPage from "../features/settings/pages/ToolsPage.svelte";
  import { SettingsStore } from "../features/settings/store.svelte";
  import Icon from "../ui/Icon.svelte";

  const PAGES: Record<Exclude<Tab, "start">, Component<{ store: SettingsStore }>> = {
    companion: CompanionPage, appearance: AppearancePage, model: ModelPage, folders: FoldersPage, tools: ToolsPage,
    computer: ComputerPage, browser: BrowserPage, mcp: McpPage, skills: SkillsPage, you: AboutYouPage, defaults: DefaultAppsPage, memory: MemoryPage, activity: ActivityPage, about: AboutPage,
  };

  const store = new SettingsStore();
  let tab = $state<Tab>("companion");
  const Page = $derived(tab === "start" ? null : PAGES[tab]);
  let body = $state<HTMLElement>();
  let selected = $state(false);
  // A new install opens with the welcome screens (features/welcome), full window.
  let welcome = $state(!welcomeDone());
  let wasConnected = false;
  const status = $derived(!core.connected ? "Core disconnected" :
    core.model.state === "ready" ? (core.model.cloud ? `Cloud model ready · ${core.model.cloud}` : "Model ready") :
    core.model.state === "starting" ? "Starting model" :
    core.model.state === "measuring" ? "Measuring speed" :
    core.model.state === "missing" ? "Model setup" : "Model needs attention");

  async function select(next: Tab) {
    tab = next;
    selected = true;
    await tick();
    body?.scrollTo({ top: 0 });
  }

  onMount(() => {
    core.start();
    return core.onEvent((m) => {
      if (m === "settings.changed") void store.refresh();
      if (m === "mcp.connected" || m === "settings.changed") void store.loadTools().catch(() => {});
    });
  });

  $effect(() => {
    if (core.connected && !wasConnected) {
      if (store.s) void store.refresh();
      else void store.load();
    }
    wasConnected = core.connected;
  });

  $effect(() => {
    if (!core.connected || selected || welcome) return;
    const state = walkthroughState();
    const model = core.model.state;
    if (state === "in-progress" || (state === null && model === "missing")) {
      setWalkthroughState("in-progress");
      void select("start");
    } else if (model === "missing") {
      void select("model");
    }
  });
</script>

{#if welcome && store.s}
<div class="settings welcome-host">
  <Welcome {store} ondone={() => { welcome = false; void select("start"); }} />
</div>
{:else}
<div class="settings">
  <aside class="rail">
    <div class="brand">
      <div class="mascot" aria-hidden="true"><Sprite anim="idle" scale={1} /></div>
      <div><b>SPA</b><small>Settings</small></div>
    </div>
    <nav aria-label="Settings sections">
    {#each NAV as g}
      {#if g.group}<div class="group">{g.group}</div>{/if}
      {#each g.items as [id, label, icon]}
        <button class="nav" class:active={tab === id} aria-current={tab === id ? "page" : undefined} onclick={() => select(id)}>
          <Icon name={icon} size={16} /><span>{label}</span>
        </button>
      {/each}
    {/each}
    </nav>
    <div class="conn" class:ok={core.model.state === "ready" && core.connected} role="status">
      <span class="led" aria-hidden="true"></span>
      <span>{status}</span>
    </div>
  </aside>

  <main>
    <header class="head">
      <label class="compact-nav">
        <span>Settings section</span>
        <select value={tab} onchange={(e) => select(e.currentTarget.value as Tab)}>
          {#each NAV as group}
            {#each group.items as [id, label]}
              <option value={id}>{label}</option>
            {/each}
          {/each}
        </select>
      </label>
      <div class="heading-row">
        <h1>{TITLES[tab][0]}</h1>
        <span class="compact-status" class:ok={core.model.state === "ready" && core.connected}>
          <span class="led" aria-hidden="true"></span>{status}
        </span>
      </div>
      <p>{TITLES[tab][1]}</p>
    </header>

    <div class="body" bind:this={body}>
      {#if !core.connected || store.loadError}
        <div class="notice" role="status">
          <Icon name="info" size={16} />
          <span>{store.loadError || (!core.connected ? core.error || "Connecting to the SPA core…" : "")}</span>
          {#if core.connected && store.loadError}
            <button class="ghost" onclick={() => store.load()} disabled={store.dirty}>Retry</button>
          {/if}
        </div>
      {/if}
      {#if !store.s}
        {#if core.connected && !store.loadError}<p class="muted">Loading settings…</p>{/if}
      {:else}
        {#key tab}
          <svelte:boundary onerror={(e) => console.error(e)}>
            {#if tab === "start"}
              <StartPage {store} onopen={(t) => select(t)} onwelcome={() => { restartWelcome(); welcome = true; }} />
            {:else if Page}
              <Page {store} />
            {/if}
            {#snippet failed(_error, reset)}
              <section class="panel crash" role="alert">
                <h2><Icon name="info" size={14} /> This page hit an error</h2>
                <p>The other pages still work. Try again, or reopen the settings window.</p>
                <button class="ghost" onclick={reset}><Icon name="refresh" size={12} /> Try again</button>
              </section>
            {/snippet}
          </svelte:boundary>
        {/key}
      {/if}
    </div>

    {#if store.dirty || store.toast}
      <footer class="savebar" aria-label="Settings changes">
        <div class="feedback">
          {#if store.dirty}
            <b>Unsaved changes</b>
            {#if store.error || store.conflict}
              <span role="alert">{store.error || "Settings changed in another window. Discard to reload."}</span>
            {/if}
          {:else}
            <span class="saved" role="status">{store.toast}</span>
          {/if}
        </div>
        {#if store.dirty}
          <button class="ghost" onclick={() => store.discard()} disabled={store.saving}>Discard</button>
          <button class="primary" onclick={() => store.save()} disabled={store.saving || store.conflict || !core.connected}>{store.saving ? "Saving…" : "Save changes"}</button>
        {/if}
      </footer>
    {/if}
  </main>
</div>
{/if}

<style>
  .settings {
    --inset: clamp(18px, 3vw, 36px);
    display: grid;
    grid-template-columns: clamp(186px, 22vw, 218px) minmax(0, 1fr);
    height: 100dvh;
    background: var(--paper);
  }
  .welcome-host { display: block; }
  .rail {
    background: var(--navy);
    color: var(--cream);
    display: flex;
    flex-direction: column;
    min-height: 0;
    padding: 0 12px;
  }
  .brand {
    display: flex;
    min-height: 76px;
    align-items: center;
    gap: 10px;
    border-bottom: 1px solid #45516a;
    padding: 0 4px;
  }
  .mascot { width: 44px; height: 44px; overflow: hidden; flex: none; background: #303c56; }
  .mascot :global(canvas) { margin: -25px 0 0 -2px; }
  .brand b { display: block; color: var(--gold-soft); font-size: 17px; letter-spacing: .09em; }
  .brand small { display: block; color: #d7ccaf; font-size: 12px; }
  nav { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 3px 10px; scrollbar-color: #66708a transparent; }
  .group { color: #c2b6a0; font-size: 10px; font-weight: 650; letter-spacing: .08em; padding: 15px 8px 5px; text-transform: uppercase; }
  .nav {
    display: flex;
    width: 100%;
    min-height: 34px;
    gap: 9px;
    border: 0;
    border-left: 3px solid transparent;
    background: transparent;
    color: var(--cream);
    padding: 6px 8px;
    text-align: left;
    justify-content: flex-start;
    font-size: 13px;
    font-weight: 550;
  }
  .nav:hover:not(.active) { background: #303c56; }
  .nav.active { background: var(--cream); color: var(--navy); border-left-color: var(--gold); font-weight: 700; }
  .conn { display: flex; align-items: center; gap: 8px; padding: 13px 8px; border-top: 1px solid #45516a; color: #e5d8b8; font-size: 12px; }
  .conn.ok .led { background: #8fd18f; }
  main { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .head { padding: 20px var(--inset) 16px; border-bottom: 1px solid var(--line); }
  h1 { margin: 0; color: var(--navy); font-size: clamp(24px, 3vw, 31px); line-height: 1.12; letter-spacing: -.035em; }
  .heading-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; }
  .compact-status { display: none; }
  .head p { margin: 7px 0 0; max-width: 68ch; font-size: 13px; line-height: 1.5; color: var(--muted); }
  .body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px var(--inset) 24px; display: flex; flex-direction: column; gap: 14px; container: page / inline-size; }
  .body > :global(*) { flex: none; }
  .notice { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 12px; border: 1px solid var(--line); background: var(--cream); overflow-wrap: anywhere; }
  .crash { border-color: var(--dest); }
  .crash p { margin: 6px 0 10px; font-size: 13px; }
  .savebar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-height: 57px; padding: 8px var(--inset); background: #fffdf7; border-top: 1px solid var(--line); }
  .feedback { display: grid; gap: 2px; flex: 1 1 160px; font-size: 13px; }
  .feedback span[role="alert"] { color: var(--dest); }
  .saved { color: var(--ok); }
  .compact-nav { display: none; }
  @media (max-width: 560px) {
    .settings { grid-template-columns: minmax(0, 1fr); }
    .rail { display: none; }
    .compact-nav { display: flex; flex-direction: row; align-items: center; margin-bottom: 12px; }
    .head { padding-top: 10px; }
    .compact-status { display: inline-flex; align-items: center; color: var(--muted); font-size: 12px; gap: 6px; }
    .compact-status.ok { color: var(--ok); }
  }
</style>
