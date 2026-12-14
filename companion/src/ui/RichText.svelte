<script lang="ts">
  // Safe Markdown renderer for SPA's answers (never injects raw HTML):
  // headings, paragraphs, lists, blockquotes, rules, code blocks with Copy, tables,
  // bold/italic/strikethrough/code, and clickable https:// links opened via spa-core.
  import { core } from "../core/client.svelte";
  import { parseInline, parseMarkdown, type Inline, type ListBlock } from "./markdown";

  let { text }: { text: string } = $props();
  const blocks = $derived(parseMarkdown(text));

  let copiedBlock = $state(-1);
  let copyTimer: ReturnType<typeof setTimeout> | undefined;

  async function copyCode(idx: number, code: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      return;
    }
    copiedBlock = idx;
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => (copiedBlock = -1), 1500);
  }

  async function openExternal(e: MouseEvent, href: string): Promise<void> {
    e.preventDefault();
    try {
      await core.request("mcp.open_link", { url: href });
    } catch {
      /* fallback: link stays readable and copyable */
    }
  }
</script>

{#snippet runs(parts: Inline[])}
  {#each parts as p}
    {#if p.t === "bold"}<strong>{@render runs(parseInline(p.v))}</strong>
    {:else if p.t === "italic"}<em>{p.v}</em>
    {:else if p.t === "strike"}<del>{p.v}</del>
    {:else if p.t === "code"}<code dir="ltr">{p.v}</code>
    {:else if p.t === "link"}
      <a class="ext-link" href={p.href} title={p.href} onclick={(e) => openExternal(e, p.href)}>
        <bdi>{p.label}</bdi><span class="arrow" aria-hidden="true">↗</span>
      </a>
    {:else}{p.v}{/if}
  {/each}
{/snippet}

{#snippet list(b: ListBlock)}
  <svelte:element this={b.t} start={b.t === "ol" ? b.start : undefined} dir="auto">
    {#each b.items as item}
      <li>
        {#each item.lines as line, i}{#if i > 0}<br />{/if}{@render runs(line)}{/each}
        {#each item.children as nested}{@render list(nested)}{/each}
      </li>
    {/each}
  </svelte:element>
{/snippet}

<div class="rich" dir="auto">
  {#each blocks as b, idx (idx)}
    {#if b.t === "h"}
      {#if b.level === 1}
        <h3 class="h1" dir="auto">{@render runs(b.runs)}</h3>
      {:else if b.level === 2}
        <h4 class="h2" dir="auto">{@render runs(b.runs)}</h4>
      {:else}
        <h5 class="h3" dir="auto">{@render runs(b.runs)}</h5>
      {/if}
    {:else if b.t === "p"}
      <p dir="auto">{#each b.lines as line, i}{#if i > 0}<br />{/if}{@render runs(line)}{/each}</p>
    {:else if b.t === "quote"}
      <blockquote dir="auto">{#each b.lines as line, i}{#if i > 0}<br />{/if}{@render runs(line)}{/each}</blockquote>
    {:else if b.t === "hr"}
      <hr />
    {:else if b.t === "ul" || b.t === "ol"}
      {@render list(b)}
    {:else if b.t === "pre"}
      <figure class="code" dir="ltr">
        <figcaption>
          <span>{b.lang || "code"}</span>
          <button
            type="button"
            class="code-copy"
            class:done={copiedBlock === idx}
            onclick={() => copyCode(idx, b.code)}
          >{copiedBlock === idx ? "Copied" : "Copy"}</button>
        </figcaption>
        <pre>{b.code}</pre>
      </figure>
    {:else if b.t === "table"}
      <div class="table">
        <table dir="auto">
          <thead><tr>{#each b.head as c}<th>{@render runs(c)}</th>{/each}</tr></thead>
          <tbody>{#each b.rows as r}<tr>{#each r as c}<td>{@render runs(c)}</td>{/each}</tr>{/each}</tbody>
        </table>
      </div>
    {/if}
  {/each}
</div>

<style>
  .rich {
    display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75em;
    min-width: 0; max-width: 68ch; overflow-wrap: anywhere; line-height: 1.56;
    font-size: 14.5px; font-weight: 400; text-align: start;
  }
  .rich :global(:is(p, ul, ol, blockquote, figure, h3, h4, h5, hr)) { margin: 0; }
  .rich :global(:is(p, li)) { text-wrap: pretty; }
  .rich :global(:is(h3, h4, h5)) {
    color: var(--navy); font: 700 1.06em/1.35 "Segoe UI Variable Display", "Segoe UI", sans-serif;
    text-wrap: balance; margin-block-end: -0.35em;
  }
  .rich > :is(.h1, .h2, .h3):not(:first-child) { margin-block-start: 0.55em; }
  .rich > .h1 { font-size: 1.28em; }
  .rich > .h2 { font-size: 1.16em; }
  .rich > .h3 { color: var(--navy-2); }
  .rich > :is(.h1, .h2, .h3):last-child { margin-block-end: 0; }
  .rich :global(:is(ul, ol)) { padding-inline-start: 1.45em; }
  .rich :global(ul) { list-style: square; }
  li { padding-inline-start: 0.18em; }
  li + li, li :global(:is(ul, ol)) { margin-top: 0.38em; }
  li::marker { color: var(--brown); font-weight: 700; }
  blockquote {
    padding: 8px 12px;
    border-inline-start: 3px solid var(--gold);
    background: var(--paper);
    color: var(--navy-2);
  }
  hr { border: 0; border-top: 1px solid var(--line); }
  strong { color: var(--navy); font-weight: 750; }
  del { color: var(--muted); }
  code {
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 0.86em;
    background: var(--paper); color: var(--navy-2);
    padding: 1px 4px; box-decoration-break: clone;
  }
  .ext-link {
    color: #1d4e89; font-weight: 650;
    text-decoration: underline; text-decoration-thickness: 1.5px;
    text-underline-offset: 2px; text-decoration-color: rgba(29, 78, 137, 0.45);
    word-break: break-word;
  }
  .ext-link:hover { color: var(--navy); text-decoration-color: var(--gold); }
  .ext-link .arrow { font-size: 0.8em; margin-inline-start: 2px; }
  .code { min-width: 0; border: 2px solid var(--navy); background: var(--navy); }
  figcaption {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em;
    color: var(--gold); padding: 4px 10px; border-bottom: 1px solid var(--navy-border);
  }
  .code-copy {
    min-height: 20px; padding: 1px 7px; font-size: 10px; font-weight: 700;
    text-transform: none; letter-spacing: 0;
    background: var(--navy-2); color: var(--cream); border: 1px solid var(--navy-border);
    box-shadow: none;
  }
  .code-copy:hover { border-color: var(--gold); color: #fff; box-shadow: none; }
  .code-copy.done { color: var(--gold); border-color: var(--gold); }
  pre {
    margin: 0; padding: 9px 11px; overflow-x: auto; max-height: 260px; background: #18213a; color: var(--cream);
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 12.5px; line-height: 1.55; white-space: pre; overflow-wrap: normal;
  }
  .table { overflow-x: auto; min-width: 0; border: 1px solid var(--line); background: var(--surface-raised); }
  table { border-collapse: collapse; font-size: 13px; min-width: 100%; font-variant-numeric: tabular-nums; }
  th, td { padding: 7px 10px; text-align: start; border-top: 1px solid var(--line); vertical-align: top; min-width: 6em; max-width: 240px; }
  th { background: var(--cream); border-top: 0; font-weight: 700; color: var(--navy); }
  tbody tr:nth-child(even) td { background: var(--paper); }
</style>
