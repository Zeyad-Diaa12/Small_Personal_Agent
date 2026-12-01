<script lang="ts">
  // A small, safe subset of Markdown for the agent's answers: paragraphs, bullet and numbered
  // lists, **bold** and `code`. Text is never inserted as HTML.
  let { text }: { text: string } = $props();

  type Inline = { t: "text" | "bold" | "code"; v: string };
  type Block = { t: "p"; lines: Inline[][] } | { t: "ul" | "ol"; items: Inline[][] };

  function inline(s: string): Inline[] {
    const out: Inline[] = [];
    for (const part of s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)) {
      if (!part) continue;
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) out.push({ t: "bold", v: part.slice(2, -2) });
      else if (part.startsWith("`") && part.endsWith("`") && part.length > 2) out.push({ t: "code", v: part.slice(1, -1) });
      else out.push({ t: "text", v: part });
    }
    return out;
  }

  const BULLET = /^\s*[-*•]\s+/;
  const NUMBER = /^\s*\d+[.)]\s+/;

  // Line by line, so a list right under a sentence (no blank line) is still a list.
  const blocks = $derived.by(() => {
    const result: Block[] = [];
    let para: Inline[][] = [];
    const flush = () => {
      if (para.length) result.push({ t: "p", lines: para });
      para = [];
    };
    for (const line of text.split("\n")) {
      if (!line.trim()) {
        flush();
        continue;
      }
      const kind = BULLET.test(line) ? "ul" : NUMBER.test(line) ? "ol" : null;
      if (!kind) {
        para.push(inline(line.trim()));
        continue;
      }
      flush();
      const item = inline(line.replace(kind === "ul" ? BULLET : NUMBER, ""));
      const last = result[result.length - 1];
      if (last && last.t === kind) last.items.push(item);
      else result.push({ t: kind, items: [item] });
    }
    flush();
    return result;
  });
</script>

{#snippet runs(parts: Inline[])}
  {#each parts as p}
    {#if p.t === "bold"}<strong>{p.v}</strong>{:else if p.t === "code"}<code>{p.v}</code>{:else}{p.v}{/if}
  {/each}
{/snippet}

<div class="rich">
  {#each blocks as b}
    {#if b.t === "p"}
      <p>{#each b.lines as line, i}{#if i > 0}<br />{/if}{@render runs(line)}{/each}</p>
    {:else if b.t === "ul"}
      <ul>{#each b.items as item}<li>{@render runs(item)}</li>{/each}</ul>
    {:else}
      <ol>{#each b.items as item}<li>{@render runs(item)}</li>{/each}</ol>
    {/if}
  {/each}
</div>

<style>
  .rich :global(p), .rich :global(ul), .rich :global(ol) { margin: 0; }
  .rich > * + * { margin-top: 6px; }
  ul, ol { padding-left: 18px; }
  li + li { margin-top: 2px; }
  code {
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 0.86em;
    background: var(--cream); padding: 1px 4px; border-radius: 2px; word-break: break-all;
  }
</style>
