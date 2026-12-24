// Registry of sign-in modes for manual URL servers (ADR-0031, ADR-0078).

export type ManualAuthMode = "none" | "oauth" | "own_app" | "service";

export interface AuthModeOption {
  id: ManualAuthMode;
  label: string;
  description: string;
}

export const MANUAL_AUTH_OPTIONS: readonly AuthModeOption[] = [
  { id: "none", label: "None", description: "No sign-in needed, or send custom headers above." },
  {
    id: "oauth",
    label: "Sign in with the browser",
    description: "SPA registers itself with the service and opens your browser to sign in.",
  },
  {
    id: "own_app",
    label: "Your own app",
    description: "Use the client ID and secret of an app you created with the service.",
  },
  {
    id: "service",
    label: "Service account",
    description: "For company servers without a person who signs in.",
  },
];

/** Normalize a stored server auth field to a supported manual sign-in mode. */
export function activeManualAuth(auth: string | undefined): ManualAuthMode {
  if (auth === "oauth" || auth === "own_app" || auth === "service") return auth;
  return "none";
}

function sameScopes(a: readonly string[] | undefined, b: readonly string[] | undefined): boolean {
  const sa = [...new Set((a ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  const sb = [...new Set((b ?? []).map((s) => s.trim()).filter(Boolean))].sort();
  return sa.length === sb.length && sa.every((v, i) => v === sb[i]);
}

/** True when a manual URL server's saved settings match and can start a sign-in flow. */
export function canStartSignIn(
  server: {
    auth?: string;
    url?: string;
    client_id?: string;
    issuer?: string;
    redirect_host?: string;
    scopes?: string[];
  },
  savedServer:
    | {
        auth?: string;
        url?: string;
        client_id?: string;
        issuer?: string;
        redirect_host?: string;
        scopes?: string[];
      }
    | undefined,
): boolean {
  if (!savedServer || savedServer.url !== server.url) return false;
  if (savedServer.auth === "oauth") return server.auth === "oauth";
  if (savedServer.auth === "own_app" || savedServer.auth === "service") {
    if (server.auth !== savedServer.auth) return false;
    if (!savedServer.client_id?.trim() || !savedServer.issuer?.trim()) return false;
    return (
      (server.client_id ?? "").trim() === savedServer.client_id.trim() &&
      (server.issuer ?? "").trim() === savedServer.issuer.trim() &&
      (server.redirect_host ?? "127.0.0.1") === (savedServer.redirect_host ?? "127.0.0.1") &&
      sameScopes(server.scopes, savedServer.scopes)
    );
  }
  return false;
}
