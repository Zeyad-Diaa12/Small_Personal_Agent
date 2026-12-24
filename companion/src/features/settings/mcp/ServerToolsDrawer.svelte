<script lang="ts">
  // Expandable drawer listing the tools exposed by a connected MCP server.
  import Icon from "../../../ui/Icon.svelte";
  import { filterTools, toolParams } from "./mcpLogic";

  let {
    serverId,
    serverName,
    mcpState,
    tools,
    filter,
    onFilterChange,
    onHide,
    onRefresh,
  }: {
    serverId: string;
    serverName: string;
    mcpState: any;
    tools: any[];
    filter: string;
    onFilterChange: (value: string) => void;
    onHide: () => void;
    onRefresh: () => void;
  } = $props();

  const visibleTools = $derived(filterTools(tools, filter));
</script>

<div class="tools-drawer" id={`mcp-tools-${serverId}`}>
  <div class="tools-drawer-head">
    <b>Tools ({visibleTools.length}{visibleTools.length !== tools.length ? ` of ${tools.length}` : ""})</b>
    {#if tools.length > 5}
      <div class="search-box tools-search">
        <Icon name="search" size={12} />
        <input
          type="search"
          placeholder="Filter tools…"
          aria-label={`Filter tools for ${serverName}`}
          value={filter}
          oninput={(e) => onFilterChange(e.currentTarget.value)}
        />
      </div>
    {/if}
    <button type="button" class="ghost small-btn" onclick={onHide}>Hide</button>
  </div>
  {#if tools.length === 0}
    <p class="note">
      {mcpState?.state === "reconnecting" ? "Reconnecting to server…" : "No tools loaded yet."}
      <button type="button" class="textbtn" onclick={onRefresh}>Refresh</button>
    </p>
  {:else if visibleTools.length === 0}
    <p class="note">No tools match "{filter}".</p>
  {:else}
    <ul class="tools-list">
      {#each visibleTools as tool (tool.name)}
        {@const params = toolParams(tool)}
        <li class="tool-item" class:disabled={!tool.enabled}>
          <div class="tool-head">
            <code class="tool-name">{tool.remote_name || tool.name}</code>
            <div class="tool-badges">
              {#if !tool.enabled}
                <span class="chip">Off</span>
              {:else if tool.always_allow}
                <span class="chip ok">Never ask</span>
              {/if}
            </div>
          </div>
          {#if tool.description}
            <p class="tool-desc">{tool.description}</p>
          {/if}
          {#if params.length > 0}
            <div class="tool-params" aria-label="Parameters">
              {#each params as param (param.name)}
                <span class="param-pill" class:req={param.required} title={param.description || param.type}>
                  <code>{param.name}{param.required ? "*" : ""}</code>
                  <span class="ptype">{param.type}</span>
                </span>
              {/each}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .tools-drawer {
    margin-top: 10px; padding: 12px 14px;
    background: var(--paper); border: 2px solid var(--line-strong);
  }
  .tools-drawer-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    margin-bottom: 10px;
  }
  .tools-drawer-head b { font-size: 13px; color: var(--navy); }
  .search-box {
    display: flex; align-items: center; gap: 8px; flex: 1 1 240px; min-width: 0;
    padding: 0 10px; background: var(--surface-raised); border: 2px solid var(--line-strong); color: var(--muted);
  }
  .search-box:focus-within { border-color: var(--navy); color: var(--navy); }
  .search-box input {
    flex: 1; min-width: 0; border: 0; background: transparent; padding: 6px 0;
    box-shadow: none; color: var(--ink); font-size: 13px;
  }
  .search-box input:focus { outline: none; box-shadow: none; }
  .tools-search { flex: 1 1 180px; max-width: 280px; }
  .tools-search input { padding: 4px 0; font-size: 12.5px; }
  .small-btn { min-height: 26px !important; padding: 2px 10px; font-size: 12px; }
  .tools-list {
    list-style: none; margin: 0; padding: 0;
    display: grid; gap: 8px;
    max-height: 360px; overflow-y: auto;
  }
  .tool-item {
    padding: 9px 11px; background: var(--surface-raised); border: 2px solid var(--line);
    display: flex; flex-direction: column; gap: 5px;
  }
  .tool-item.disabled { opacity: 0.65; }
  .tool-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .tool-name { font-size: 12.5px; font-weight: 700; color: var(--navy); overflow-wrap: anywhere; }
  .tool-badges { display: flex; align-items: center; gap: 6px; }
  .tool-desc { margin: 0; font-size: 12px; line-height: 1.45; color: var(--ink); white-space: pre-line; }
  .tool-params { display: flex; flex-wrap: wrap; gap: 5px; padding-top: 2px; }
  .param-pill {
    display: inline-flex; align-items: baseline; gap: 4px;
    padding: 1px 6px; font-size: 11px;
    background: var(--cream); border: 1px solid var(--line-strong); color: var(--navy);
  }
  .param-pill.req { border-color: var(--navy); background: var(--gold-soft); }
  .param-pill code { font-size: 11px; font-weight: 650; }
  .ptype { color: var(--muted); font-size: 10.5px; }
</style>
