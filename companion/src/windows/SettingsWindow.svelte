<script lang="ts">
  // The settings window: sidebar, page header, the current page, and the save bar.
  // Only the user changes settings, here (ADR-0012 §7). Saved by the core.
  import { onMount, type Component } from "svelte";
  import { core } from "../core/client.svelte";
  import Sprite from "../features/character/Sprite.svelte";
  import "../features/settings/form.css";
  import { NAV, TITLES, type Tab } from "../features/settings/format";
  import AboutPage from "../features/settings/pages/AboutPage.svelte";
  import ActivityPage from "../features/settings/pages/ActivityPage.svelte";
  import AppearancePage from "../features/settings/pages/AppearancePage.svelte";
  import CompanionPage from "../features/settings/pages/CompanionPage.svelte";
  import ComputerPage from "../features/settings/pages/ComputerPage.svelte";
  import FoldersPage from "../features/settings/pages/FoldersPage.svelte";
  import McpPage from "../features/settings/pages/McpPage.svelte";
  import SkillsPage from "../features/settings/pages/SkillsPage.svelte";
  import MemoryPage from "../features/settings/pages/MemoryPage.svelte";
  import ModelPage from "../features/settings/pages/ModelPage.svelte";
  import ToolsPage from "../features/settings/pages/ToolsPage.svelte";
  import { SettingsStore } from "../features/settings/store.svelte";
  import Icon from "../ui/Icon.svelte";

  const PAGES: Record<Tab, Component<{ store: SettingsStore }>> = {
    companion: CompanionPage, appearance: AppearancePage, model: ModelPage, folders: FoldersPage, tools: ToolsPage,
    computer: ComputerPage, mcp: McpPage, skills: SkillsPage, memory: MemoryPage, activity: ActivityPage, about: AboutPage,
  };

  const store = new SettingsStore();
  let tab = $state<Tab>("companion");
  const Page = $derived(PAGES[tab]);

  onMount(() => {
    core.start();
    return core.onEvent((m) => {
      if (m === "mcp.connected" || m === "settings.changed") store.loadTools();
    });
  });

  $effect(() => {
    if (core.connected && !store.s) store.load();
  });
</script>

<div class="settings">
  <nav aria-label="Settings sections">
    <div class="brand">
      <div class="mascot"><Sprite anim="idle" scale={1} /></div>
      <div><b>SPA</b><small>Settings</small></div>
    </div>
    {#each NAV as g}
      {#if g.group}<div class="group">{g.group}</div>{/if}
      {#each g.items as [id, label, icon]}
        <button class="nav" class:active={tab === id} aria-current={tab === id ? "page" : undefined} onclick={() => (tab = id)}>
          <Icon name={icon} size={16} /><span>{label}</span>
        </button>
      {/each}
    {/each}
    <div class="grow"></div>
    <div class="conn" class:ok={core.connected}>
      <span class="led"></span>
      {core.connected ? `Connected · model ${core.model.state}` : "Connecting to the core…"}
    </div>
  </nav>

  <main>
    <header class="head">
      <h1>{TITLES[tab][0]}</h1>
      <p>{TITLES[tab][1]}</p>
    </header>

    <div class="body">
      {#if !store.s}
        <p class="muted">{core.error || "Loading…"}</p>
      {:else}
        {#key tab}
          <svelte:boundary onerror={(e) => console.error(e)}>
            <Page {store} />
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

    {#if store.dirty}
      <div class="savebar" role="region" aria-label="Unsaved changes">
        <span>You have unsaved changes</span>
        <button class="ghost" onclick={() => store.discard()} disabled={store.saving}>Discard</button>
        <button class="primary" onclick={() => store.save()} disabled={store.saving}>{store.saving ? "Saving…" : "Save changes"}</button>
      </div>
    {/if}
    {#if store.toast}<div class="toast" role="status">{store.toast}</div>{/if}
  </main>
</div>

<style>
  .settings { display: grid; grid-template-columns: 232px 1fr; height: 100vh; background: var(--paper); }
  /* ---- sidebar ----------------------------------------------------------------------------- */
  nav { background: var(--navy); color: var(--cream); display: flex; flex-direction: column; padding: 14px 10px; gap: 2px; overflow-y: auto; }
  .brand { display: flex; align-items: center; gap: 10px; padding: 0 6px 14px; margin-bottom: 6px; border-bottom: 2px solid rgba(244, 236, 216, 0.12); }
  .mascot { width: 48px; height: 48px; overflow: hidden; flex: none; background: rgba(244, 236, 216, 0.06); }
  .mascot :global(canvas) { margin-top: -24px; }
  .brand b { display: block; color: var(--gold); font-size: 18px; letter-spacing: 0.12em; }
  .brand small { color: #b9b1a0; font-size: 12px; }
  .group { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.1em; color: #8f8878; padding: 14px 10px 4px; }
  .nav {
    display: flex; align-items: center; gap: 10px; width: 100%; background: none; border: 0; color: var(--cream);
    text-align: left; padding: 9px 10px; font-size: 13px; font-weight: 500; position: relative;
    justify-content: flex-start;
  }
  .nav:hover:not(.active) { background: rgba(244, 236, 216, 0.08); }
  .nav.active { background: var(--cream); color: var(--navy); font-weight: 700; }
  .nav.active::before { content: ""; position: absolute; left: -10px; top: 0; bottom: 0; width: 4px; background: var(--gold); }
  .grow { flex: 1; }
  .conn { display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: #b9b1a0; padding: 10px; }
  .conn.ok .led { background: #8fd18f; }
  /* ---- content ------------------------------------------------------------------------------ */
  main { position: relative; display: flex; flex-direction: column; min-width: 0; overflow: hidden; }
  .head { padding: 26px 36px 18px; border-bottom: 2px solid var(--line); background: var(--paper); }
  h1 { margin: 0; font-size: 22px; color: var(--navy); letter-spacing: -0.01em; }
  .head p { margin: 6px 0 0; color: var(--muted); font-size: 13.5px; line-height: 1.5; max-width: 68ch; }
  .body { flex: 1; overflow-y: auto; padding: 22px 36px 96px; display: flex; flex-direction: column; gap: 16px; max-width: 920px; container: page / inline-size; }
  .crash { border-color: var(--dest); }
  .crash p { margin: 6px 0 10px; font-size: 13px; }
  .savebar {
    position: absolute; left: 36px; right: 36px; bottom: 18px; max-width: 848px; display: flex; align-items: center; gap: 10px;
    padding: 10px 12px 10px 16px; background: var(--navy); color: var(--cream); box-shadow: 4px 4px 0 rgba(18, 26, 44, 0.3);
    animation: rise 180ms cubic-bezier(0.16, 1, 0.3, 1) both; font-size: 13px;
  }
  .savebar span { flex: 1; }
  .savebar .ghost { color: var(--cream); border-color: rgba(244, 236, 216, 0.35); }
  .savebar .ghost:hover:not(:disabled) { color: var(--navy); }
  .savebar .primary { background: var(--gold); color: var(--navy); border-color: var(--gold); }
  .savebar .primary:hover:not(:disabled) { background: #f0bb4d; }
  @keyframes rise { from { opacity: 0; translate: 0 8px; } }
  .toast { position: absolute; right: 36px; top: 22px; background: var(--ok); color: #fff; font-size: 12.5px; font-weight: 600; padding: 6px 12px; }
  @media (prefers-reduced-motion: reduce) {
    .savebar { animation: none; }
  }
</style>
