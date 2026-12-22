// Pure helpers for per-tool approval rules and ADR-0073 always-asks floors.
// Kept free of Svelte runtime imports so both ToolsPage and Node unit tests can import it.

export type ApprovalChoice = "default" | "ask" | "never";

/** Why every call of this tool asks regardless of saved settings (ADR-0073), or null. */
export function alwaysAsksReason(t: any): string | null {
  const reason = t?.spa?.always_asks;
  if (typeof reason !== "string") return null;
  const trimmed = reason.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/** Capitalise an always-asks reason into a short standalone sentence. */
export function formatAlwaysAsks(reason: string): string {
  const trimmed = reason.trim();
  if (!trimmed) return "";
  const withPrefix = /^because\b/i.test(trimmed) ? trimmed : `Because ${trimmed}`;
  return withPrefix[0].toUpperCase() + withPrefix.slice(1) + (/[.!?]$/.test(withPrefix) ? "" : ".");
}

/** Raw saved per-tool approval choice from settings (ignores always_asks floors). */
export function currentApproval(s: any, key: string): ApprovalChoice {
  const v = s?.tool_approvals?.[key];
  if (v === "ask" || v === "never") return v;
  if ((s?.always_allow ?? []).includes(key)) return "never";
  return "default";
}

/** Effective approval choice for display, filters, and counters. Always-asks floors ignore saved overrides. */
export function effectiveApproval(t: any, s: any): ApprovalChoice {
  if (alwaysAsksReason(t)) return "default";
  return currentApproval(s, t.spa.permission_key);
}

/** Whether a tool counts as customised in Settings (active approval override or risk override). */
export function isCustomOverride(t: any, s: any): boolean {
  const key = t.spa.permission_key;
  return effectiveApproval(t, s) !== "default" || Boolean(s?.risk_overrides?.[key]);
}

export function isHighRisk(t: any, risk: string): boolean {
  const effects: string[] = Array.isArray(t?.spa?.side_effects) ? t.spa.side_effects : [];
  return (
    risk === "destructive" ||
    risk === "sensitive" ||
    risk === "unknown" ||
    Boolean(t?.spa?.always_ask) ||
    Boolean(alwaysAsksReason(t)) ||
    effects.includes("computer") ||
    effects.includes("money")
  );
}

export function defaultBehavior(t: any, risk: string): string {
  const effects: string[] = Array.isArray(t?.spa?.side_effects) ? t.spa.side_effects : [];
  if (risk === "read_only") return "Default: never asks (only reads)";
  if (effects.includes("money")) return "Default: asks every time (payments)";
  if (t?.spa?.always_ask) return "Default: asks every time (runs code / high impact)";
  if (risk === "destructive") return "Default: asks every time (can't be undone)";
  if (effects.includes("computer")) return "Default: asks once per task in Manual";
  if (risk === "reversible") return "Default: free in Allowed folders, asks elsewhere";
  return "Default: asks in Manual, runs in Auto";
}

export function warningForNeverAsk(t: any, risk: string): string | null {
  const effects: string[] = Array.isArray(t?.spa?.side_effects) ? t.spa.side_effects : [];
  if (risk === "read_only") return null;
  if (effects.includes("money"))
    return "Your risk: payments will run without asking. Protected folders, the extra check after reading others' text and Stop everything stay active.";
  if (t?.spa?.always_ask)
    return "Your risk: this can run programs or code without asking. Protected folders, the extra check after reading others' text and Stop everything stay active.";
  if (risk === "destructive")
    return "Your risk: deletes or overwrites can run without asking. SPA still asks when this chat has read outside text or the file cannot go to the Recycle Bin.";
  if (effects.includes("computer"))
    return "Your risk: SPA will click/type in apps without asking. The extra check after reading others' text, the Activity log and Stop everything stay active.";
  if (risk === "sensitive" || risk === "unknown")
    return "Your risk: this tool will run without asking. Protected folders, the extra check after reading others' text and the Activity log stay active.";
  return null;
}
