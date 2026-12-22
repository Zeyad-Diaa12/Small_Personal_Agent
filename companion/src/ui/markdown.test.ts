// Self-contained tests for SPA's safe Markdown renderer parser
// (runnable via `pnpm test` in companion/).

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const { displayUrl, parseInline, parseMarkdown, safeHttpsHref, splitLeadingNotice } = (await load(
  "./markdown.ts",
)) as typeof import("./markdown");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. Safe HTTPS link validation rejects javascript:, file:, http:, and data: schemes.
eq(safeHttpsHref("https://mail.google.com/mail/u/0/#inbox/abc"), "https://mail.google.com/mail/u/0/#inbox/abc", "https allowed");
eq(safeHttpsHref("http://example.com"), null, "http rejected");
eq(safeHttpsHref("javascript:alert(1)"), null, "javascript rejected");
eq(safeHttpsHref("file:///C:/Windows/win.ini"), null, "file rejected");

// 2. Inline parser handles bold, italic, strike, code, markdown links, and bare https URLs.
const runs = parseInline(
  "See **Sent** *now* ~~draft~~ `id=1` at [Gmail](https://mail.google.com/a) or https://example.com/view.",
);
ok(runs.some((r) => r.t === "bold" && r.v === "Sent"), "bold parsed");
ok(runs.some((r) => r.t === "italic" && r.v === "now"), "italic parsed");
ok(runs.some((r) => r.t === "strike" && r.v === "draft"), "strike parsed");
ok(runs.some((r) => r.t === "code" && r.v === "id=1"), "code parsed");
ok(runs.some((r) => r.t === "link" && r.label === "Gmail" && r.href === "https://mail.google.com/a"), "md link parsed");
ok(runs.some((r) => r.t === "link" && r.href === "https://example.com/view"), "bare https link trims trailing period");
ok(displayUrl("https://mail.google.com/mail/u/0/#inbox/1a2767da23eb4258").endsWith("…"), "long URL shortened cleanly");

// 3. Block parser supports headings, blockquotes, rules, lists, code fences, and tables.
const blocks = parseMarkdown(
  [
    "## Summary",
    "> Delivered cleanly.",
    "---",
    "- First item",
    "- Second item",
    "```json",
    '{"ok": true}',
    "```",
  ].join("\n"),
);
eq(blocks.map((b) => b.t), ["h", "quote", "hr", "ul", "pre"], "all block types parsed in order");

// 4. Leading SPA warning line splits cleanly into notice + body.
const split = splitLeadingNotice(
  "SPA is not sure whether the action took effect (tool). Check before retrying.\n\n**Done.**",
);
eq(split.notice, "SPA is not sure whether the action took effect (tool). Check before retrying.", "notice extracted");
eq(split.body, "**Done.**", "body preserved");
eq(splitLeadingNotice("Normal reply.").notice, null, "normal reply has no notice");
// Every notice the core can put first, and the ones saved chats still hold.
for (const notice of [
  "SPA saw no sign that anything was sent, submitted, paid or ordered in this task, so check before relying on this answer or doing it again.",
  "SPA could not confirm that this was sent. Check before doing it again.",
  "لم ير SPA أي علامة على إرسال أو تقديم أو دفع أو طلب أي شيء في هذه المهمة، فتحقق قبل الاعتماد على هذا الرد أو تكرار الأمر.",
  "لم يتمكن SPA من تأكيد إرسال هذا. تحقق قبل تكرار الأمر.",
  "SPA did not send, submit, pay or order anything in this task, so check before relying on this answer.",
]) {
  eq(splitLeadingNotice(`${notice}\n\nDone.`), { notice, body: "Done." }, "notice split");
}

const [list] = parseMarkdown("3. Prepare\n   - Read the notes\n   - Check the build\n4. Ship\n   After approval");
if (list.t !== "ol") throw new Error("expected ordered list");
eq(list.start, 3, "ordered list retains the starting number");
eq(list.items.length, 2, "nested items do not restart numbering");
eq(list.items[0].children[0].items.length, 2, "nested children");
eq(list.items[1].lines.length, 2, "continuation belongs to the same item");
const [table] = parseMarkdown("Field | Value\n---|---\nLabel | left \\| right");
if (table.t !== "table") throw new Error("expected table without outer pipes");
eq(table.rows[0].length, 2, "escaped table pipe");
eq(safeHttpsHref("https://trusted.example@other.example/"), null, "disguised hosts rejected");
eq(parseMarkdown("~~~txt\n```\n~~~")[0], { t: "pre", lang: "txt", code: "```" }, "matching fences");
console.log("markdown: all tests passed");
