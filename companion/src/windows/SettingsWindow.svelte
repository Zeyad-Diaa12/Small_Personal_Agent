<script lang="ts">
  // The settings window: 9 sections, sub-tabs, the sidebar search (its key is the
  // `search_settings` shortcut, ADR-0062), page header, current page, and save bar. Only the
  // user changes settings here (ADR-0012 §7).
  import { onMount, tick } from "svelte";
  import { core } from "../core/client.svelte";
  import Sprite from "../features/character/Sprite.svelte";
  import "../features/settings/form.css";
  import { createDebouncedAction } from "../features/settings/mcp/mcpLogic";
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
  let section = $state<SectionId>("companion");
  let expanded = $state<SectionId | null>("companion");
  let subTabs = $state<Record<string, string>>({
    companion: "behavior",
    model: "models",
    desktop: "computer",
    integrations: "mcp",
    safety: "folders",
    profile: "you",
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
    const def = SECTION_MAP[section];
    expanded = def.subTabs ? section : null;
    const sub = explicitSub ?? resolved.sub;
    if (sub && def.subTabs?.some((st) => st.id === sub)) {
      subTabs[section] = sub;
    }
    selected = true;
    search = "";
    const anchor = explicitAnchor ?? resolved.anchor;
    store.anchor = anchor ?? null;
    await tick();
    body?.scrollTo({ top: 0 });
    if (anchor) void showAnchor(anchor);
  }

  function onSectionClick(id: SectionId): void {
    const def = SECTION_MAP[id];
    if (def.subTabs && section === id) {
      expanded = expanded === id ? null : id;
      return;
    }
    void navigate(id, def.subTabs ? (subTabs[id] ?? def.subTabs[0].id) : undefined);
  }

  async function selectSub(secId: SectionId, subId: string): Promise<void> {
    section = secId;
    expanded = secId;
    subTabs[secId] = subId;
    selected = true;
    await tick();
    body?.scrollTo({ top: 0 });
  }

  function onCompactChange(value: string): void {
    const [secId, subId] = value.split(":", 2);
    if (subId) void selectSub(secId as SectionId, subId);
    else void navigate(secId as SectionId);
  }

  /** Scroll to a row and outline it in gold for 1.2s (search hits and deep links). */
  async function showAnchor(anchor: string): Promise<void> {
    await tick();
    await new Promise((r) => requestAnimationFrame(r));
    const row = body?.querySelector<HTMLElement>(`[data-anchor="${CSS.escape(anchor)}"]`);
    if (!row) return;
    // A row taller than the page starts at its top, so its name stays in view.
    row.scrollIntoView({ block: row.offsetHeight > (body?.clientHeight ?? 0) ? "start" : "center" });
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
    // The settings and the tool list are loaded here only, for every page.
    let announced: string | null = null;
    let wantTools = false;
    const flushEvents = createDebouncedAction(() => {
      const revision = announced;
      const doTools = wantTools;
      announced = null;
      wantTools = false;
      if (revision !== null) void store.refresh(revision);
      if (doTools) void store.loadTools().catch(() => {});
    }, 450);
    const off = core.onEvent((m, p) => {
      if (m === "settings.changed") {
        announced = String(p?.revision ?? "");
        wantTools = true;
        flushEvents.schedule();
      } else if (m === "mcp.connected" || m === "mcp.tools_changed" || m === "mcp.error") {
        wantTools = true;
        flushEvents.schedule();
      }
    });
    return () => {
      flushEvents.cancel();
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
          {@const isOpen = Boolean(sec.subTabs && expanded === sec.id)}
          {@const hasBrokenShortcut = sec.id === "companion" && shortcuts.broken.length > 0}
          <div class="nav-group">
            <button
              type="button"
              class="nav"
              class:active={section === sec.id && !isOpen}
              class:group-open={section === sec.id && isOpen}
              aria-expanded={sec.subTabs ? isOpen : undefined}
              aria-current={!sec.subTabs && section === sec.id ? "page" : undefined}
              onclick={() => onSectionClick(sec.id)}
            >
              <Icon name={sec.icon} size={15} />
              <span class="nav-label">{sec.label}</span>
              {#if hasBrokenShortcut && !isOpen}
                <span class="attn" title="A shortcut isn't working" aria-label="A shortcut isn't working"></span>
              {/if}
              {#if sec.subTabs}
                <span class="disclosure" class:open={isOpen} aria-hidden="true">
                  <Icon name="chevron" size={9} />
                </span>
              {/if}
            </button>
            {#if sec.subTabs && isOpen}
              <div class="sub-list" role="group" aria-label={`${sec.label} sub-sections`}>
                {#each sec.subTabs as st (st.id)}
                  {@const subActive = section === sec.id && activeSub === st.id}
                  <button
                    type="button"
                    class="sub-nav"
                    class:active={subActive}
                    aria-current={subActive ? "page" : undefined}
                    onclick={() => selectSub(sec.id, st.id)}
                  >
                    <Icon name={st.icon} size={13} />
                    <span class="sub-label">{st.label}</span>
                    {#if sec.id === "companion" && st.id === "shortcuts" && shortcuts.broken.length}
                      <span class="attn" title="A shortcut isn't working" aria-label="A shortcut isn't working"></span>
                    {/if}
                  </button>
                {/each}
              </div>
            {/if}
          </div>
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
        <select
          value={activeSub ? `${section}:${activeSub}` : section}
          onchange={(e) => onCompactChange(e.currentTarget.value)}
        >
          {#each SECTIONS as sec (sec.id)}
            {#if sec.subTabs}
              <optgroup label={sec.label}>
                {#each sec.subTabs as st (st.id)}
                  <option value={`${sec.id}:${st.id}`}>{st.label}</option>
                {/each}
              </optgroup>
            {:else}
              <option value={sec.id}>{sec.label}</option>
            {/if}
          {/each}
        </select>
      </label>
      {#if activeSubDef}
        <span class="crumb">{currentSection.label}</span>
      {/if}
      <div class="heading-row">
        <h1>{activeSubDef?.label ?? currentSection.title}</h1>
        <span class="compact-status" class:ok={statusOk}>
          <span class="led" aria-hidden="true"></span>{status}
        </span>
        {#if section === "companion" && activeSub === "shortcuts"}
          <button
            type="button"
            class="textbtn reset-all"
            disabled={shortcuts.allDefault || !core.connected || !store.s}
            onclick={() => { shortcuts.pageMessage = ""; shortcuts.confirmResetAll = true; }}
          >Reset all</button>
        {/if}
      </div>
      <p class="subtitle">{activeSubDef?.subtitle ?? currentSection.subtitle}</p>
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
            {:else if section === "companion"}
              {#if activeSub === "appearance"}
                <AppearancePage {store} />
              {:else if activeSub === "shortcuts"}
                <ShortcutsPage {store} />
              {:else}
                <CompanionPage {store} onopen={(t) => navigate(t)} />
              {/if}
            {:else if section === "model"}
              {#if activeSub === "effort"}
                <EffortPanel {store} />
              {:else}
                <ModelPage {store} />
              {/if}
            {:else if section === "desktop"}
              {#if activeSub === "browser"}
                <BrowserPage {store} />
              {:else if activeSub === "defaults"}
                <DefaultAppsPage {store} />
              {:else}
                <ComputerPage {store} />
              {/if}
            {:else if section === "integrations"}
              {#if activeSub === "skills"}
                <SkillsPage {store} />
              {:else}
                <McpPage {store} />
              {/if}
            {:else if section === "watches"}
              <WatchesPage {store} />
            {:else if section === "safety"}
              {#if activeSub === "tools"}
                <ToolsPage {store} onopen={(t) => navigate(t)} />
              {:else if activeSub === "egress"}
                <EgressPage {store} onopen={(t) => navigate(t)} />
              {:else if activeSub === "activity"}
                <ActivityPage {store} />
              {:else}
                <FoldersPage {store} />
              {/if}
            {:else if section === "profile"}
              {#if activeSub === "memory"}
                <MemoryPage {store} />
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
    grid-template-columns: clamp(202px, 24vw, 246px) minmax(0, 1fr);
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

  nav { flex: 1; min-height: 0; overflow-y: auto; padding: 8px 2px 12px; scrollbar-color: #66708a transparent; display: flex; flex-direction: column; gap: 3px; }
  .nav-group { display: flex; flex-direction: column; gap: 2px; }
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
    font-size: 13px;
    font-weight: 560;
  }
  .nav-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .disclosure {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: #9e9682;
    transform: rotate(-90deg);
    transition: transform 0.14s ease, color 0.14s ease;
    flex: none;
  }
  .disclosure.open { transform: rotate(0deg); color: var(--gold-soft); }
  .attn { width: 6px; height: 6px; margin-left: auto; background: var(--gold); flex: none; }
  .nav:hover:not(.active) { background: var(--navy-2); box-shadow: none; }
  .nav:active:not(:disabled) { transform: none; }
  .nav:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .nav.group-open {
    background: rgba(247, 241, 223, 0.08);
    color: var(--gold-soft);
    border-left-color: var(--gold);
    font-weight: 680;
  }
  .nav.group-open :global(svg) { color: var(--gold-soft); }
  .nav.active { background: var(--cream); color: var(--navy); border-left-color: var(--gold); font-weight: 700; box-shadow: none; }
  .nav.active :global(svg) { color: var(--navy); }
  .nav.active .disclosure { color: var(--navy); }

  /* Indented, slightly dimmer sub-tabs with individual icons and a subtle tree guide line. */
  .sub-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 1px 0 4px 16px;
    padding-left: 8px;
    border-left: 1px solid var(--navy-border);
  }
  .sub-nav {
    display: flex;
    align-items: center;
    width: 100%;
    min-height: 30px;
    gap: 8px;
    border: 0;
    background: transparent;
    color: #b7ad96;
    box-shadow: none;
    padding: 5px 8px;
    text-align: left;
    justify-content: flex-start;
    font-size: 12.25px;
    font-weight: 500;
  }
  .sub-nav :global(svg) { opacity: 0.78; flex: none; }
  .sub-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub-nav:hover:not(.active) { background: var(--navy-2); color: var(--cream); box-shadow: none; }
  .sub-nav:hover:not(.active) :global(svg) { opacity: 0.96; }
  .sub-nav:active:not(:disabled) { transform: none; }
  .sub-nav:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .sub-nav.active {
    background: var(--cream);
    color: var(--navy);
    font-weight: 700;
    box-shadow: none;
  }
  .sub-nav.active :global(svg) { color: var(--navy); opacity: 1; }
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
  .head { padding: 14px var(--inset) 12px; border-bottom: 2px solid var(--line); background: var(--surface); }
  .crumb {
    display: block;
    margin-bottom: 2px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--muted);
  }
  h1 { margin: 0; color: var(--navy); font-size: 22px; font-weight: 700; line-height: 1.15; letter-spacing: -.02em; }
  .heading-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; }
  .compact-status { display: none; }
  .reset-all { margin-left: auto; }
  .head p { margin: 4px 0 0; max-width: 68ch; font-size: 12.5px; line-height: 1.5; color: var(--muted); }
  @media (max-height: 599px) {
    .head .subtitle { display: none; }
  }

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
