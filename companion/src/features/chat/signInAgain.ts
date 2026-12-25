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
export interface ServiceView {
  look: SignInLook;
  /** Signing in opens a browser; a service account does it without one. */
  browser: boolean;
}
export interface ServiceSource {
  request: (method: string) => Promise<any>;
  onEvent: (fn: (method: string, params: any) => void) => () => void;
}

/** ``signedIn``: a sign-in was seen to finish. The core empties the service's state while it
 * connects again, so only a state that says otherwise takes that back. */
export function signInLook(
  reconnect: Reconnect,
  servers: readonly ServiceRow[],
  states: ServiceStates,
  signedIn = false,
): SignInLook {
  const server = servers.find((s) => s.id === reconnect.server_id);
  if (!server) return "gone";
  if (server.enabled === false) return "off";
  if ((server.auth ?? "none") === "none") return "key"; // there is nothing to sign in to
  const state = states[server.name]?.state;
  return state === "connected" || (signedIn && state !== "sign_in") ? "signed_in" : "sign_in";
}

/** Keeps ``show`` up to date for the chat's card and the HUD. */
export function watchService(reconnect: Reconnect, source: ServiceSource, show: (view: ServiceView) => void) {
  let signedIn = false;
  let browser = true;
  let latest = 0; // an older answer that arrives late is dropped

  async function read(): Promise<ServiceView | null> {
    const mine = ++latest;
    try {
      const [settings, state] = await Promise.all([source.request("settings.get"), source.request("state.get")]);
      if (mine !== latest) return null;
      const servers: ServiceRow[] = settings?.mcp_servers ?? [];
      browser = servers.find((s) => s.id === reconnect.server_id)?.auth !== "service";
      const view = { look: signInLook(reconnect, servers, state?.mcp ?? {}, signedIn), browser };
      show(view);
      return view;
    } catch {
      return null; // the core is not reachable: keep what is shown
    }
  }

  const stop = source.onEvent((method, p) => {
    if (method === "mcp.sign_in" && p?.server_id === reconnect.server_id && p.state === "done") {
      signedIn = true;
      latest++; // the state read now is still the one from before the sign-in
      show({ look: "signed_in", browser });
    } else if (method === "mcp.error" && p?.sign_in === reconnect.server_id) {
      signedIn = false;
      void read();
    } else if (method === "settings.changed" || method === "mcp.connected" || method === "mcp.tools_changed") {
      void read();
    }
  });
  return { read, stop };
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
