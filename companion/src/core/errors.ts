// Turning technical errors from the core or the model into plain sentences.

/** A plain sentence for an error, and the raw text when it differs. */
export function explain(error: string): { text: string; raw?: string } {
  const e = String(error ?? "");
  if (/exceed_context_size|context size|context \(/i.test(e) && /HTTP|"error"/.test(e))
    return { text: "That was more text than the model can hold at once. Try a smaller file, or start a new chat.", raw: e };
  if (/Cannot reach model server|Connection refused|timed out/i.test(e))
    return { text: "The model is not answering. It may still be loading, or it stopped.", raw: e };
  if (/^HTTP \d+ from model server/.test(e)) return { text: "The model returned an error.", raw: e };
  // Unknown errors: one short line here, the whole text under Details.
  if (e.length > 180) {
    const first = e.split(/(?<=[.!?])\s/)[0];
    return { text: first.length > 180 ? `${first.slice(0, 177)}…` : first, raw: e };
  }
  return { text: e };
}
