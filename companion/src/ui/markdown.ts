// Pure, safe Markdown parser for SPA's chat replies: never emits raw HTML.
// Supports headings, paragraphs, bullet/numbered lists, blockquotes, horizontal rules,
// fenced code blocks, tables, bold, italic, strikethrough, inline code, and safe https:// links.

export type Inline =
  | { t: "text" | "bold" | "italic" | "strike" | "code"; v: string }
  | { t: "link"; label: string; href: string };

export type Block =
  | { t: "h"; level: 1 | 2 | 3; runs: Inline[] }
  | { t: "p"; lines: Inline[][] }
  | { t: "quote"; lines: Inline[][] }
  | { t: "ul" | "ol"; items: ListItem[]; start: number }
  | { t: "pre"; lang: string; code: string }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] }
  | { t: "hr" };

type ListItem = { lines: Inline[][]; children: ListBlock[] };
export type ListBlock = Extract<Block, { t: "ul" | "ol" }>;

const HEADING = /^\s*(#{1,4})\s+(.+?)\s*#*\s*$/;
const QUOTE = /^\s*>\s?(.*)$/;
const HR = /^\s*(?:---+|\*\*\*+|___+)\s*$/;
const LIST = /^(\s*)(?:[-*+•]|(\d{1,9})[.)])\s+(.+)$/;
const FENCE = /^\s*(```|~~~)\s*([\w+-]*)\s*$/;
const ROW = /\S.*\|.*\S/;
const RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

// Tokenize inline Markdown without backtracking hazards: code spans, markdown links, bare https URLs,
// bold (** or __), strikethrough (~~), and italic (*).
const INLINE_RE =
  /(`[^`\n]+`|\[[^\]\n]+\]\(https:\/\/[^\s)]+\)|https:\/\/[^\s<>()]+|\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|\*(?!\s)[^*\n]+?(?<!\s)\*)/g;

const TRAILING_PUNCT = /[.,;:!?)\]]+$/;

export function safeHttpsHref(raw: string): string | null {
  try {
    const u = new URL(raw.trim());
    if (u.protocol !== "https:" || u.username || u.password) return null;
    return u.href;
  } catch {
    return null;
  }
}

/** Shorten a bare URL for tidy inline display while keeping the full URL in `title`. */
export function displayUrl(href: string, maxLen = 46): string {
  const clean = href.replace(/^https:\/\//i, "").replace(/\/$/, "");
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
}

export function parseInline(s: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const m of s.matchAll(INLINE_RE)) {
    const idx = m.index ?? 0;
    if (idx > last) out.push({ t: "text", v: s.slice(last, idx) });
    const tok = m[0];
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      out.push({ t: "code", v: tok.slice(1, -1) });
    } else if (tok.startsWith("[")) {
      const mid = tok.indexOf("](");
      const label = tok.slice(1, mid);
      const href = safeHttpsHref(tok.slice(mid + 2, -1));
      if (href) out.push({ t: "link", label, href });
      else out.push({ t: "text", v: tok });
    } else if (tok.startsWith("https://")) {
      const trimmed = tok.replace(TRAILING_PUNCT, "");
      const suffix = tok.slice(trimmed.length);
      const href = safeHttpsHref(trimmed);
      if (href) {
        out.push({ t: "link", label: displayUrl(href), href });
        if (suffix) out.push({ t: "text", v: suffix });
      } else {
        out.push({ t: "text", v: tok });
      }
    } else if (
      (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) ||
      (tok.startsWith("__") && tok.endsWith("__") && tok.length > 4)
    ) {
      out.push({ t: "bold", v: tok.slice(2, -2) });
    } else if (tok.startsWith("~~") && tok.endsWith("~~") && tok.length > 4) {
      out.push({ t: "strike", v: tok.slice(2, -2) });
    } else if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      out.push({ t: "italic", v: tok.slice(1, -1) });
    } else {
      out.push({ t: "text", v: tok });
    }
    last = idx + tok.length;
  }
  if (last < s.length) out.push({ t: "text", v: s.slice(last) });
  return out;
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split(/(?<!\\)\|/)
    .map((c) => parseInline(c.trim().replace(/\\\|/g, "|")));

export function parseMarkdown(text: string): Block[] {
  const result: Block[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let para: Inline[][] = [];
  let quote: Inline[][] = [];
  // Bounded nesting keeps deeply indented generated text readable in the small panel.
  const stack: { indent: number; list: ListBlock }[] = [];

  const flushPara = () => {
    if (para.length) result.push({ t: "p", lines: para });
    para = [];
  };
  const flushQuote = () => {
    if (quote.length) result.push({ t: "quote", lines: quote });
    quote = [];
  };
  const flush = () => {
    flushPara();
    flushQuote();
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const marker = LIST.exec(line);
    if (marker && !HR.test(line)) {
      flush();
      const indent = marker[1].replace(/\t/g, "    ").length;
      const kind = marker[2] ? "ol" : "ul";
      while (stack.length && stack.at(-1)!.indent > indent) stack.pop();
      if (stack.at(-1)?.indent === indent && stack.at(-1)?.list.t !== kind) stack.pop();
      if (stack.at(-1)?.indent !== indent && stack.length < 4) {
        const list: ListBlock = { t: kind, start: Number(marker[2] ?? 1), items: [] };
        const parent = stack.at(-1)?.list.items.at(-1);
        if (parent) parent.children.push(list);
        else result.push(list);
        stack.push({ indent, list });
      }
      stack.at(-1)!.list.items.push({ lines: [parseInline(marker[3])], children: [] });
      continue;
    }
    if (line.trim() && stack.length && /^\s+/.test(line) && !FENCE.test(line) && !HEADING.test(line)) {
      stack.at(-1)!.list.items.at(-1)!.lines.push(parseInline(line.trim()));
      continue;
    }
    if (line.trim()) stack.length = 0;
    const fence = FENCE.exec(line);
    if (fence) {
      flush();
      const body: string[] = [];
      while (++i < lines.length && lines[i].trim() !== fence[1]) body.push(lines[i]);
      result.push({ t: "pre", lang: fence[2], code: body.join("\n") });
      continue;
    }
    if (i + 1 < lines.length && lines[i + 1].includes("|") && RULE.test(lines[i + 1]) && ROW.test(line)) {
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
    if (HR.test(line)) {
      flush();
      result.push({ t: "hr" });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      flush();
      const level = Math.min(3, heading[1].length) as 1 | 2 | 3;
      result.push({ t: "h", level, runs: parseInline(heading[2]) });
      continue;
    }
    const q = QUOTE.exec(line);
    if (q) {
      flushPara();
      quote.push(parseInline(q[1].trim()));
      continue;
    }
    flushQuote();
    para.push(parseInline(line.trim()));
  }
  flush();
  return result;
}

const LEADING_WARNING_PREFIXES = [
  "SPA is not sure",
  "SPA saw no sign",
  "SPA could not confirm",
  "SPA found no evidence",
  "SPA غير متأكد",
  "لم ير SPA",
  "لم يتمكن SPA",
  // Chats saved by earlier versions.
  "SPA did not send",
  "لم يرسل SPA",
];

/** Split a leading SPA-prepended warning line from the model's formatted reply body. */
export function splitLeadingNotice(text: string): { notice: string | null; body: string } {
  const trimmed = text.trim();
  if (!LEADING_WARNING_PREFIXES.some((p) => trimmed.startsWith(p))) {
    return { notice: null, body: text };
  }
  const sep = trimmed.indexOf("\n\n");
  if (sep === -1) return { notice: trimmed, body: "" };
  return { notice: trimmed.slice(0, sep).trim(), body: trimmed.slice(sep + 2).trim() };
}
