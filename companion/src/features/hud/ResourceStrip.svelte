<script lang="ts">
  // Live RAM / VRAM / Standby resource strip (ADR-0058).
  // Polls `runtime.resources` every 2s ONLY while mounted and active (0% polling when closed).
  import { core } from "../../core/client.svelte";
  import type { ResourceSnapshot } from "../../core/types";

  let { active = true }: { active?: boolean } = $props();

  let snap = $state<ResourceSnapshot | null>(null);

  // A figure that could not be read shows as a dash, never as 0 MB.
  const fmtMb = (v: number | null | undefined) => {
    if (typeof v !== "number" || !Number.isFinite(v)) return "—";
    return v >= 1024 ? `${(v / 1024).toFixed(1)} GB` : `${Math.round(v)} MB`;
  };

  $effect(() => {
    if (!active || !core.connected) return;
    let alive = true;
    let timer: ReturnType<typeof setInterval> | null = null;

    const poll = async () => {
      if (!alive || document.hidden) return;
      try {
        const res = await core.getResources();
        if (alive) snap = res;
      } catch {
        /* backend may still be starting or not support runtime.resources yet */
      }
    };

    const start = () => {
      if (timer !== null) return;
      void poll();
      timer = setInterval(() => void poll(), 2000);
    };

    const stop = () => {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };

    const onVisibility = () => {
      if (document.hidden) stop();
      else start();
    };

    document.addEventListener("visibilitychange", onVisibility);
    if (!document.hidden) start();

    return () => {
      alive = false;
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  });

  // Events are current; the poll can be up to 2 s old.
  const modelState = $derived(core.model.state ?? snap?.model_state);
  const badgeText = $derived(
    modelState === "standby"
      ? "Standby"
      : modelState === "warming" || modelState === "starting"
        ? "Warming"
        : modelState === "ready"
          ? "Warm"
          : modelState,
  );
</script>

<!-- A plain group: only the model state is announced, not the figures every 2 s. -->
<div class="res" role="group" aria-label="Memory and model status">
  <span class="pill" role="status" class:standby={modelState === "standby"} class:warm={modelState === "ready"} class:warming={modelState === "warming" || modelState === "starting"}>
    <i></i>{badgeText}
  </span>
  {#if snap}
    <span class="metric" title={`SPA's core: ${fmtMb(snap.core_mb)} · Model: ${fmtMb(snap.llama_mb)}`}>
      Core <b>{fmtMb(snap.core_mb)}</b>
    </span>
    <span class="sep" aria-hidden="true">·</span>
    <span class="metric">
      Model <b>{fmtMb(snap.llama_mb)}</b>
    </span>
    {#if snap.vram_total_mb !== null && snap.vram_total_mb > 0}
      <span class="sep" aria-hidden="true">·</span>
      <span class="metric" title={`Graphics memory in use by all apps: ${fmtMb(snap.vram_used_mb)} of ${fmtMb(snap.vram_total_mb)}`}>
        GPU (all apps) <b>{fmtMb(snap.vram_used_mb)}</b>/{fmtMb(snap.vram_total_mb)}
      </span>
    {/if}
  {:else}
    <span class="metric muted">{core.connected ? "Reading memory…" : "Offline"}</span>
  {/if}
</div>

<style>
  .res {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 5px;
    padding: 5px 9px;
    background: var(--cream);
    border-bottom: 2px solid var(--line);
    font-size: 11px;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    border: 1px solid var(--line-strong);
    background: var(--surface-raised);
    color: var(--muted);
  }
  .pill i {
    width: 6px;
    height: 6px;
    background: var(--placeholder);
  }
  .pill.warm {
    background: var(--ok-soft);
    border-color: var(--ok);
    color: var(--ok);
  }
  .pill.warm i {
    background: var(--ok);
  }
  .pill.warming {
    background: var(--warn-soft);
    border-color: var(--gold);
    color: var(--warn-ink);
  }
  .pill.warming i {
    background: var(--gold);
  }
  .pill.standby {
    background: var(--paper);
    border-color: var(--navy-border);
    color: var(--navy);
  }
  .pill.standby i {
    background: var(--navy-border);
  }
  .metric {
    white-space: nowrap;
  }
  .metric b {
    font-weight: 750;
    color: var(--navy);
  }
  .metric.muted {
    color: var(--muted);
  }
  .sep {
    color: var(--line-strong);
  }
</style>
