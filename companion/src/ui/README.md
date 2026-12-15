# companion/src/ui/

Small shared widgets with no knowledge of the agent: `Icon` (11×11 pixel icons), `RichText`
(a safe Markdown subset for the agent's answers) and `Dots` (the "working" indicator).

`markdown.ts` parses replies into blocks and inline runs. `RichText` renders those values
as text and Svelte elements, with per-block writing direction, bounded list nesting,
and scrolling inside wide tables and code samples. Only HTTPS links without embedded
credentials are interactive. Copying a reply preserves the original Markdown.
