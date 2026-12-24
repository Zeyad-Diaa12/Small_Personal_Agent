// Registry of sign-in modes for manual URL servers (ADR-0031, ADR-0078).
// Add new sign-in modes here (e.g. own OAuth app, service account) and render them in ServerSignIn.svelte.

export type ManualAuthMode = "none" | "oauth";

export interface AuthModeOption {
  id: ManualAuthMode;
  label: string;
}

export const MANUAL_AUTH_OPTIONS: readonly AuthModeOption[] = [
  { id: "none", label: "None" },
  { id: "oauth", label: "Sign in with browser" },
];

/** Normalize a stored server auth field to a supported manual sign-in mode. */
export function activeManualAuth(auth: string | undefined): ManualAuthMode {
  return auth === "oauth" ? "oauth" : "none";
}

/** True when a manual URL server can start a browser sign-in flow. */
export function canStartSignIn(
  server: { auth?: string; url?: string },
  savedServer: { auth?: string; url?: string } | undefined,
): boolean {
  if (!savedServer) return false;
  return savedServer.auth === "oauth" && savedServer.url === server.url;
}
