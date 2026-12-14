<script lang="ts">
  // The settings window: 9 sections, sub-tabs, the sidebar search (its key is the
  // `search_settings` shortcut, ADR-0062), page header, current page, and save bar. Only the
  // user changes settings here (ADR-0012 §7).
  import { onMount, tick } from "svelte";
  import { core } from "../core/client.svelte";
  import Sprite from "../features/character/Sprite.svelte";
  import "../features/settings/form.css";
  import {
    SEARCH_INDEX,
    SECTION_MAP,
    SECTIONS,
    resolveRoute,
    type SectionId,
    type Tab,
  } from "../features/settings/format";
  import ShortcutsPage from "../features/settings/pages/ShortcutsPage.svelte";
  import {
    matchesCombo,
    shortcutLabel,
    shortcuts,
    shortcutStatus,
    watchShortcutStatus,
  } from "../platform/shortcuts.svelte";
  import AboutPage from "../features/settings/pages/AboutPage.svelte";
  import AboutYouPage from "../features/settings/pages/AboutYouPage.svelte";
  import ActivityPage from "../features/settings/pages/ActivityPage.svelte";
  import AppearancePage from "../features/settings/pages/AppearancePage.svelte";
  import BrowserPage from "../features/settings/pages/BrowserPage.svelte";
  import CompanionPage from "../features/settings/pages/CompanionPage.svelte";
  import ComputerPage from "../features/settings/pages/ComputerPage.svelte";
  import DefaultAppsPage from "../features/settings/pages/DefaultAppsPage.svelte";
  import EffortPanel from "../features/settings/pages/EffortPanel.svelte";
  import EgressPage from "../features/settings/pages/EgressPage.svelte";
  import FoldersPage from "../features/settings/pages/FoldersPage.svelte";
  import McpPage from "../features/settings/pages/McpPage.svelte";
  import MemoryPage from "../features/settings/pages/MemoryPage.svelte";
  import ModelPage from "../features/settings/pages/ModelPage.svelte";
  import SkillsPage from "../features/settings/pages/SkillsPage.svelte";
  import StartPage from "../features/settings/pages/StartPage.svelte";
  import ToolsPage from "../features/settings/pages/ToolsPage.svelte";
  import WatchesPage from "../features/settings/pages/WatchesPage.svelte";
  import { SettingsStore } from "../features/settings/store.svelte";
  import { restartWelcome, setWalkthroughState, walkthroughState, welcomeDone } from "../features/settings/walkthrough";
  import { consumeSettingsTab } from "../features/updates/updates.svelte";
  import Welcome from "../features/welcome/Welcome.svelte";
  import {
    consumeOpenWhatsNewRequest,
    hasUnseenWhatsNew,
    markWhatsNewSeen,
  } from "../features/whatsnew/releases";
  import WhatsNewModal from "../features/whatsnew/WhatsNewModal.svelte";
  import Icon from "../ui/Icon.svelte";

  const store = new SettingsStore();
  let section = $state<SectionId>("character");
  let subTabs = $state<Record<string, string>>({
    character: "behavior",
    model: "models",
    permissions: "folders",
    capabilities: "computer",
    data: "you",
  });
  let search = $state("");
  let searchInput: HTMLInputElement | undefined = $state();
  let body = $state<HTMLElement>();
  let selected = $state(false);
  // A new install opens with the welcome screens (features/welcome), full window.
  let welcome = $state(!welcomeDone());
  let whatsNewOpen = $state(false);
  let checkedWhatsNew = false;
  let wasConnected = false;

  const currentSection = $derived(SECTION_MAP[section]);
  const activeSub = $derived(
    currentSection.subTabs ? (subTabs[section] ?? currentSection.subTabs[0].id) : null,
  );
  const activeSubDef = $derived(
    currentSection.subTabs?.find((st) => st.id === activeSub) ?? null,
  );

  // Hits whose name matches come first, so "stop everything" lands on that row.
  const searchHits = $derived.by(() => {
    const q = search.trim().toLowerCase();
    if (!q) return [];
    const found = SEARCH_INDEX.filter((item) => item.haystack.includes(q));
    const named = found.filter((item) => item.label.toLowerCase().includes(q));
    return [...named, ...found.filter((item) => !named.includes(item))].slice(0, 10);
  });

  // The engine counts as not running once a connection was lost, an attempt failed, or a few
  // seconds passed: a cold start shows a neutral "Connecting…" first, not an error.
  let everConnected = $state(false);
  let connectGraceOver = $state(false);
  const engineDown = $derived(!core.connected && (everConnected || connectGraceOver || Boolean(core.error)));

  const status = $derived(
    !core.connected ? (engineDown ? "Engine not running" : "Connecting…")
    : core.model.state === "ready" ? (core.model.cloud ? `Cloud model ready · ${core.model.cloud}` : "Model ready")
    : core.model.state === "standby" ? "Standby (RAM freed)"
    : core.model.state === "warming" ? "Warming model"
    : core.model.state === "starting" ? "Starting model"
    : core.model.state === "measuring" ? "Measuring speed"
    : core.model.state === "missing" ? "Model setup"
    : "Model needs attention",
  );

  const searchKeys = $derived(shortcutLabel("search_settings"));
  // The placeholder names the keys only when they fit the box (the rail is 176px at 720 wide).
  let searchFits = $state(true);
  $effect(() => {
    const input = searchInput;
    const full = `Search settings (${searchKeys})`;
    if (!input || !searchKeys) return;
    const ctx = document.createElement("canvas").getContext("2d");
    const measure = () => {
      if (!ctx) return;
      ctx.font = getComputedStyle(input).font;
      searchFits = ctx.measureText(full).width <= input.clientWidth - 2;
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(input);
    return () => ro.disconnect();
  });
  const statusOk = $derived(core.model.state === "ready" && core.connected);
  const statusTone = $derived(engineDown ? "bad" : statusOk ? "ok" : "warn");

  async function navigate(target: Tab | SectionId | string, explicitSub?: string, explicitAnchor?: string): Promise<void> {
    const resolved = resolveRoute(target);
    if (!resolved) return;
    section = resolved.section;
    const sub = explicitSub ?? resolved.sub;
    if (sub && SECTION_MAP[section].subTabs?.some((st) => st.id === sub)) {
      subTabs[section] = sub;
    }
    selected = true;
    search = "";
    await tick();
    body?.scrollTo({ top: 0 });
    const anchor = explicitAnchor ?? resolved.anchor;
    if (anchor) void showAnchor(anchor);
  }

  /** Scroll to a row and outline it in gold for 1.2s (search hits and deep links). */
  async function showAnchor(anchor: string): Promise<void> {
    await tick();
    await new Promise((r) => requestAnimationFrame(r));
    const row = body?.querySelector<HTMLElement>(`[data-anchor="${CSS.escape(anchor)}"]`);
    if (!row) return;
    row.scrollIntoView({ block: "center" });
    row.querySelector<HTMLElement>("[data-focus]")?.focus({ preventScroll: true });
    row.classList.remove("anchor-flash");
    void row.offsetWidth;
    row.classList.add("anchor-flash");
    setTimeout(() => row.classList.remove("anchor-flash"), 1200);
  }

  function onStatusClick(): void {
    if (!core.connected) void core.start();
    else if (core.model.state !== "ready") void navigate("model");
  }

  /** Arrow keys, Home and End move between the header tabs. */
  async function onTabKey(e: KeyboardEvent): Promise<void> {
    const tabs = currentSection.subTabs;
    if (!tabs) return;
    const i = tabs.findIndex((st) => st.id === activeSub);
    let next = -1;
    if (e.key === "ArrowRight") next = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    await selectSub(tabs[next].id);
    (e.currentTarget as HTMLElement).querySelector<HTMLElement>(`[data-tab="${tabs[next].id}"]`)?.focus();
  }

  async function selectSub(subId: string): Promise<void> {
    subTabs[section] = subId;
    await tick();
    body?.scrollTo({ top: 0 });
  }

  // Another window asked to show a page (the chat's update notice opens About, inbox opens Watches).
  function openRequestedTab(): void {
    const asked = consumeSettingsTab();
    if (asked && !welcome) void navigate(asked as Tab);
  }

  onMount(() => {
    core.start();
    const grace = setTimeout(() => (connectGraceOver = true), 4000);
    openRequestedTab();
    const onFocus = () => {
      if (!welcome && consumeOpenWhatsNewRequest()) whatsNewOpen = true;
      openRequestedTab();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (matchesCombo(e, shortcuts.value("search_settings"))) {
        e.preventDefault();
        searchInput?.focus();
        searchInput?.select();
      }
    };
    addEventListener("focus", onFocus);
    addEventListener("keydown", onKeyDown);
    // Which global keys really work, from Rust; kept current by `shortcut-status`.
    void shortcutStatus().then((s) => shortcuts.setStatus(s)).catch(() => {});
    const offStatus = watchShortcutStatus();
    const off = core.onEvent((m) => {
      if (m === "settings.changed") void store.refresh();
      if (m === "mcp.connected" || m === "settings.changed") void store.loadTools().catch(() => {});
    });
    return () => {
      removeEventListener("focus", onFocus);
      removeEventListener("keydown", onKeyDown);
      offStatus();
      clearTimeout(grace);
      off();
    };
  });

  function closeWhatsNew() {
    whatsNewOpen = false;
    markWhatsNewSeen(store.coreState?.version);
  }

  $effect(() => {
    if (welcome || !store.coreState) return;
    if (consumeOpenWhatsNewRequest()) {
      whatsNewOpen = true;
      checkedWhatsNew = true;
      return;
    }
    if (!checkedWhatsNew) {
      checkedWhatsNew = true;
      if (hasUnseenWhatsNew(store.coreState.version)) whatsNewOpen = true;
    }
  });

  $effect(() => {
    if (store.s) shortcuts.setFromSettings(store.s.companion);
  });

  $effect(() => {
    if (core.connected) everConnected = true;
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
      void navigate("start");
    } else if (model === "missing") {
      void navigate("model");
    }
  });

  function onSearchKey(e: KeyboardEvent): void {
    if (e.key === "Escape") {
      search = "";
      searchInput?.blur();
    } else if (e.key === "Enter" && searchHits.length > 0) {
      e.preventDefault();
      void navigate(searchHits[0].section, searchHits[0].sub, searchHits[0].anchor);
    }
  }
</script>

{#if welcome && store.s}
<div class="settings welcome-host">
  <Welcome {store} ondone={() => { markWhatsNewSeen(store.coreState?.version); welcome = false; void navigate("start"); }} />
</div>
{:else}
<div class="settings">
  <aside class="rail">
    <div class="brand">
      <div class="mascot" aria-hidden="true"><Sprite anim="idle" scale={1} frame="portrait" /></div>
      <div><b>SPA</b><small>Settings</small></div>
    </div>

    <div class="rail-search">
      <Icon name="search" size={12} />
      <input
        bind:this={searchInput}
        bind:value={search}
        type="search"
        placeholder={searchKeys && searchFits ? `Search settings (${searchKeys})` : "Search settings"}
        title={searchKeys ? `Search settings (${searchKeys})` : undefined}
        aria-label="Search settings"
        onkeydown={onSearchKey}
      />
    </div>

    <nav aria-label="Settings sections">
      {#if search.trim()}
        {#each searchHits as hit (hit.key)}
          <button
            type="button"
            class="nav hit"
            onclick={() => navigate(hit.section, hit.sub, hit.anchor)}
          >
            <Icon name={hit.icon} size={15} />
            <span class="hit-text">
              <b>{hit.label}</b>
              {#if hit.sub}<small>{hit.sectionLabel}</small>{/if}
            </span>
          </button>
        {:else}
          <p class="no-hits">No settings match “{search.trim()}”.</p>
        {/each}
      {:else}
        {#each SECTIONS as sec (sec.id)}
          <button
            type="button"
            class="nav"
            class:active={section === sec.id}
            aria-current={section === sec.id ? "page" : undefined}
            onclick={() => navigate(sec.id)}
          >
            <Icon name={sec.icon} size={16} />
            <span>{sec.label}</span>
            {#if sec.id === "shortcuts" && shortcuts.broken.length}
              <span class="attn" title="A shortcut isn't working" aria-label="A shortcut isn't working"></span>
            {/if}
          </button>
        {/each}
      {/if}
    </nav>

    <button
      type="button"
      class="conn {statusTone}"
      aria-live="polite"
      title={!core.connected ? "Try again" : statusOk ? undefined : "Open Models"}
      onclick={onStatusClick}
    >
      <span class="led" aria-hidden="true"></span>
      <span class="conn-text">{status}</span>
      {#if !statusOk}<span class="chev" aria-hidden="true">›</span>{/if}
    </button>
  </aside>

  <main>
    <header class="head">
      <label class="compact-nav">
        <span>Settings section</span>
        <select value={section} onchange={(e) => navigate(e.currentTarget.value as SectionId)}>
          {#each SECTIONS as sec (sec.id)}
            <option value={sec.id}>{sec.label}</option>
          {/each}
        </select>
      </label>
      <div class="heading-row">
        <h1>{currentSection.title}</h1>
        <span class="compact-status" class:ok={statusOk}>
          <span class="led" aria-hidden="true"></span>{status}
        </span>
        {#if section === "shortcuts"}
          <button
            type="button"
            class="textbtn reset-all"
            disabled={shortcuts.allDefault || !core.connected || !store.s}
            onclick={() => { shortcuts.pageMessage = ""; shortcuts.confirmResetAll = true; }}
          >Reset all</button>
        {/if}
      </div>
      <p class="subtitle">{activeSubDef?.subtitle ?? currentSection.subtitle}</p>

      {#if currentSection.subTabs}
        <div class="tabs-wrap">
          <div class="subtabs" role="tablist" aria-label={`${currentSection.title} views`} tabindex="-1" onkeydown={onTabKey}>
            {#each currentSection.subTabs as st (st.id)}
              <button
                type="button"
                role="tab"
                data-tab={st.id}
                aria-selected={activeSub === st.id}
                tabindex={activeSub === st.id ? 0 : -1}
                class:on={activeSub === st.id}
                onclick={() => selectSub(st.id)}
              >{st.label}</button>
            {/each}
          </div>
        </div>
      {/if}
    </header>

    <div class="body" bind:this={body}>
      {#if !core.connected && !engineDown}
        <p class="muted" role="status">Connecting to SPA's engine…</p>
      {:else if !core.connected}
        <div class="callout error" role="alert">
          <span class="glyph" aria-hidden="true">!</span>
          <span>SPA's engine isn't running, so settings can't be changed right now.</span>
          <button class="ghost" onclick={() => core.start()}>Try again</button>
        </div>
      {:else if store.loadError}
        <div class="notice" role="status">
          <Icon name="info" size={16} />
          <span>{store.loadError}</span>
          <button class="ghost" onclick={() => store.load()} disabled={store.dirty}>Retry</button>
        </div>
      {/if}
      {#if !store.s}
        {#if core.connected && !store.loadError}<p class="muted">Loading settings…</p>{/if}
      {:else}
        {#key `${section}:${activeSub ?? ""}`}
          <svelte:boundary onerror={(e) => console.error(e)}>
            {#if section === "start"}
              <StartPage
                {store}
                onopen={(t) => navigate(t)}
                onwelcome={() => { restartWelcome(); welcome = true; }}
                onwhatsnew={() => (whatsNewOpen = true)}
              />
            {:else if section === "shortcuts"}
              <ShortcutsPage {store} />
            {:else if section === "character"}
              {#if activeSub === "appearance"}
                <AppearancePage {store} />
              {:else}
                <CompanionPage {store} onopen={(t) => navigate(t)} />
              {/if}
            {:else if section === "model"}
              {#if activeSub === "effort"}
                <EffortPanel {store} />
              {:else}
                <ModelPage {store} />
              {/if}
            {:else if section === "permissions"}
              {#if activeSub === "tools"}
                <ToolsPage {store} onopen={(t) => navigate(t)} />
              {:else if activeSub === "egress"}
                <EgressPage {store} onopen={(t) => navigate(t)} />
              {:else}
                <FoldersPage {store} />
              {/if}
            {:else if section === "watches"}
              <WatchesPage {store} />
            {:else if section === "capabilities"}
              {#if activeSub === "browser"}
                <BrowserPage {store} />
              {:else if activeSub === "mcp"}
                <McpPage {store} />
              {:else if activeSub === "skills"}
                <SkillsPage {store} />
              {:else}
                <ComputerPage {store} />
              {/if}
            {:else if section === "data"}
              {#if activeSub === "defaults"}
                <DefaultAppsPage {store} />
              {:else if activeSub === "memory"}
                <MemoryPage {store} />
              {:else if activeSub === "activity"}
                <ActivityPage {store} />
              {:else}
                <AboutYouPage {store} />
              {/if}
            {:else if section === "about"}
              <AboutPage {store} onwhatsnew={() => (whatsNewOpen = true)} />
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
      <footer class="savebar" class:dirty={store.dirty} aria-label="Settings changes">
        <div class="feedback">
          {#if store.dirty}
            <b><span class="dirty-dot" aria-hidden="true"></span>Unsaved changes</b>
            {#if store.error || store.conflict}
              <span role="alert">{store.error || "Settings changed in another window. Discard to reload."}</span>
            {/if}
          {:else}
            <span class="saved" role="status"><Icon name="check" size={12} /> {store.toast}</span>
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
{#if whatsNewOpen}
  <WhatsNewModal onclose={closeWhatsNew} onnavigate={(t) => void navigate(t)} />
{/if}
{/if}

<style>
  .settings {
    --inset: clamp(18px, 3vw, 36px);
    display: grid;
    grid-template-columns: clamp(176px, 23vw, 228px) minmax(0, 1fr);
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
    padding: 0 10px;
    border-right: 2px solid var(--night);
  }
  .brand {
    display: flex;
    min-height: 70px;
    align-items: center;
    gap: 11px;
    border-bottom: 2px solid var(--navy-border);
    padding: 0 4px;
  }
  .mascot {
    display: flex; align-items: center; justify-content: center;
    width: 52px; height: 52px; overflow: hidden; flex: none;
    background: var(--navy-2); border: 2px solid var(--navy-border);
  }
  .brand b { display: block; color: var(--gold-soft); font-size: 17px; letter-spacing: .1em; line-height: 1.15; }
  .brand small { display: block; color: #d7ccaf; font-size: 12px; }

  .rail-search {
    display: flex; align-items: center; gap: 7px;
    margin: 10px 2px 4px; padding: 0 8px;
    background: var(--navy-2); border: 2px solid var(--navy-border); color: #c7bca4;
  }
  .rail-search:focus-within { border-color: var(--gold); color: var(--cream); }
  .rail-search input {
    flex: 1; min-width: 0; min-height: 30px !important; padding: 4px 0;
    border: 0; background: transparent; color: var(--cream); font-size: 12px; box-shadow: none;
  }
  .rail-search input::placeholder { color: #b7ad97; }
  .rail-search input:focus { outline: none; box-shadow: none; }

  nav { flex: 1; min-height: 0; overflow-y: auto; padding: 8px 2px 12px; scrollbar-color: #66708a transparent; display: flex; flex-direction: column; gap: 2px; }
  .nav {
    display: flex;
    align-items: center;
    width: 100%;
    min-height: 34px;
    gap: 9px;
    border: 0;
    border-left: 3px solid transparent;
    background: transparent;
    color: var(--cream);
    box-shadow: none;
    padding: 6px 9px;
    text-align: left;
    justify-content: flex-start;
    font-size: 13.5px;
    font-weight: 550;
  }
  .attn { width: 6px; height: 6px; margin-left: auto; background: var(--gold); flex: none; }
  .nav:hover:not(.active) { background: var(--navy-2); box-shadow: none; }
  .nav:active:not(:disabled) { transform: none; }
  .nav:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .nav.active { background: var(--cream); color: var(--navy); border-left-color: var(--gold); font-weight: 700; box-shadow: none; }
  .nav.active :global(svg) { color: var(--navy); }
  .nav.hit { min-height: 40px; }
  .hit-text { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }
  .hit-text b { font-size: 12.5px; color: var(--cream); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hit-text small { font-size: 10.5px; color: #c7bca4; }
  .no-hits { margin: 8px 6px; font-size: 12px; color: #c7bca4; }

  .conn {
    display: flex; align-items: center; justify-content: flex-start; gap: 8px;
    margin: 6px 2px 10px; padding: 8px 10px; min-height: 34px; text-align: left;
    background: var(--navy-2); border: 2px solid var(--navy-border); box-shadow: none;
    color: #e8dec2; font-size: 11.5px; font-weight: 600;
  }
  .conn:hover:not(:disabled) { background: var(--navy-3); border-color: var(--gold); box-shadow: none; }
  .conn:active:not(:disabled) { transform: none; }
  .conn:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }
  .conn-text { flex: 1; min-width: 0; }
  .chev { color: var(--gold-soft); font-size: 14px; line-height: 1; }
  .conn.ok .led { background: var(--ok-bright); }
  .conn.warn .led { background: var(--gold); }
  .conn.bad .led { background: var(--dest); }
  main { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .head { padding: 16px var(--inset) 12px; border-bottom: 2px solid var(--line); background: var(--surface); }
  .head:has(.tabs-wrap) { padding-bottom: 0; }
  h1 { margin: 0; color: var(--navy); font-size: 22px; font-weight: 700; line-height: 1.15; letter-spacing: -.02em; }
  .heading-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; }
  .compact-status { display: none; }
  .reset-all { margin-left: auto; }
  .head p { margin: 4px 0 0; max-width: 68ch; font-size: 12.5px; line-height: 1.5; color: var(--muted); }
  @media (max-height: 599px) {
    .head .subtitle { display: none; }
  }

  /* Tabs are text, not buttons: a filled block always means "your choice", never "where you are". */
  .tabs-wrap {
    position: relative; margin: 10px calc(-1 * var(--inset)) -2px;
    -webkit-mask-image: linear-gradient(90deg, transparent 0, #000 16px, #000 calc(100% - 16px), transparent 100%);
    mask-image: linear-gradient(90deg, transparent 0, #000 16px, #000 calc(100% - 16px), transparent 100%);
  }
  .subtabs {
    display: flex; flex-wrap: nowrap; gap: 4px; overflow-x: auto; scrollbar-width: none;
    padding: 0 var(--inset);
  }
  .subtabs::-webkit-scrollbar { display: none; }
  .subtabs:focus { outline: none; }
  .subtabs button {
    flex: none; position: relative; min-height: 36px !important; padding: 6px 10px 8px;
    border: 0; background: transparent; box-shadow: none; color: var(--muted);
    font-size: 13.5px; font-weight: 650; white-space: nowrap;
  }
  .subtabs button::after {
    content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: transparent;
  }
  .subtabs button:hover:not(.on) { background: var(--cream); box-shadow: none; color: var(--navy); }
  .subtabs button:active:not(:disabled) { transform: none; }
  .subtabs button:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .subtabs button.on { color: var(--navy); }
  .subtabs button.on::after { background: var(--gold); }

  .body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 16px var(--inset) 24px; display: flex; flex-direction: column; gap: 16px; container: page / inline-size; }
  .body > :global(*) { flex: none; max-width: 760px; }
  .body :global(.anchor-flash) { outline: 2px solid var(--gold); outline-offset: -2px; animation: anchor-fade 1.2s steps(6) forwards; }
  @keyframes anchor-fade { 0%, 70% { outline-color: var(--gold); } 100% { outline-color: transparent; } }
  @media (prefers-reduced-motion: reduce) {
    .body :global(.anchor-flash) { animation: none; }
  }
  .notice { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 12px 14px; border: 2px solid var(--line-strong); background: var(--cream); overflow-wrap: anywhere; font-size: 13px; }
  .crash { border-color: var(--dest); }
  .crash p { margin: 6px 0 10px; font-size: 13px; }
  .savebar {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-height: 58px;
    padding: 9px var(--inset); background: var(--surface);
    border-top: 2px solid var(--line);
    box-shadow: 0 -2px 0 rgba(18, 26, 44, 0.06);
  }
  .savebar.dirty { border-top-color: var(--gold); background: var(--surface-raised); }
  .feedback { display: grid; gap: 2px; flex: 1 1 160px; font-size: 13px; }
  .feedback b { display: inline-flex; align-items: center; gap: 7px; color: var(--navy); }
  .dirty-dot { width: 8px; height: 8px; background: var(--gold); flex: none; }
  .feedback span[role="alert"] { color: var(--dest); font-size: 12.5px; }
  .saved { display: inline-flex; align-items: center; gap: 6px; color: var(--ok); font-weight: 650; }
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
