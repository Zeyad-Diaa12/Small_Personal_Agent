// Low-level JSON-RPC 2.0 WebSocket transport to the SPA core (ADR-0013).
// Handles connection, authentication, request/response correlation, and reconnect backoff.

import { coreConnection } from "../platform/window";

interface Pending {
  resolve: (v: any) => void;
  reject: (e: Error) => void;
}

export interface QueuedEvent {
  method: string;
  params: any;
}

export interface TransportCallbacks {
  onSynced(state: any, chat: any, queued: QueuedEvent[]): void;
  onEvent(method: string, params: any): void;
  onDisconnected(error?: string): void;
}

export class RpcTransport {
  #ws: WebSocket | null = null;
  #id = 1;
  #pending = new Map<number, Pending>();
  #retry = 500;
  #starting = false;
  #callbacks: TransportCallbacks;

  constructor(callbacks: TransportCallbacks) {
    this.#callbacks = callbacks;
  }

  /** Connect once; safe to call repeatedly while connecting or already open. */
  async start(): Promise<void> {
    if (this.#ws || this.#starting) return;
    this.#starting = true;
    try {
      const conn = await coreConnection();
      await this.#open(conn.port, conn.token, conn.session_id);
      this.#retry = 500;
    } catch (e) {
      this.#callbacks.onDisconnected(String(e));
      setTimeout(() => this.start(), this.#retry);
      this.#retry = Math.min(this.#retry * 2, 10_000);
    } finally {
      this.#starting = false;
    }
  }

  request<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    const ws = this.#ws;
    if (!ws) return Promise.reject(new Error("not connected to the SPA core"));
    const id = this.#id++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.#pending.delete(id);
        reject(new Error("The SPA core did not respond."));
      }, 30_000);
      this.#pending.set(id, {
        resolve: (value) => {
          clearTimeout(timer);
          resolve(value);
        },
        reject: (error) => {
          clearTimeout(timer);
          reject(error);
        },
      });
      try {
        ws.send(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
      } catch (error) {
        this.#pending.get(id)?.reject(new Error(String(error)));
        this.#pending.delete(id);
      }
    });
  }

  #open(port: number, token: string, expectedSession: string): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}`);
      let ready = false;
      let session: string | undefined;
      const queued: QueuedEvent[] = [];
      const timer = setTimeout(() => fail(new Error("The SPA core did not respond.")), 12_000);
      const fail = (error: Error) => {
        clearTimeout(timer);
        reject(error);
        ws.close();
      };
      ws.onopen = () =>
        ws.send(JSON.stringify({ jsonrpc: "2.0", id: 0, method: "auth", params: { token } }));
      ws.onmessage = async (msg) => {
        try {
          const data = JSON.parse(String(msg.data));
          if (!session) {
            if (data.id !== 0 || data.result?.schema !== "spa.events/1" || !data.result.session_id) {
              throw new Error("Could not authenticate to the SPA core.");
            }
            session = data.result.session_id;
            if (expectedSession && session !== expectedSession) {
              throw new Error("The SPA core session changed. Reconnecting…");
            }
            this.#ws = ws;
            const state = await this.request("state.get");
            const chat = await this.request("chats.current");
            if (this.#ws !== ws || ws.readyState !== WebSocket.OPEN) return;
            this.#callbacks.onSynced(state, chat, queued);
            ready = true;
            clearTimeout(timer);
            resolve();
          } else if (!data.method) {
            this.#onReply(data);
          } else if (data.params?.session_id === session) {
            if (ready) this.#callbacks.onEvent(data.method, data.params);
            else queued.push({ method: data.method, params: data.params });
          }
        } catch (e) {
          fail(e instanceof Error ? e : new Error(String(e)));
        }
      };
      ws.onclose = () => {
        clearTimeout(timer);
        if (this.#ws === ws) {
          this.#ws = null;
          for (const pending of this.#pending.values()) pending.reject(new Error("Disconnected."));
          this.#pending.clear();
        }
        if (!ready) reject(new Error("Could not connect to the SPA core."));
        else {
          this.#callbacks.onDisconnected();
          setTimeout(() => this.start(), 1000);
        }
      };
    });
  }

  #onReply(data: any): void {
    const p = this.#pending.get(data.id);
    if (!p) return;
    this.#pending.delete(data.id);
    if (data.error) p.reject(new Error(data.error.message));
    else p.resolve(data.result);
  }
}
