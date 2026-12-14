# ADR-0022: Dependencies and model connection for the evaluation harness

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** AGENTS.md §2, [ADR-0002](0002-license-apache-2.md) (license compatibility), [ADR-0006](0006-languages-and-python-tooling.md), [ADR-0007](0007-inference-engine.md), [ADR-0010](0010-ci-type-checking-pre-commit.md), [ADR-0015](0015-evaluation-framework.md)

## Context

The first code in the repository is the evaluation harness (`eval/`, package `spa-eval`) and the
model interface it runs through (`packages/spa-model`). AGENTS.md requires an ADR for every
dependency. ADR-0007 left open whether SPA talks to llama.cpp through Python bindings or a local
server process.

## Decision

### 1. Runtime dependencies

| Package | Used by | Purpose | License |
|---------|---------|---------|---------|
| *(none)* | `spa-model` | Standard library only, including the HTTP client | — |
| `jsonschema` | `spa-eval` | Validate tool-call arguments against tool input schemas | MIT |
| ↳ `attrs`, `jsonschema-specifications`, `referencing`, `rpds-py` | transitive (via `jsonschema`) | — | MIT |
| ↳ `typing-extensions` | transitive (via `referencing`) | — | PSF-2.0 |
| `mcp` (official MCP Python SDK, ≥2.3) | `spa-eval` | Local MCP test server and client for the MCP suite (allowed by ADR-0016 §5); added 2026-12-01 | MIT |
| ↳ `mcp-types`, `pydantic`, `pydantic-core`, `annotated-types`, `typing-inspection`, `anyio`, `h11`, `pyjwt`, `truststore` | transitive (via `mcp`) | — | MIT |
| ↳ `httpx2`, `httpcore2`, `idna`, `click`, `starlette`, `sse-starlette`, `uvicorn`, `pycparser` | transitive (via `mcp`) | — | BSD-3-Clause |
| ↳ `opentelemetry-api`, `python-multipart` | transitive (via `mcp`) | — | Apache-2.0 |
| ↳ `cryptography` / `cffi` | transitive (via `pyjwt[crypto]`) | — | Apache-2.0 OR BSD-3-Clause / MIT-0 |
| ↳ `pywin32` (Windows only) | transitive (via `mcp`) | — | PSF |

Licenses above were read from the installed packages' metadata (2026-11-30); all are compatible
with Apache-2.0.

### 2. Build and development dependencies

| Package | Purpose | License |
|---------|---------|---------|
| `hatchling` | Build backend for workspace packages | MIT |
| `pytest` | Tests (ADR-0006) | MIT |
| `ruff` | Lint and format (ADR-0006) | MIT |
| `pyright` | Type checking (ADR-0010) | MIT |
| `pre-commit` | Local hooks (ADR-0010) | MIT |
| pre-commit hooks: `pre-commit-hooks`, `ruff-pre-commit`, `gitleaks` | Hygiene, lint, secret scanning | MIT |

### 3. How the harness reaches a model

- The harness's first real backend speaks the **OpenAI-compatible chat API**, used with
  **llama.cpp's `llama-server`** (`--jinja` for tool calls). This avoids compiling
  `llama-cpp-python` on Windows and works with any engine that offers the same API.
- The backend **connects only to loopback addresses by default**; any other host requires an
  explicit `allow_remote` flag (local-first principle).
- This choice applies to **evaluation only**. Whether the agent core uses bindings or a local
  server process stays open and is decided when the core is built (ADR-0007 §1).

## Consequences

- `spa-model` has zero third-party runtime dependencies, which keeps the future core light.
- Running an evaluation requires a separately installed `llama-server`; the docs say how.
- Adding any further dependency still needs an ADR (or an update to this table in the same PR,
  for development tools).

**Note (2026-12-02): `httpx2` in `spa-core`.** `httpx2` (BSD-3-Clause), already installed as a
dependency of `mcp`, becomes a direct dependency of `spa-core`: SPA builds the HTTP client that
carries an MCP server's headers and OAuth sign-in ([ADR-0031](0031-remote-mcp-servers-and-secrets.md)).
No new package is installed.

**Note (2026-12-03): `websockets` in `spa-eval`.** `websockets` (BSD-3-Clause), already locked as
a dependency of `spa-core`, becomes a direct dependency of `spa-eval`: the real-app suite talks to
the core over its JSON-RPC WebSocket as the companion does ([ADR-0035](0035-grounded-computer-use.md)).
No new package is installed.

**Note (2026-12-04): `playwright` in `spa-core`.** `playwright` 1.65 (Apache-2.0) drives SPA's own
Edge window for browser use ([ADR-0040](0040-browser-use.md)). It brings `greenlet` (MIT) and its own
Node.js driver, which goes into the installer with its notices. It downloads no browser: SPA uses
the Edge (or Chrome) already installed.

**Note (2026-12-07): `tauri-plugin-dialog` in the companion.** `tauri-plugin-dialog` 2.9 (MIT or
Apache-2.0) opens the Windows Open dialog for attachments ([ADR-0049](0049-chat-attachments.md)).
It brings `rfd` (MIT) and `tauri-plugin-fs` (MIT or Apache-2.0). It is used from Rust only; the
web view is granted no dialog or file permission.

**Note (2026-12-07): `tauri-plugin-updater` in the companion.** `tauri-plugin-updater` 2.14 (MIT or
Apache-2.0) checks the update feed, downloads a new installer and verifies its signature with
`minisign-verify` (MIT) for [ADR-0052](0052-in-app-updates.md). It is used from Rust only; the web
view gets no updater permission. It brings `reqwest` with `rustls` (Apache-2.0 or ISC or MIT),
`ring` (Apache-2.0 and ISC), `untrusted` (ISC), `subtle` (BSD-3-Clause), `webpki-root-certs`,
Mozilla's root certificates (CDLA-Permissive-2.0), and `zip`, `tar` and `tempfile` (MIT or
Apache-2.0). All are permissive and compatible with Apache-2.0; the build lists them in
`THIRD_PARTY_NOTICES.txt`.

**Note (2026-12-10): `windows` Win32 UIA/COM features in the companion.** `windows` 0.62 (MIT or
Apache-2.0, already present for Win32 windowing) enables `Win32_Foundation`, `Win32_System_Com`,
`Win32_System_Threading`, `Win32_UI_Accessibility`, and `Win32_UI_WindowsAndMessaging` in
`companion/src-tauri/Cargo.toml` for the opt-in Summon selection reader ([ADR-0059](0059-control-center-summon-and-presence.md)).
It is called strictly from Rust inside the global-shortcut handler; the web view gets no
accessibility or clipboard permissions.
