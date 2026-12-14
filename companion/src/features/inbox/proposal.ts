import type { ProactiveItem, WatchItem } from "../../core/types";

export function proposalItem(watch: WatchItem): ProactiveItem {
  return {
    id: `proposal:${watch.id}`, kind: "proposal", title: watch.name,
    watch_id: watch.id, watch_name: watch.name, watch, level: watch.level, read: false,
    text: watch.instruction ?? "",
  };
}

export function reviewForChat(watch: WatchItem, chat: string | null): boolean {
  return Boolean(chat && watch.review_chat === chat && watch.proposed && watch.review_token);
}

export function description(watch: WatchItem): string {
  if (watch.schedule) return watch.schedule;
  const target = watch.target;
  if (typeof target === "string") return target;
  const source = target.path ?? target.url ?? target.tool ?? target.event ?? "";
  const predicate = watch.predicate ?? {};
  const filters = Object.entries(predicate)
    .filter(([key]) => key !== "routine" && key !== "urgent")
    .map(([key, value]) => `${key.replaceAll("_", " ")} · ${typeof value === "string" ? value : JSON.stringify(value)}`);
  if (target.glob) filters.push(`Files · ${target.glob}`);
  if (target.recursive) filters.push("Include subfolders");
  const interval = watch.interval_s;
  const pace = interval && (interval % 60 ? `Every ${interval}s` : `Every ${interval / 60} min`);
  return [source, ...filters, pace].filter(Boolean).join(" · ");
}

export function approvalResult(w: WatchItem): string {
  if (w.analysis && w.global_level !== "act") return `${w.name} saved · requires Act to run`;
  const status = w.paused_reason || (w.status === "paused" ? "paused" :
    w.effective_level === "off" ? "proactivity is off" : "");
  if (status) return `${w.name} saved · ${status.replaceAll("_", " ")}`;
  const next = w.next_due_at ? `Next · ${new Date(w.next_due_at).toLocaleString()}` : description(w);
  const delivery = w.effective_level === "notice" ? " · Inbox only" : "";
  return `${w.name} active · ${next}${delivery}`;
}
