<script lang="ts">
  // Computer use through cua-driver (ADR-0026): install state, privacy checks, on/off.
  // The installer bundles cua-driver (ADR-0039); SPA never downloads or updates it.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);

  type Status = {
    installed: boolean;
    bundled?: boolean;
    version?: string;
    telemetry?: "enabled" | "disabled" | "unknown";
    error?: string;
    enabled: boolean;
    connection: { state: string; tools?: number; detail?: string };
    offered?: number;
    core?: string[];
    held_back?: Record<string, string>;
    local_apps?: string[];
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
  const held = $derived(Object.entries(status?.held_back ?? {}));
  const pretty = (name: string) => name.replaceAll("_", " ");

  // Apps whose typing never counts as sending (ADR-0027 note). Names are kept the way the
  // core compares them: lower case, without folders or ".exe".
  const appKey = (name: string) =>
    (name.trim().toLowerCase().replaceAll("/", "\\").split("\\").pop() ?? "").replace(/\.exe$/, "").trim();
  let newApp = $state("");
  const newKey = $derived(appKey(newApp));
  const newOk = $derived(
    /^[\p{L}\p{N}_ .+-]{1,64}$/u.test(newKey) &&
      !(s.local_apps ?? []).includes(newKey) &&
      !(status?.local_apps ?? []).includes(newKey),
  );
  function addApp(e: SubmitEvent): void {
    e.preventDefault();
    if (!newOk) return;
    s.local_apps = [...(s.local_apps ?? []), newKey];
    newApp = "";
  }
</script>

<section class="panel">
  <div class="field">
    <div class="lbl">
      <b>Use app windows</b>
      <small>SPA reads windows as text. It looks at a screenshot only if you turn on vision in Model settings, and never saves one. Clicks and typing ask you first in Manual mode.</small>
    </div>
    <Switch on={s.computer_use} set={(v) => (s.computer_use = v)} label="Use app windows" disabled={!status?.installed && !s.computer_use} />
  </div>
  {#if s.computer_use}
    <div class="field">
      <div class="lbl">
        <b>Bring a window forward when needed</b>
        <small>Some controls ignore clicks in the background, such as the tabs of older Windows apps. SPA then clicks for real: the window comes forward for a moment, and your window gets the focus back.</small>
      </div>
      <Switch on={s.computer_foreground !== false} set={(v) => (s.computer_foreground = v)} label="Bring a window forward when needed" />
    </div>
  {/if}
  <div class="field">
    <div class="lbl"><b>cua-driver</b><small>The open-source program that reads and drives windows.</small></div>
    {#if !status}
      <span class="chip">{checking ? "checking…" : "unknown"}</span>
    {:else if status.installed}
      <span class="chip ok">{status.bundled ? "included with SPA" : "installed"}{status.version ? ` · ${status.version}` : ""}</span>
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
      <div class="lbl"><b>Connection</b><small>{conn?.state === "connected" ? `${status.offered ?? conn.tools} tools offered to the model.` : conn?.state === "error" ? "Could not start:" : "Starts after you turn it on and save."}</small></div>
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
      The SPA installer includes cua-driver. If it is missing, reinstall SPA. In a development copy, install
      cua-driver from its official project page, <code>github.com/trycua/cua</code>, then press <b>Check again</b>.
      SPA finds it on your PATH or in its usual install folder.
    </p>
  </section>
{/if}

{#if conn?.state === "connected" && status?.core?.length}
  <section class="panel">
    <h2><Icon name="info" size={14} /> What the model gets</h2>
    <p class="note top">
      Sent on every step, so the model can start right away:
    </p>
    <ul class="tags">
      {#each status.core as name (name)}<li>{pretty(name)}</li>{/each}
    </ul>
    <p class="note">
      The other {Math.max(0, (status.offered ?? 0) - status.core.length)} (browser, screen, clipboard, menus,
      windows, sessions and more) wait in a catalog. The model loads the ones it needs for a task with
      <code>find_tools</code>, which keeps the context small. Running scripts or starting a shell asks you
      every time, in Auto mode too.
    </p>
  </section>
{/if}

<section class="panel">
  <h2><Icon name="info" size={14} /> Typing into apps</h2>
  <p class="note top">
    Once a chat has read web pages, other apps or the clipboard, typing into an app that can send what it
    is given (a browser, mail, chat) asks first, in Auto mode too. The card names the app and shows the
    text, and you can allow that app for the rest of the task. If SPA can't tell which app it is, it asks
    every time. Typing into the apps below never asks, because what you type there stays on this computer.
  </p>
  {#if status?.local_apps?.length}
    <h3>Built in</h3>
    <ul class="tags">
      {#each status.local_apps as name (name)}<li>{name}</li>{/each}
    </ul>
  {/if}
  <h3>Added by you</h3>
  <ul class="tags">
    {#each s.local_apps ?? [] as name, i (name)}
      <li class="mine">{name}<button class="x" aria-label={`Remove ${name}`} title="Remove" onclick={() => s.local_apps.splice(i, 1)}><Icon name="close" size={10} /></button></li>
    {:else}
      <li class="none">None yet.</li>
    {/each}
  </ul>
  <form class="add" onsubmit={addApp}>
    <input bind:value={newApp} placeholder="obsidian.exe" aria-label="App to treat as local" maxlength="260" />
    <button class="primary" disabled={!newOk}>Add app</button>
  </form>
  <p class="note">Add only apps that keep what you type on this computer. Use the program's file name, as Task Manager shows it.</p>
</section>

{#if held.length}
  <section class="panel">
    <h2><Icon name="info" size={14} /> Held back</h2>
    <p class="note top">cua-driver has these too. SPA never offers them to the model:</p>
    <dl class="held">
      {#each held as [name, why] (name)}
        <div><dt>{pretty(name)}</dt><dd>{why}</dd></div>
      {/each}
    </dl>
  </section>
{/if}

<p class="note">Every action is in the activity log.</p>

<style>
  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); white-space: nowrap; }
  .chip.ok { background: #e3f1e5; color: var(--ok); }
  .chip.warn { background: #fbf1d9; color: #8a5a00; }
  .chip.bad { background: #fbe9e5; color: var(--dest); }
  .note.err { color: var(--dest); }
  .tags { list-style: none; margin: 8px 0 4px; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .tags li { font-size: 12px; padding: 3px 8px; background: var(--cream); color: var(--ink); white-space: nowrap; }
  h3 { margin: 12px 0 0; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
  .tags li.mine { display: inline-flex; align-items: center; gap: 4px; padding-right: 3px; }
  .tags li.none { background: none; color: var(--muted); padding-left: 0; }
  .x { display: inline-grid; place-items: center; width: 18px; height: 18px; padding: 0; border: 0; background: none; color: var(--muted); cursor: pointer; }
  .x:hover, .x:focus-visible { color: var(--dest); }
  .held { margin: 8px 0 0; display: grid; gap: 6px; }
  .held div { display: grid; grid-template-columns: minmax(0, 11em) minmax(0, 1fr); gap: 12px; align-items: baseline; }
  .held dt { font-size: 12px; font-weight: 700; color: var(--ink); overflow-wrap: anywhere; }
  .held dd { margin: 0; font-size: 12px; color: var(--muted); min-width: 0; }
  .held dd::first-letter { text-transform: uppercase; }
  @container page (max-width: 600px) {
    .held div { grid-template-columns: minmax(0, 1fr); gap: 0; }
  }
</style>
