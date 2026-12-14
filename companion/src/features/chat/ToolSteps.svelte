<script lang="ts">
  // Consecutive tool steps, shown together as one small timeline, with Adaptive Effort badges (ADR-0056).
  import type { ChatItem } from "../../core/types";
  import Dots from "../../ui/Dots.svelte";
  import Icon from "../../ui/Icon.svelte";
  import { headOf, label, tailOf } from "./format";

  let { items }: { items: ChatItem[] } = $props();
</script>

<ol class="steps">
  {#each items as item}
    <li class="step {item.status}" title={item.detail}>
      <span class="mark">
        {#if item.status === "running"}<Dots size={2} gap={1} />
        {:else if item.status === "failed"}<Icon name="cross" size={11} />
        {:else}<Icon name="check" size={11} />{/if}
      </span>
      <span class="name">{label(item.text)}</span>
      {#if (item.effort_rung ?? 0) > 0}
        <span class="effort-badge" title={`Adaptive effort escalated (rung ${item.effort_rung})`}>
          <Icon name="bolt" size={9} /> Deep
        </span>
      {/if}
      {#if item.detail}<span class="arg">{item.status === "failed" ? headOf(item.detail) : tailOf(item.detail)}</span>{/if}
    </li>
  {/each}
</ol>

<style>
  .steps {
    list-style: none; margin: 0; padding: 7px 10px; display: flex; flex-direction: column; gap: 6px;
    position: relative; align-self: stretch; min-width: 0;
    background: var(--surface); border: 2px solid var(--cream);
  }
  .steps::before { content: ""; position: absolute; left: 17px; top: 15px; bottom: 15px; width: 2px; background: var(--line); }
  .step { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); min-width: 0; max-width: 100%; position: relative; }
  .mark {
    display: grid; place-items: center; width: 16px; height: 16px; flex: none; background: var(--surface-raised);
    box-shadow: inset 0 0 0 2px var(--line); color: var(--muted);
  }
  .step.ok .mark { color: #fff; background: var(--ok); box-shadow: none; }
  .step.failed .mark { color: #fff; background: var(--dest); box-shadow: none; }
  .step.running .mark { color: var(--navy); box-shadow: inset 0 0 0 2px var(--navy); }
  .step.failed { color: var(--dest-ink); }
  .name { font-weight: 700; color: var(--ink); flex: none; min-width: 0; max-width: 55%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name::first-letter { text-transform: uppercase; }
  .effort-badge {
    display: inline-flex; align-items: center; gap: 2px; flex: none;
    padding: 0 5px; font-size: 9.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em;
    background: var(--warn-soft); border: 1px solid var(--gold); color: var(--warn-ink);
  }
  .arg { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 0 1 auto; min-width: 2ch; padding: 1px 6px; background: var(--surface-raised); border: 1px solid var(--line); color: var(--navy); }
</style>
