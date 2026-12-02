<script lang="ts">
  // Computer use through cua-driver (ADR-0026): install state, privacy checks, on/off.
  // SPA never installs or updates cua-driver; the user does, with its own installer.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  type Status = {
    installed: boolean;
    version?: string;
    telemetry?: "enabled" | "disabled" | "unknown";
    error?: string;
    enabled: boolean;
    connection: { state: string; tools?: number; detail?: string };
  };
  let status = $state<Status | null>(null);
  let checking = $state(false);

  async function refresh(): Promise<void> {
    checking = true;
    try {
      status = await core.request("computer.status");
    } catch {
      status = null;
    } finally {
      checking = false;
    }
  }

  onMount(() => {
    refresh();
    return core.onEvent((m, p: any) => {
      if (m === "settings.changed" || ((m === "mcp.connected" || m === "mcp.error") && p?.server === "computer")) refresh();
    });
  });

  const conn = $derived(status?.connection);
  const telemetryOff = $derived(status?.telemetry === "disabled");
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Use app windows</b>
      <small>SPA reads windows as text, never as screenshots. Clicks and typing ask you first, unless you allow them for the current task.</small>
    </div>
    <Switch on={s.computer_use} set={(v) => (s.computer_use = v)} label="Use app windows" disabled={!status?.installed && !s.computer_use} />
  </div>
  <div class="field">
    <div class="lbl"><b>cua-driver</b><small>The open-source program that reads and drives windows.</small></div>
    {#if !status}
      <span class="chip">{checking ? "checking…" : "unknown"}</span>
    {:else if status.installed}
      <span class="chip ok">installed{status.version ? ` · ${status.version}` : ""}</span>
    {:else}
      <span class="chip warn">not installed</span>
    {/if}
  </div>
  {#if status?.installed}
    <div class="field">
      <div class="lbl"><b>Telemetry</b><small>SPA turns it off, and update checks too, every time it starts cua-driver. If it can't confirm that, computer use stays off.</small></div>
      <span class="chip" class:ok={telemetryOff} class:bad={!telemetryOff}>{telemetryOff ? "off" : status.telemetry ?? "unknown"}</span>
    </div>
    <div class="field">
      <div class="lbl"><b>Connection</b><small>{conn?.state === "connected" ? `${conn.tools} window tools offered to the model.` : conn?.state === "error" ? "Could not start:" : "Starts after you turn it on and save."}</small></div>
      <span class="chip" class:ok={conn?.state === "connected"} class:bad={conn?.state === "error"}>{conn?.state ?? "off"}</span>
    </div>
  {/if}
  {#if conn?.detail}<p class="note err">{conn.detail}</p>{/if}
  {#if status?.error}<p class="note err">{status.error}</p>{/if}
  <div class="row-end">
    <button class="ghost" onclick={refresh} disabled={checking}><Icon name="refresh" size={12} /> {checking ? "Checking…" : "Check again"}</button>
  </div>
</section>

{#if status && !status.installed}
  <section class="panel">
    <h2><Icon name="info" size={14} /> Install cua-driver</h2>
    <p class="note top">
      SPA does not download programs for you. Install cua-driver yourself from its official project page,
      <code>github.com/trycua/cua</code>, then press <b>Check again</b>. SPA finds it on your PATH or in its usual install folder.
    </p>
  </section>
{/if}

<p class="note">
  What the model can do: list apps and windows, read a window's controls, click, type, scroll, press keys,
  use menus, move windows, and force-quit an app (asks every time). It cannot take screenshots, record the
  screen, or start command shells. Every action is in the activity log.
</p>

<style>
  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); white-space: nowrap; }
  .chip.ok { background: #e3f1e5; color: var(--ok); }
  .chip.warn { background: #fbf1d9; color: #8a5a00; }
  .chip.bad { background: #fbe9e5; color: var(--dest); }
  .note.err { color: var(--dest); }
</style>
