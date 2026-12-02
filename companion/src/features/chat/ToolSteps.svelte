<script lang="ts">
  // Consecutive tool steps, shown together as one small timeline.
  import type { ChatItem } from "../../core/types";
  import Dots from "../../ui/Dots.svelte";
  import Icon from "../../ui/Icon.svelte";
  import { label, tailOf } from "./format";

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
      {#if item.detail}<span class="arg">{tailOf(item.detail)}</span>{/if}
    </li>
  {/each}
</ol>

<style>
  .steps { list-style: none; margin: 0; padding: 2px 0 2px 2px; display: flex; flex-direction: column; gap: 6px; position: relative; align-self: stretch; min-width: 0; }
  .steps::before { content: ""; position: absolute; left: 9px; top: 10px; bottom: 10px; width: 2px; background: var(--line); }
  .step { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); min-width: 0; max-width: 100%; position: relative; }
  .mark {
    display: grid; place-items: center; width: 16px; height: 16px; flex: none; background: var(--paper);
    box-shadow: inset 0 0 0 2px var(--line); color: var(--muted);
  }
  .step.ok .mark { color: #fff; background: var(--ok); box-shadow: none; }
  .step.failed .mark { color: #fff; background: var(--dest); box-shadow: none; }
  .step.running .mark { color: var(--navy); box-shadow: inset 0 0 0 2px var(--navy); }
  .step.failed { color: #6e2a1f; }
  .name { font-weight: 700; color: var(--ink); flex: none; min-width: 0; max-width: 65%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name::first-letter { text-transform: uppercase; }
  .arg { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 0 1 auto; min-width: 2ch; padding: 1px 6px; background: rgba(31, 42, 68, 0.06); }
</style>
