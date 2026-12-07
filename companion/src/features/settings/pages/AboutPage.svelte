<script lang="ts">
  // The kill switch, version info, What's New release highlights, and updates (ADR-0052).
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import { updates } from "../../updates/updates.svelte";
  import { LATEST_RELEASE } from "../../whatsnew/releases";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store, onwhatsnew }: { store: SettingsStore; onwhatsnew?: () => void } = $props();
  const coreState = $derived(store.coreState);
  const s = $derived(store.s);

  onMount(() => {
    void updates.start();
  });

  const found = $derived(updates.status?.version ?? null);
  const progress = $derived(updates.progress);
  const pct = $derived(progress?.total ? Math.floor((100 * progress.done) / progress.total) : null);
  const mb = (n: number) => `${(n / 1e6).toFixed(1)} MB`;
  const when = (d: Date | null) =>
    d ? d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
  const result = $derived.by(() => {
    if (updates.checking) return "Checking…";
    const st = updates.status;
    if (!st) return updates.checkedAt ? "No check yet since SPA started." : "Not checked yet.";
    if (st.error) return "Could not check for updates.";
    return st.version ? `SPA ${st.version} is available.` : `SPA ${st.current} is the newest version.`;
  });
</script>

<section class="panel">
  <div class="field">
    <div class="lbl"><b>Kill switch</b><small>Stops everything at once: the shortcut, the Stop all button, or the tray menu.</small></div>
    <kbd>Ctrl + Alt + Shift + K</kbd>
  </div>
  <div class="field">
    <div class="lbl">
      <b>What's new in v{coreState?.version || LATEST_RELEASE.version}</b>
      <small>{LATEST_RELEASE.headline}</small>
    </div>
    {#if onwhatsnew}
      <button type="button" class="ghost" onclick={onwhatsnew}><Icon name="sparkle" size={12} /> View updates</button>
    {/if}
  </div>
</section>

<section class="panel" aria-labelledby="updates-title">
  <h2 id="updates-title"><Icon name="refresh" size={14} /> Updates</h2>
  {#if s}
    <div class="field">
      <div class="lbl">
        <b>Check for new versions</b>
        <small>Once a day, SPA asks github.com whether a newer version exists. Nothing about you or how you use SPA is sent. SPA never installs one on its own.</small>
      </div>
      <Switch on={s.update_check !== false} set={(v) => (s.update_check = v)} label="Check for new versions" />
    </div>
  {/if}
  <div class="field">
    <div class="lbl" role="status">
      <b>{result}</b>
      <small>{updates.checkedAt ? `Last checked ${when(updates.checkedAt)}.` : "SPA has not checked yet."}</small>
    </div>
    <button class="ghost" onclick={() => updates.check()} disabled={updates.checking || updates.installing}>
      <Icon name="refresh" size={12} /> {updates.checking ? "Checking…" : "Check now"}
    </button>
  </div>
  {#if updates.status?.error && !updates.checking}
    <p class="note err">{updates.status.error}</p>
  {/if}

  {#if found}
    <div class="offer">
      <div class="offer-top">
        <span class="chip dark">New</span>
        <b>SPA {found}</b>
        {#if updates.status?.current}<small>You have {updates.status.current}.</small>{/if}
      </div>
      {#if updates.status?.notes}<p class="notes">{updates.status.notes}</p>{/if}
      {#if progress && progress.state !== "failed"}
        <div class="run" role="status">
          <b>{progress.state === "installing" ? "Installing… SPA restarts by itself." : `Downloading${pct !== null ? ` · ${pct}%` : "…"}`}</b>
          <progress aria-label="Update progress" max="100" value={progress.state === "installing" ? 100 : pct ?? undefined}></progress>
          {#if progress.total}<small>{mb(progress.done)} of {mb(progress.total)}</small>{/if}
        </div>
      {:else}
        <div class="row-end">
          {#if core.busy}<small class="wait">Waits until the running task ends.</small>{/if}
          <button class="primary" onclick={() => updates.install()} disabled={core.busy}>
            <Icon name="download" size={12} /> Install and restart
          </button>
        </div>
        <p class="note">SPA downloads the installer, checks its signature, closes, installs and opens again. Your settings, chats and models stay.</p>
      {/if}
      {#if progress?.state === "failed"}<p class="note err" role="alert">The update did not install: {progress.error}</p>{/if}
    </div>
  {/if}
</section>

<p class="note">SPA {coreState?.version} · local-first, no telemetry. Data folder: <code>{coreState?.data_dir}</code></p>

<style>
  .offer {
    display: grid; gap: 8px; margin-top: 12px; padding: 12px 14px;
    background: var(--warn-soft); border: 2px solid var(--gold); box-shadow: var(--shadow-sm);
  }
  .offer-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .offer-top b { font-size: 14px; color: var(--navy); }
  .offer-top small { color: var(--muted); font-size: 12px; }
  .notes { margin: 0; font-size: 12.5px; line-height: 1.5; color: var(--ink); white-space: pre-line; max-height: 9em; overflow-y: auto; }
  .offer .row-end { margin-top: 0; align-items: center; }
  .wait { color: var(--warn-ink); font-size: 12px; font-weight: 600; }
  .offer .note { margin-top: 0; }
  .run { display: grid; gap: 6px; padding: 10px 12px; background: var(--navy); color: var(--cream); }
  .run b { font-size: 12.5px; font-variant-numeric: tabular-nums; }
  .run progress { width: 100%; height: 12px; accent-color: var(--gold); }
  .run small { color: var(--gold-soft); font-variant-numeric: tabular-nums; }
  .note.err { color: var(--dest); }
</style>
