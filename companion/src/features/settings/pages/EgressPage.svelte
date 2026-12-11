<script lang="ts">
  // "What leaves this PC" — live egress transparency page calling `egress.summary` (ADR-0043, ADR-0060).
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import type { EgressChannel, EgressSummary } from "../../../core/types";
  import Icon from "../../../ui/Icon.svelte";
  import type { Tab } from "../format";
  import type { SettingsStore } from "../store.svelte";

  let {
    store,
    onopen,
  }: {
    store: SettingsStore;
    onopen?: (tab: Tab) => void;
  } = $props();

  let data = $state<EgressSummary | null>(null);
  let loading = $state(false);
  let error = $state("");

  async function load(): Promise<void> {
    if (!core.connected) return;
    loading = true;
    error = "";
    try {
      data = await core.getEgressSummary();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    if (core.connected) void load();
  });

  onMount(() =>
    core.onEvent((m) => {
      if (m === "settings.changed" || m === "cloud.changed" || m === "watch.status") void load();
    }),
  );

  interface CardSpec {
    key: keyof EgressSummary;
    title: string;
    icon: string;
    tab: Tab;
    action: string;
    fallbackOff: string;
  }

  const CARDS: CardSpec[] = [
    {
      key: "cloud",
      title: "Cloud model",
      icon: "cpu",
      tab: "model",
      action: "Model settings",
      fallbackOff: "Off — all thinking runs locally on this PC.",
    },
    {
      key: "page_watches",
      title: "Online page watches",
      icon: "bell",
      tab: "watches",
      action: "Manage watches",
      fallbackOff: "Off — no web pages are polled in the background.",
    },
    {
      key: "remote_mcp",
      title: "Remote MCP servers",
      icon: "plug",
      tab: "mcp",
      action: "MCP servers",
      fallbackOff: "None configured — only local tools are active.",
    },
    {
      key: "browser",
      title: "Browser automation",
      icon: "globe",
      tab: "browser",
      action: "Browser settings",
      fallbackOff: "Off — SPA does not open or read websites.",
    },
    {
      key: "updates",
      title: "In-app update check",
      icon: "download",
      tab: "about",
      action: "About & updates",
      fallbackOff: "Off — SPA does not contact the release feed.",
    },
  ];

  function channelOn(ch: EgressChannel | unknown[] | undefined): boolean {
    if (!ch) return false;
    if (Array.isArray(ch)) return ch.length > 0;
    const obj = ch as EgressChannel & { on?: boolean };
    if (typeof obj.enabled === "boolean") return obj.enabled;
    if (typeof obj.on === "boolean") return obj.on;
    if (typeof obj.active === "boolean") return obj.active;
    if (typeof obj.count === "number") return obj.count > 0;
    return Boolean(obj.provider);
  }

  function channelSummary(spec: CardSpec, ch: EgressChannel | unknown[] | undefined): string {
    if (!ch) return spec.fallbackOff;
    if (Array.isArray(ch)) {
      return ch.length > 0
        ? `${ch.length} active external ${ch.length === 1 ? "source" : "sources"}.`
        : spec.fallbackOff;
    }
    if (ch.summary) return String(ch.summary);
    if (ch.label) return String(ch.label);
    return channelOn(ch) ? "Enabled — may contact external hosts when used." : spec.fallbackOff;
  }

  function channelList(ch: EgressChannel | unknown[] | undefined): string[] {
    if (!ch) return [];
    if (Array.isArray(ch)) {
      return ch.map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object") {
          const rec = item as Record<string, unknown>;
          const name = rec.name ? String(rec.name) : "";
          const dest = rec.host || rec.url || rec.target || "";
          return name && dest ? `${name} (${dest})` : String(name || dest || "");
        }
        return String(item);
      }).filter(Boolean);
    }
    const out: string[] = [];
    if (Array.isArray(ch.destinations)) out.push(...ch.destinations.map(String));
    if (Array.isArray(ch.details)) out.push(...ch.details.map(String));
    return out;
  }

  // Fallback derived view if backend hasn't returned yet
  const anyActive = $derived(
    data
      ? CARDS.some((c) => channelOn(data?.[c.key]))
      : Boolean(store.s?.cloud?.provider || store.s?.browser_use || store.s?.update_check !== false),
  );
</script>

<section class="panel intro">
  <div class="panel-top">
    <h2><Icon name="shield" size={14} /> Network &amp; off-device summary</h2>
    <button type="button" class="ghost" disabled={loading || !core.connected} onclick={load}>
      <Icon name="refresh" size={11} /> {loading ? "Checking…" : "Refresh"}
    </button>
  </div>
  <p class="note top">
    {anyActive
      ? "Every feature that can contact the internet or send data off this PC is listed below. Telemetry and analytics are always off."
      : "Right now nothing leaves this PC. SPA is running completely locally with no external connections."}
  </p>
  {#if error}
    <p class="err" role="alert">{error}</p>
  {/if}
</section>

<div class="cards">
  {#each CARDS as spec (spec.key)}
    {@const ch = data?.[spec.key]}
    {@const on = channelOn(ch)}
    {@const items = channelList(ch)}
    <section class="panel card" class:on>
      <div class="chead">
        <span class="ic"><Icon name={spec.icon} size={14} /></span>
        <div class="ctitle">
          <b>{spec.title}</b>
          <span class="chip" class:warn={on} class:ok={!on}>{on ? "Active" : "Local only"}</span>
        </div>
        {#if onopen}
          <button type="button" class="ghost" onclick={() => onopen(spec.tab)}>{spec.action}</button>
        {/if}
      </div>
      <p class="desc">{channelSummary(spec, ch)}</p>
      {#if items.length}
        <ul class="tags">
          {#each items as dest}
            <li><code>{dest}</code></li>
          {/each}
        </ul>
      {/if}
    </section>
  {/each}
</div>

<style>
  .cards {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .card.on {
    border-color: var(--gold);
  }
  .chead {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .ic {
    width: 30px;
    height: 30px;
    display: grid;
    place-items: center;
    background: var(--cream);
    border: 2px solid var(--line);
    color: var(--navy);
    flex: none;
  }
  .card.on .ic {
    background: var(--warn-soft);
    border-color: var(--gold);
  }
  .ctitle {
    display: flex;
    align-items: center;
    gap: 8px;
    flex: 1;
    min-width: 0;
    flex-wrap: wrap;
  }
  .ctitle b {
    font-size: 14px;
    color: var(--navy);
  }
  .desc {
    margin: 8px 0 0;
    font-size: 12.5px;
    line-height: 1.48;
    color: var(--muted);
  }
  .err {
    margin: 8px 0 0;
    font-size: 12px;
    color: var(--dest);
  }
</style>
