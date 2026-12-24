// What a task that stopped for a service's sign-in offers (ADR-0078 §6). The service is found by
// the id the core sent, never by its name.
import type { ChatItem, TaskEnd } from "../../core/types";

export type Reconnect = NonNullable<TaskEnd["reconnect"]>;
export interface ServiceRow {
  id: string;
  name: string;
  enabled?: boolean;
  auth?: string;
}
export type ServiceStates = Record<string, { state?: string } | undefined>;
export type SignInLook = "sign_in" | "key" | "signed_in" | "off" | "gone";

export function signInLook(reconnect: Reconnect, servers: readonly ServiceRow[], states: ServiceStates): SignInLook {
  const server = servers.find((s) => s.id === reconnect.server_id);
  if (!server) return "gone";
  if (server.enabled === false) return "off";
  if ((server.auth ?? "none") === "none") return "key"; // there is nothing to sign in to
  return states[server.name]?.state === "connected" ? "signed_in" : "sign_in";
}

export async function lookUpService(request: (method: string) => Promise<any>, reconnect: Reconnect): Promise<SignInLook> {
  const [settings, state] = await Promise.all([request("settings.get"), request("state.get")]);
  return signInLook(reconnect, settings?.mcp_servers ?? [], state?.mcp ?? {});
}

/** The message whose task ended at ``item``: offered to be written again, never sent. */
export function requestBefore(chat: readonly ChatItem[], item: ChatItem): string {
  for (let i = chat.indexOf(item) - 1; i >= 0; i--) if (chat[i].kind === "user") return chat[i].text;
  return "";
}

/** A service's own "failed" line adds nothing to the card of a task that stopped for its sign-in. */
export function withoutSignInRepeats(chat: ChatItem[]): ChatItem[] {
  const carded = new Set(chat.flatMap((c) => (c.end?.reconnect ? [c.end.reconnect.server_id] : [])));
  return carded.size ? chat.filter((c) => !c.signIn || !carded.has(c.signIn)) : chat;
}
