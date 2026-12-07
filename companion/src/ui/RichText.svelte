<script lang="ts">
  // A small, safe subset of Markdown for the agent's answers: paragraphs, bullet and numbered
  // lists, fenced code blocks, simple tables, **bold** and `code`. Text is never inserted as
  // HTML. Wide code and tables scroll sideways inside their own box, never the chat.
  let { text }: { text: string } = $props();

  type Inline = { t: "text" | "bold" | "code"; v: string };
  type Block =
    | { t: "p"; lines: Inline[][] }
    | { t: "ul" | "ol"; items: Inline[][] }
    | { t: "pre"; lang: string; code: string }
    | { t: "table"; head: Inline[][]; rows: Inline[][][] };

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
  const FENCE = /^\s*(```|~~~)\s*([\w+-]*)\s*$/;
  const ROW = /^\s*\|.*\|\s*$/;
  const RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
  const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));

  // Line by line, so a list right under a sentence (no blank line) is still a list.
  const blocks = $derived.by(() => {
    const result: Block[] = [];
    const lines = text.split("\n");
    let para: Inline[][] = [];
    const flush = () => {
      if (para.length) result.push({ t: "p", lines: para });
      para = [];
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const fence = FENCE.exec(line);
      if (fence) {
        flush();
        const body: string[] = [];
        while (++i < lines.length && !FENCE.test(lines[i]) ) body.push(lines[i]);
        result.push({ t: "pre", lang: fence[2], code: body.join("\n") });
        continue;
      }
      if (ROW.test(line) && i + 1 < lines.length && RULE.test(lines[i + 1])) {
        flush();
        const head = cells(line);
        const rows: Inline[][][] = [];
        i += 1;
        while (i + 1 < lines.length && ROW.test(lines[i + 1])) rows.push(cells(lines[++i]));
        result.push({ t: "table", head, rows });
        continue;
      }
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
    {:else if b.t === "ol"}
      <ol>{#each b.items as item}<li>{@render runs(item)}</li>{/each}</ol>
    {:else if b.t === "pre"}
      <figure class="code">
        {#if b.lang}<figcaption>{b.lang}</figcaption>{/if}
        <pre>{b.code}</pre>
      </figure>
    {:else if b.t === "table"}
      <div class="table">
        <table>
          <thead><tr>{#each b.head as c}<th>{@render runs(c)}</th>{/each}</tr></thead>
          <tbody>{#each b.rows as r}<tr>{#each r as c}<td>{@render runs(c)}</td>{/each}</tr>{/each}</tbody>
        </table>
      </div>
    {/if}
  {/each}
</div>

<style>
  .rich { min-width: 0; overflow-wrap: anywhere; }
  .rich :global(p), .rich :global(ul), .rich :global(ol) { margin: 0; }
  .rich > * + * { margin-top: 6px; }
  ul, ol { padding-left: 18px; }
  li + li { margin-top: 2px; }
  code {
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 0.86em;
    background: var(--cream); color: var(--navy); border: 1px solid var(--line); padding: 0 4px; word-break: break-all;
  }
  .code { margin: 6px 0 0; border: 2px solid var(--navy); background: var(--navy); }
  figcaption { font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em; color: var(--gold); padding: 4px 10px 3px; border-bottom: 1px solid var(--navy-border); }
  pre {
    margin: 0; padding: 9px 10px; overflow-x: auto; max-height: 260px; background: #18213a; color: var(--cream);
    font-family: "Cascadia Mono", Consolas, monospace; font-size: 11.5px; line-height: 1.5; white-space: pre; overflow-wrap: normal;
  }
  .table { overflow-x: auto; max-width: 100%; border: 2px solid var(--line); background: var(--surface-raised); }
  table { border-collapse: collapse; font-size: 12px; min-width: 100%; }
  th, td { padding: 5px 8px; text-align: left; border-top: 1px solid var(--line); vertical-align: top; max-width: 220px; overflow-wrap: break-word; word-break: normal; }
  th { background: var(--cream); border-top: 0; font-weight: 700; color: var(--navy); }
  tbody tr:nth-child(even) td { background: var(--paper); }
</style>
