<script lang="ts">
  // The tile in front of an MCP server's name: its bundled icon, or two letters when it has none
  // (ADR-0068). Decorative: the server's name always stands next to it as text.
  import { serverLook } from "./mcpIcons";
  import { initials } from "./mcpMarketplace";

  let {
    name,
    catalogId = null,
    unchecked = false,
  }: { name: string; catalogId?: string | null; unchecked?: boolean } = $props();
  const look = $derived(serverLook(name, catalogId));
</script>

<span class="tile" class:unchecked style:background={look.tile} style:color={look.ink} aria-hidden="true">
  {#if look.icon}
    <svg viewBox="0 0 24 24" width="22" height="22" class={look.icon.kind} focusable="false"><path d={look.icon.path} /></svg>
  {:else}
    {initials(name)}
  {/if}
</span>

<style>
  .tile {
    display: inline-grid; place-items: center; width: 36px; height: 36px; flex: none;
    border: 2px solid var(--line-strong);
    font-size: 12px; font-weight: 800; letter-spacing: 0.04em; line-height: 1;
  }
  .unchecked { border-style: dashed; }
  svg { display: block; }
  .mark { fill: currentColor; }
  .glyph { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
