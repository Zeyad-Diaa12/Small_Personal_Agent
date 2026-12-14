# ADR-0031: Remote MCP servers, their keys, and signing in

- **Status:** Accepted (amended by [ADR-0068](0068-mcp-marketplace.md))
- **Date:** 2026-12-02
- **Related:** tool format and MCP from [ADR-0011](0011-tool-description-format.md); approvals
  from [ADR-0012](0012-permission-approval-policy.md) and
  [ADR-0027](0027-approval-modes.md); SPA's own data folder and sending data off the computer
  (ADR-0027 notes); dependencies from [ADR-0022](0022-eval-harness-dependencies.md)

## Context

The user can add MCP servers in Settings: a program SPA starts (stdio) or a URL. Until now:

- a URL was meant to be on this computer, but nothing checked it, so a remote `http://`
  address was accepted without a word;
- a server could get no API key: stdio servers start with the SDK's minimal environment, and
  HTTP servers got no headers and no sign-in. Most useful servers (GitHub, Notion, Linear,
  Slack…) need one of these.

The user asked for remote servers alongside local ones, turned on and off in Settings, and
chose to support keys, headers and OAuth sign-in in the browser (2026-12-02).

Constraints: local-first and visible egress (AGENTS.md §3.1), no secrets in plain files
(AGENTS.md §4, ADR-0018), user-only authority over settings (ADR-0012 §7), no new
dependencies without a record.

## Options considered

### Where secrets live

- **config.json:** simplest, but a plain file next to everything else, easy to copy, back up
  or paste into an issue. Refused.
- **Windows Credential Manager** (`CredWriteW`): built for this, but a value is capped at
  2.5 KB; OAuth tokens (JWT access plus refresh tokens) can be larger.
- **One file encrypted with DPAPI** (`CryptProtectData`): only the same Windows user can
  decrypt it, no size limit, no dependency (ctypes). **Chosen.** macOS and Linux get the
  Keychain or Secret Service when they are supported (ADR-0005); until then SPA refuses to keep
  secrets there.

### Remote URLs

- Loopback only: safe, but rules out every hosted server.
- **Any host, with rules: chosen.** This computer may use `http`; every other host, including
  a home network, must use `https`.

### Sign-in

- Headers and tokens only: simple, but servers that offer only OAuth can't be used.
- **Headers, tokens and OAuth through the MCP SDK's `OAuthClientProvider`: chosen** (the user's
  choice).

## Decision

1. **Kinds of server.** A server is a program SPA starts, or a streamable-HTTP URL. A URL is
   *local* when its host is `localhost`, `127.0.0.0/8` or `::1`; any other host is *remote*.
   Remote URLs must use `https`. A user name or password inside the URL is refused, so a
   secret can't hide in config.json. The core checks this when settings are saved
   (`settings.set` fails with the reason) and again before connecting.
2. **Visible egress.** A remote server's tools carry
   `data_egress = "arguments go to the MCP server 'x' at <host>, off this computer"`, which
   the approval card shows. The MCP page labels each server: *Program on this computer*,
   *URL on this computer*, or *Remote · host*. Turning on a remote server, or changing it to a
   new remote host, first asks the user to confirm, naming the host. As before, every MCP tool
   starts at unknown risk, and after outside text a call that sends data off the computer asks
   (ADR-0027 note).
3. **Secrets.** Environment variables (programs) and headers (URLs) are set per server.
   `config.json` keeps only their names, in `env_keys` and `header_keys`. The values go
   through the write-only methods `mcp.set_secret` and `mcp.delete_secret` into the secret
   store, under `mcp/<server id>/…`. They never come back: `mcp.secrets` tells which names
   have a value, never the value. A server has a stable `id`, so renaming it keeps its
   secrets. Secrets of removed servers, or of names the user took out, are deleted when
   settings are saved.
4. **The secret store** (`storage/secrets.py`) is one DPAPI-encrypted file, `secrets.bin`, in
   SPA's data folder, which no tool may read (ADR-0027 note). Values never appear in
   config.json, `settings.get` / `settings.changed`, the audit log or events. Error texts from
   servers are masked (`•••`) before anyone sees them.
5. **Environment.** A program server gets the SDK's safe default environment plus the user's
   variables for it, never SPA's whole environment.
6. **Sign-in (OAuth).** For a URL server with `auth: "oauth"`, only the user starts a sign-in,
   with the Sign in button (`mcp.sign_in`). SPA:
   - listens on `127.0.0.1` on a free port for the one redirect back;
   - opens the server's sign-in page, which must be `https`, in the system browser;
   - waits up to five minutes.

   The SDK registers SPA as a public client, checks `state`, uses PKCE and exchanges the code.
   Tokens and the registration go to the secret store, and refreshing uses the saved refresh
   token. When tokens are missing or can't be refreshed, connecting stops with *sign in
   needed*: SPA never opens a browser on its own. Sign out deletes the tokens.
7. **Turning servers on and off** is the existing Enabled switch, now in each server card's
   header. Each tool can still be turned off on the Tools page.
8. **Dependency.** `httpx2` (BSD-3-Clause, already installed with `mcp`) becomes a direct
   dependency of `spa-core`, because SPA builds the HTTP client that carries headers and
   sign-in (ADR-0022 note).

## Consequences

- Hosted MCP servers work, with API keys or sign-in, and what goes to them is labelled and
  confirmed.
- Secrets are tied to the Windows user: moving `secrets.bin` to another account or computer
  makes it unreadable. SPA then keeps no secrets until the file is removed, and the user signs
  in again.
- macOS and Linux can't keep MCP keys until they get a store of their own.
- A server the user trusts still sees whatever SPA sends its tools. That is why remote servers
  are labelled, confirmed and stay at unknown risk.
- **Revisit triggers:** OAuth servers that need a fixed redirect port or a client secret;
  servers using another transport (SSE only); a macOS or Linux release; a request to share
  keys between servers.

**Note (2026-12-11, MCP watch read grants):** Named, revocable read grants for background MCP
watches (ADR-0060 amendment) are stored locally in `watches.db`, bound to the server's
`identity()`, tool name, input-schema hash, and canonical fixed arguments. Removing a server or
changing its `identity()` invalidates its read grants alongside its secrets.

**Note (2026-12-12, MCP marketplace):** Settings → MCP servers adds a bundled curated catalog of
verified remote streamable-HTTP servers plus an opt-in official MCP Registry search, with atomic
one-click OAuth or key-based Connect that names the remote host before sending anything and leaves
no server or secret behind on cancel or failure. See [ADR-0068](0068-mcp-marketplace.md).
