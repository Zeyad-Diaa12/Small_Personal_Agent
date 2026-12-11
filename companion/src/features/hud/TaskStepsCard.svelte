<script lang="ts">
  // Live running steps, Adaptive Effort status (ADR-0056), and Pause/Resume/Stop controls.
  import { core } from "../../core/client.svelte";
  import Dots from "../../ui/Dots.svelte";
  import { shortcutLabel } from "../../platform/shortcuts.svelte";
  import Icon from "../../ui/Icon.svelte";
  import { headOf, label, tailOf } from "../chat/format";

  const recentSteps = $derived(core.steps.slice(-4));
  const effortDeep = $derived((core.effort?.rung ?? 0) > 0);
  const statusText = $derived(
    core.stopped
      ? "Stopped (kill switch)"
      : core.paused
        ? "Paused"
        : core.model.state === "warming"
          ? "Warming local model…"
          : effortDeep
            ? `Step ${core.effort?.step ?? Math.max(1, core.steps.length)} · Deep thinking`
            : core.status || "Working",
  );
</script>

{#if core.stopped}
  <div class="card stopped" role="status">
    <div class="head">
      <Icon name="stop" size={12} />
      <b>Stopped</b>
      <button type="button" class="primary sm" onclick={() => core.control("agent.resume")}>
        <Icon name="play" size={10} /> Resume
      </button>
    </div>
    <p class="sub">Nothing runs until you resume.</p>
  </div>
{:else if core.busy}
  <section class="card" aria-label="Running task">
    <div class="head">
      <span class="state">
        <Dots size={3} gap={2} />
        <b class:deep={effortDeep}>
          {#if effortDeep}<Icon name="bolt" size={11} />{/if}
          {statusText}
        </b>
      </span>
      <span class="ctrls">
        {#if core.stopping}
          <span class="sub" role="status">Stopping…</span>
        {:else if core.paused}
          <button type="button" class="primary sm" onclick={() => core.control("task.resume")} title="Resume task">
            <Icon name="play" size={10} /> Resume
          </button>
        {:else}
          <button type="button" class="ghost sm" onclick={() => core.control("task.pause")} title="Pause task">
            <Icon name="pause" size={10} /> Pause
          </button>
        {/if}
        <button type="button" class="danger sm" onclick={() => core.control("agent.stop")} title={shortcutLabel("stop_all") ? `Stop all (${shortcutLabel("stop_all")})` : "Stop all"}>
          <Icon name="stop" size={10} /> Stop
        </button>
      </span>
    </div>

    {#if recentSteps.length}
      <ol class="steps">
        {#each recentSteps as st, idx (`${st.step}:${st.tool}:${idx}`)}
          <li class="step {st.status}" title={st.detail}>
            <span class="mark">
              {#if st.status === "running"}<Dots size={2} gap={1} />
              {:else if st.status === "failed"}<Icon name="cross" size={10} />
              {:else}<Icon name="check" size={10} />{/if}
            </span>
            <span class="name">{label(st.tool)}</span>
            {#if (st.effort_rung ?? 0) > 0}
              <span class="rung" title={`Escalated effort (rung ${st.effort_rung})`}>
                <Icon name="bolt" size={9} /> Deep
              </span>
            {/if}
            {#if st.detail}<span class="arg">{st.status === "failed" ? headOf(st.detail, 48) : tailOf(st.detail, 24)}</span>{/if}
          </li>
        {/each}
      </ol>
    {/if}
  </section>
{/if}

<style>
  .card {
    background: var(--surface-raised);
    border: 2px solid var(--navy);
    box-shadow: var(--shadow-sm);
    padding: 8px 10px;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }
  .card.stopped {
    background: var(--dest-soft);
    border-color: var(--dest);
    color: var(--dest-ink);
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    min-width: 0;
  }
  .state {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    font-size: 12px;
    color: var(--navy);
  }
  .state b {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .state b.deep {
    color: var(--warn-ink);
  }
  .state b.deep :global(svg) {
    color: var(--gold);
  }
  .ctrls {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex: none;
  }
  .sm {
    min-height: 24px;
    padding: 2px 7px;
    font-size: 11px;
  }
  .sub {
    margin: 0;
    font-size: 11.5px;
  }
  .steps {
    list-style: none;
    margin: 0;
    padding: 6px 0 0;
    border-top: 2px solid var(--cream);
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .step {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    min-width: 0;
  }
  .mark {
    width: 15px;
    height: 15px;
    flex: none;
    display: grid;
    place-items: center;
    background: var(--surface);
    box-shadow: inset 0 0 0 2px var(--line);
    color: var(--muted);
  }
  .step.ok .mark {
    background: var(--ok);
    color: #fff;
    box-shadow: none;
  }
  .step.failed .mark {
    background: var(--dest);
    color: #fff;
    box-shadow: none;
  }
  .step.running .mark {
    color: var(--navy);
    box-shadow: inset 0 0 0 2px var(--navy);
  }
  .name {
    font-weight: 700;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .name::first-letter {
    text-transform: uppercase;
  }
  .rung {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding: 0 4px;
    font-size: 9.5px;
    font-weight: 800;
    text-transform: uppercase;
    background: var(--warn-soft);
    border: 1px solid var(--gold);
    color: var(--warn-ink);
    flex: none;
  }
  .arg {
    margin-left: auto;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 10.5px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 120px;
  }
</style>
