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
