<script lang="ts">
  // The user's MCP servers and their connection state.
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const coreState = $derived(store.coreState);
</script>

{#each s.mcp_servers as m, i}
  {@const st = coreState?.mcp?.[m.name]}
  <section class="panel">
    <div class="panel-top">
      <h2><Icon name="plug" size={14} /> {m.name || "New server"}</h2>
      <span class="chip {st?.state ?? 'idle'}">{st?.state ?? "not started"}</span>
    </div>
    <div class="grid">
      <label>Name<input bind:value={m.name} /></label>
      <div class="inline"><Switch on={m.enabled} set={(v) => (m.enabled = v)} label="Enabled" /><span>Enabled</span></div>
      <div class="inline span2">
        <Switch on={m.trusted_for_auto} set={(v) => (m.trusted_for_auto = v)} label="Trusted in Auto mode" />
        <span>Trusted in Auto mode <small>its tools have no risk level, so Auto mode asks before them unless you trust this server</small></span>
      </div>
      <label class="span2">Command (stdio)<input bind:value={m.command} placeholder="npx" /></label>
      <label class="span2">Arguments <small>one per line</small>
        <textarea rows="2" value={m.args.join("\n")} oninput={(e) => (m.args = e.currentTarget.value.split("\n").filter(Boolean))}></textarea></label>
      <label class="span2">…or URL <small>streamable HTTP on this computer</small><input bind:value={m.url} placeholder="http://127.0.0.1:3000/mcp" /></label>
    </div>
    {#if st?.detail}<p class="note">{st.detail}</p>{/if}
    <div class="row-end"><button class="ghost" onclick={() => s.mcp_servers.splice(i, 1)}><Icon name="trash" size={12} /> Remove</button></div>
  </section>
{:else}
  <section class="panel empty">No MCP servers yet.</section>
{/each}
<button onclick={() => s.mcp_servers.push({ name: `server${s.mcp_servers.length + 1}`, command: "", args: [], url: "", enabled: true, trusted_for_auto: false })}><Icon name="plus" size={12} /> Add server</button>

<style>
  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); }
  .chip.connected { background: #e3f1e5; color: var(--ok); }
  .chip.error { background: #fbe9e5; color: var(--dest); }
</style>
