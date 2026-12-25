<script lang="ts">
  // Collapsible turn activity dropdown (Claude / Codex / Antigravity style):
  // groups the model's intermediate thinking notes, tool calls, commands, effort escalations,
  // and memory recalls into one sleek accordion with per-step expandable inputs & outputs.
  import type { ChatItem } from "../../core/types";
  import Dots from "../../ui/Dots.svelte";
  import Icon from "../../ui/Icon.svelte";
  import RichText from "../../ui/RichText.svelte";
  import StepPictures from "./StepPictures.svelte";
  import { effortReasonLabel, formatDuration, formattedArgs, label, speakerLabel, when } from "./format";

  let { items }: { items: ChatItem[] } = $props();

  let open = $state(false);
  let openSteps = $state<Record<number, boolean>>({});

  const runningItem = $derived(
    [...items].reverse().find((i) => i.kind === "tool" && i.status === "running"),
  );
  const isRunning = $derived(Boolean(runningItem));
  const toolItems = $derived(items.filter((i) => i.kind === "tool"));
  const commandCount = $derived(toolItems.filter((i) => i.text === "run_command").length);
  const otherToolCount = $derived(toolItems.length - commandCount);
  const thoughtCount = $derived(items.filter((i) => i.kind === "thought").length);
  const recallCount = $derived(items.filter((i) => i.kind === "recall").length);
  const pictureCount = $derived(toolItems.reduce((sum, i) => sum + (i.pictures?.length ?? 0), 0));
  const failedCount = $derived(toolItems.filter((i) => i.status === "failed").length);
  const maxEffort = $derived(Math.max(0, ...items.map((i) => i.effort_rung ?? 0)));
  const totalMs = $derived(
    toolItems.reduce((sum, i) => sum + (typeof i.duration_ms === "number" ? i.duration_ms : 0), 0),
  );

  const summaryText = $derived.by(() => {
    if (runningItem) {
      const name = runningItem.text === "run_command" ? "command" : label(runningItem.text);
      return runningItem.detail ? `Running ${name}: ${runningItem.detail}` : `Running ${name}…`;
    }
    const parts: string[] = [];
    if (thoughtCount > 0) parts.push("Thought");
    if (commandCount > 0) parts.push(`${commandCount} ${commandCount === 1 ? "command" : "commands"}`);
    if (otherToolCount > 0) {
      if (otherToolCount === 1 && commandCount === 0 && thoughtCount === 0 && recallCount === 0) {
        parts.push(`Used ${label(toolItems[0].text)}`);
      } else {
        parts.push(`${otherToolCount} ${otherToolCount === 1 ? "tool" : "tools"}`);
      }
    }
    if (recallCount > 0) parts.push("recalled chat");
    if (failedCount > 0) parts.push(`${failedCount} failed`);
    return parts.join(" · ") || "Steps";
  });

  const durationBadge = $derived(!isRunning ? formatDuration(totalMs) : "");

  function hasDetails(item: ChatItem): boolean {
    if (item.kind !== "tool") return false;
    return Boolean(
      (item.args && Object.keys(item.args).length) ||
        item.output ||
        item.detail,
    );
  }

  function isStepOpen(index: number, item: ChatItem): boolean {
    if (index in openSteps) return openSteps[index];
    return item.status === "failed";
  }

  function toggleStep(index: number, item: ChatItem): void {
    openSteps[index] = !isStepOpen(index, item);
  }
</script>

<div class="activity" class:open class:running={isRunning} class:has-fail={!isRunning && failedCount > 0}>
  <button
    type="button"
    class="act-head"
    aria-expanded={open}
    onclick={() => (open = !open)}
  >
    <span class="act-mark" aria-hidden="true">
      {#if isRunning}
        <Dots size={2} gap={1} />
      {:else if failedCount > 0}
        <Icon name="warn" size={11} />
      {:else if toolItems.length > 0}
        <Icon name="check" size={11} />
      {:else}
        <Icon name="sparkle" size={11} />
      {/if}
    </span>
    <span class="act-title" title={summaryText}>{summaryText}</span>
    {#if pictureCount > 0}
      <span class="seen" title={pictureCount === 1 ? "Open to see the picture SPA looked at" : "Open to see the pictures SPA looked at"}>
        <Icon name="image" size={11} /> {pictureCount}
      </span>
    {/if}
    {#if maxEffort > 0}
      <span class="effort-badge" title={`Adaptive effort rung ${maxEffort}`}>
        <Icon name="bolt" size={9} /> {maxEffort >= 2 ? "Step-up" : "Deep"}
      </span>
    {/if}
    {#if durationBadge}
      <span class="act-meta">{durationBadge}</span>
    {/if}
    <span class="chev" class:open aria-hidden="true"><Icon name="chevron" size={10} /></span>
  </button>

  {#if open}
    <ol class="timeline">
      {#each items as item, idx (idx)}
        {#if item.kind === "thought"}
          <li class="node thought-node">
            <span class="node-mark thought" aria-hidden="true"><Icon name="sparkle" size={10} /></span>
            <div class="node-body">
              <div class="node-head">
                <span class="node-label">Thinking</span>
                {#if (item.effort_rung ?? 0) > 0}
                  <span class="effort-badge">
                    <Icon name="bolt" size={9} /> {effortReasonLabel(item.effort_reason) || "Deep"}
                  </span>
                {/if}
              </div>
              <div class="thought-text"><RichText text={item.text} /></div>
            </div>
          </li>
        {:else if item.kind === "tool"}
          {@const expandable = hasDetails(item)}
          {@const stepOpen = expandable && isStepOpen(idx, item)}
          {@const isCmd = item.text === "run_command"}
          {@const cmdText = isCmd && typeof item.args?.command === "string" ? item.args.command : ""}
          {@const cmdFolder = isCmd && typeof item.args?.folder === "string" ? item.args.folder : ""}
          {@const argList = !isCmd ? formattedArgs(item.args) : []}
          {@const dur = formatDuration(item.duration_ms)}
          <li class="node tool-node {item.status ?? 'ok'}">
            <span class="node-mark {item.status ?? 'ok'}" aria-hidden="true">
              {#if item.status === "running"}
                <Dots size={2} gap={1} />
              {:else if item.status === "failed"}
                <Icon name="cross" size={10} />
              {:else}
                <Icon name="check" size={10} />
              {/if}
            </span>
            <div class="node-body">
              {#if expandable}
                <button
                  type="button"
                  class="step-btn"
                  aria-expanded={stepOpen}
                  onclick={() => toggleStep(idx, item)}
                >
                  <span class="step-name">{isCmd ? "Run command" : label(item.text)}</span>
                  {#if item.detail}
                    <span class="step-arg" class:cmd={isCmd} title={item.detail}>{isCmd ? `$ ${item.detail}` : item.detail}</span>
                  {/if}
                  {#if (item.effort_rung ?? 0) > 0}
                    <span class="effort-badge" title={effortReasonLabel(item.effort_reason) || "Deep thinking"}>
                      <Icon name="bolt" size={9} /> Deep
                    </span>
                  {/if}
                  {#if dur}<span class="step-dur">{dur}</span>{/if}
                  <span class="step-chev" class:open={stepOpen} aria-hidden="true"><Icon name="chevron" size={9} /></span>
                </button>
              {:else}
                <div class="step-static">
                  <span class="step-name">{isCmd ? "Run command" : label(item.text)}</span>
                  {#if dur}<span class="step-dur">{dur}</span>{/if}
                </div>
              {/if}

              {#if item.pictures?.length}<StepPictures ids={item.pictures} />{/if}

              {#if stepOpen}
                <div class="step-detail">
                  {#if isCmd && cmdText}
                    <div class="detail-block">
                      <span class="detail-label">Command{cmdFolder ? ` · ${cmdFolder}` : ""}</span>
                      <pre class="code-box terminal">$ {cmdText}</pre>
                    </div>
                  {:else if argList.length > 0}
                    <div class="detail-block">
                      <span class="detail-label">Arguments</span>
                      <div class="arg-rows">
                        {#each argList as row}
                          <div class="arg-row" class:multiline={row.multiline}>
                            <span class="arg-k">{row.key}</span>
                            {#if row.multiline}
                              <pre class="code-box">{row.value}</pre>
                            {:else}
                              <code class="arg-v">{row.value}</code>
                            {/if}
                          </div>
                        {/each}
                      </div>
                    </div>
                  {/if}

                  {#if item.output}
                    <div class="detail-block">
                      <span class="detail-label" class:err={item.status === "failed"}>
                        {item.status === "failed" ? "Error" : "Output"}
                      </span>
                      <pre class="code-box" class:err={item.status === "failed"}>{item.output}</pre>
                    </div>
                  {/if}
                </div>
              {/if}
            </div>
          </li>
        {:else if item.kind === "recall"}
          {@const found = item.excerpts ?? []}
          <li class="node recall-node">
            <span class="node-mark recall" aria-hidden="true"><Icon name="search" size={10} /></span>
            <div class="node-body">
              <div class="node-head">
                <span class="node-label">{item.text}</span>
                <span class="step-dur">{found.length ? `${found.length} found` : "no match"}</span>
              </div>
              {#if found.length}
                <ol class="recall-list">
                  {#each found as e}
                    <li class:untrusted={e.untrusted}>
                      <span class="who">{speakerLabel(e.speaker)} · {when(e.time)}</span>
                      <span class="said">{e.text}</span>
                    </li>
                  {/each}
                </ol>
              {/if}
            </div>
          </li>
        {/if}
      {/each}
    </ol>
  {/if}
</div>

<style>
  .activity {
    align-self: stretch;
    min-width: 0;
    background: var(--surface);
    border: 2px solid var(--line);
    box-shadow: 2px 2px 0 rgba(31, 42, 68, 0.06);
  }
  .activity.running {
    border-color: var(--navy);
    background: var(--surface-raised);
  }
  .activity.has-fail {
    border-color: var(--dest);
  }

  .act-head {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    min-height: 34px;
    padding: 6px 10px;
    background: transparent;
    border: 0;
    box-shadow: none;
    color: var(--ink);
    text-align: left;
    font-size: 12px;
    font-weight: 700;
  }
  .act-head:hover {
    background: rgba(31, 42, 68, 0.04);
    box-shadow: none;
  }
  .act-head:focus-visible {
    outline: 2px solid var(--gold);
    outline-offset: -2px;
  }
  .act-mark {
    width: 18px;
    height: 18px;
    flex: none;
    display: grid;
    place-items: center;
    background: var(--ok);
    color: #fff;
  }
  .activity.running .act-mark {
    background: var(--gold-soft);
    color: var(--navy);
    box-shadow: inset 0 0 0 2px var(--navy);
  }
  .activity.has-fail .act-mark {
    background: var(--dest);
    color: #fff;
  }
  .act-title {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--navy);
  }
  .act-meta {
    flex: none;
    font-size: 11px;
    font-weight: 600;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .seen {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 11px;
    font-weight: 700;
    color: var(--navy);
    font-variant-numeric: tabular-nums;
  }
  .chev, .step-chev {
    flex: none;
    display: inline-grid;
    place-items: center;
    color: var(--muted);
    transition: transform 130ms ease-out;
  }
  .chev.open, .step-chev.open {
    transform: rotate(180deg);
  }

  .timeline {
    list-style: none;
    margin: 0;
    padding: 8px 10px 10px;
    border-top: 2px solid var(--cream);
    background: var(--paper);
    display: flex;
    flex-direction: column;
    gap: 8px;
    position: relative;
  }
  .timeline::before {
    content: "";
    position: absolute;
    left: 17px;
    top: 16px;
    bottom: 16px;
    width: 2px;
    background: var(--line);
  }

  .node {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    min-width: 0;
    position: relative;
  }
  .node-mark {
    width: 16px;
    height: 16px;
    margin-top: 2px;
    flex: none;
    display: grid;
    place-items: center;
    background: var(--surface-raised);
    box-shadow: inset 0 0 0 2px var(--line);
    color: var(--muted);
  }
  .node-mark.thought {
    background: var(--gold-soft);
    color: var(--navy);
    box-shadow: inset 0 0 0 1px var(--gold);
  }
  .node-mark.ok {
    background: var(--ok);
    color: #fff;
    box-shadow: none;
  }
  .node-mark.failed {
    background: var(--dest);
    color: #fff;
    box-shadow: none;
  }
  .node-mark.running {
    background: var(--surface-raised);
    color: var(--navy);
    box-shadow: inset 0 0 0 2px var(--navy);
  }
  .node-mark.recall {
    background: var(--cream);
    color: var(--navy);
    box-shadow: inset 0 0 0 1px var(--line-strong);
  }

  .node-body {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .node-head {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .node-label {
    font-size: 11px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }
  .thought-text {
    font-size: 12px;
    line-height: 1.48;
    color: var(--muted);
    padding: 5px 8px;
    background: var(--surface-raised);
    border-left: 2px solid var(--gold);
    overflow-wrap: anywhere;
  }

  .step-btn, .step-static {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    min-height: 24px;
    padding: 2px 5px;
    margin: -2px -5px;
    background: transparent;
    border: 0;
    box-shadow: none;
    text-align: left;
    font-size: 12px;
    color: var(--ink);
  }
  .step-btn {
    cursor: pointer;
    justify-content: flex-start; /* a step without details keeps its name on the left */
  }
  .step-btn:hover {
    background: rgba(31, 42, 68, 0.05);
    box-shadow: none;
  }
  .step-btn:focus-visible {
    outline: 2px solid var(--gold);
    outline-offset: 0;
  }
  .step-name {
    font-weight: 700;
    color: var(--navy);
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .step-name::first-letter {
    text-transform: uppercase;
  }
  .tool-node.failed .step-name {
    color: var(--dest-ink);
  }
  .step-arg {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    color: var(--muted);
    padding: 1px 6px;
    background: var(--surface-raised);
    border: 1px solid var(--line);
  }
  .step-arg.cmd {
    background: var(--navy);
    color: var(--cream);
    border-color: var(--navy);
  }
  .step-dur {
    flex: none;
    margin-left: auto;
    font-size: 10.5px;
    font-weight: 600;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .effort-badge {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex: none;
    padding: 1px 5px;
    font-size: 9.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    background: var(--warn-soft);
    border: 1px solid var(--gold);
    color: var(--warn-ink);
  }

  .step-detail {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 8px 9px;
    background: var(--surface-raised);
    border: 2px solid var(--line);
    min-width: 0;
  }
  .detail-block {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .detail-label {
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
  }
  .detail-label.err {
    color: var(--dest-ink);
  }
  .arg-rows {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }
  .arg-row {
    display: flex;
    align-items: baseline;
    gap: 8px;
    min-width: 0;
    font-size: 11.5px;
  }
  .arg-row.multiline {
    flex-direction: column;
    align-items: stretch;
    gap: 3px;
  }
  .arg-k {
    flex: none;
    font-size: 11px;
    font-weight: 700;
    color: var(--muted);
    text-transform: capitalize;
  }
  .arg-v {
    min-width: 0;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .code-box {
    margin: 0;
    padding: 6px 8px;
    max-height: 150px;
    overflow: auto;
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 11px;
    line-height: 1.42;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: var(--paper);
    border: 1px solid var(--line);
    color: var(--ink);
  }
  .code-box.terminal {
    background: var(--navy);
    border-color: var(--navy);
    color: var(--cream);
  }
  .code-box.err {
    background: var(--dest-soft);
    border-color: var(--dest);
    color: var(--dest-ink);
  }

  .recall-list {
    list-style: none;
    margin: 2px 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .recall-list li {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 4px 8px;
    background: var(--surface-raised);
    border-left: 2px solid var(--gold);
  }
  .recall-list li.untrusted {
    border-left-style: dashed;
  }
  .recall-list .who {
    font-size: 10.5px;
    font-weight: 700;
    color: var(--muted);
  }
  .recall-list .said {
    font-size: 11.5px;
    line-height: 1.42;
    color: var(--ink);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
