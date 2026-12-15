# ADR-0068: MCP marketplace and one-click connection

- **Status:** Accepted (amended 2026-12-12: service icons, everyday services, page layout, sign-in logo; see the end)
- **Date:** 2026-12-12
- **Deciders:** project owner
- **Related:** amends [ADR-0031](0031-remote-mcp-servers-and-secrets.md); tool risk and egress
  from [ADR-0011](0011-tool-description-format.md), [ADR-0012](0012-permission-approval-policy.md),
  [ADR-0041](0041-fewer-approvals.md), [ADR-0051](0051-per-tool-approval-overrides.md); watch read
  grants from [ADR-0060](0060-proactive-watches-and-inbox.md)

## Context

Under [ADR-0031](0031-remote-mcp-servers-and-secrets.md), adding a hosted MCP server requires the
user to find the server's streamable-HTTP URL, create a manual entry in **Settings → MCP servers**,
paste the URL, pick OAuth or headers, confirm the remote host, press **Save changes**, and only
then click **Sign in** or save headers. That multi-step flow is fine for custom or local servers,
but it makes everyday remote services (Notion, Linear, Stripe, Sentry, Todoist, Canva, …) harder
to connect than a single **Connect** button.

Constraints from SPA's principles and earlier ADRs:

1. **Local-first and no silent egress (AGENTS.md §3.1, §3.2):** opening **Settings → MCP servers**
   must work offline and send no network requests on its own.
2. **Explicit host confirmation (ADR-0031 §2):** the user must see which remote host will receive
   their data before SPA sends anything to it.
3. **No auto-trust (ADR-0011 §2, ADR-0031 §2, ADR-0041):** connected servers start at
   `risk: unknown`, carry `data_egress` naming the remote host, and have `trusted_for_auto = False`.
4. **No remote code execution:** the marketplace only offers remote `https://` streamable-HTTP
   servers, never entries that download and run local programs (`npx`, `uvx`, `docker`).
5. **Secrets stay out of plain files (ADR-0031 §3–4):** API keys, headers, OAuth client
   registrations and tokens go only into the DPAPI secret store and never into `config.json`,
   events, the audit log or RPC answers.
6. **Untrusted external data (AGENTS.md §6):** catalog descriptions and registry metadata are
   data, never injected into the model's prompt and never rendered as HTML.

## Options considered

### Where the catalog comes from

#### Option A — Bundled curated catalog only
- **Pros:** 100% offline, zero network calls when browsing, every endpoint and auth method
  verified before shipping.
- **Cons:** Users cannot discover newly launched servers until a new SPA release ships.

#### Option B — Live official MCP Registry only (`registry.modelcontextprotocol.io`)
- **Pros:** Always up to date with community and vendor submissions.
- **Cons:** Breaks offline; sends a network request merely by opening Settings; registry entries
  mix stdio packages, SSE servers, third-party wrappers, and unverified auth metadata, so
  one-click Connect would frequently fail or expose unvetted hosts.

#### Option C — Bundled curated catalog + opt-in MCP Registry search (Chosen)
- **Pros:** Browsing and searching the curated catalog works offline with zero egress; every
  bundled entry is verified against vendor documentation or unauthenticated OAuth discovery
  metadata (RFC 9728 / RFC 8414) with a recorded source URL and verification date; users who want
  a server not yet in the curated list can explicitly click **Search MCP Registry**, which states
  that the query goes to `registry.modelcontextprotocol.io`, filters strictly in `spa-core` to
  `https://` streamable-HTTP servers, and labels results as *Not checked by SPA*.
- **Cons:** The bundled list needs periodic updates alongside SPA releases.

### Servers that cannot do one-click OAuth

#### Option A — Show Connect for every server and let OAuth fail
- **Cons:** Confusing dead ends for services like GitHub, Slack, Box, HubSpot or PagerDuty whose
  authorization servers do not offer RFC 7591 Dynamic Client Registration (DCR) to any app.

#### Option B — Four honest connection modes (Chosen)
- **`oauth` (Connect):** Server advertises `https://` OAuth 2.1 with PKCE (`S256`), RFC 7591
  Dynamic Client Registration (`registration_endpoint`). SPA registers as a public client
  (`token_endpoint_auth_method: "none"`); where the server only gives out clients with a secret
  (GitLab, Supabase, Hugging Face, Miro), it asks for one of those and keeps the issued secret in
  the DPAPI store with the tokens. Clicking **Connect** opens the browser sign-in flow and, on
  completion, atomically adds, enables and connects the server. A server that answers without
  asking for a sign-in is saved as needing none.
- **`api_key` (Needs a key):** Server accepts a personal access token or API key in an HTTPS
  header (for example `Authorization: Bearer …`). The card names the key, links to the vendor's
  key-creation page, and provides one password field to paste it and connect atomically.
- **`none` (Connect — no sign-in):** Official public read-only/documentation streamable-HTTP
  servers (such as Microsoft Learn, Cloudflare Docs, DeepWiki, AWS Knowledge). Clicking **Connect**
  verifies the server and adds it atomically.
- **`unsupported` (Not supported yet):** Popular official remote servers whose OAuth server
  requires a pre-registered app or Client ID Metadata Documents (CIMD) without DCR (such as Slack,
  Asana, Box, HubSpot, PagerDuty), or that registers only apps it has approved (Figma). Shown plainly with the reason and
  a link to vendor docs, with **no** Connect button that would fail.

## Decision

1. **Bundled catalog as pure data.** `packages/spa-core/src/spa_core/integrations/mcp_catalog.json`
   stores the curated catalog (pure data, no per-service branches in code; icons were added by the
   amendment below). Every entry carries `id`, `name`, `category`, `description`,
   `url` (`https://`, non-loopback, no credentials), `auth_mode` (`oauth` | `api_key` | `none` |
   `unsupported`), `source_url`, and `verified_at` (ISO date), plus key metadata for `api_key` or
   `unsupported_reason` for `unsupported`. Validation runs in `mcp_catalog.py` and in offline
   tests.
2. **Opt-in official MCP Registry search (`mcp.registry_search`).** Contacted only when the user
   explicitly triggers a search. `spa-core` queries
   `https://registry.modelcontextprotocol.io/v0.1/servers` with bounded timeout and response size,
   accepts only `streamable-http` remote entries with valid `https://` non-loopback URLs without
   credentials or URL template placeholders, strips control characters, caps lengths and count,
   and marks every result `unverified: true`. Nothing from the catalog or registry ever enters the
   model prompt or is rendered as HTML.
3. **Atomic one-click Connect, Cancel, Reconnect and Disconnect.**
   - `mcp.catalog` returns the bundled catalog annotated with each entry's live connection state
     (matched by normalized URL against configured `mcp_servers`, including tool count and
     active sign-in state).
   - `mcp.connect` starts an atomic connection for a bundled entry or a validated registry entry.
     Naming the remote host on the entry card and in the Connect action satisfies ADR-0031 §2's
     remote-host confirmation before anything is sent.
   - For OAuth, SPA runs the browser flow against an **in-memory staging `SecretStore`** first.
     Only after the redirect succeeds, tokens are exchanged and `list_tools()` succeeds does SPA
     copy the staged tokens/registration into the real DPAPI secret store and save/enable the
     server (`trusted_for_auto = False`). Cancel (`mcp.cancel_connect`), refusal, timeout, missing
     DCR, or connection error leaves zero changes in `config.json` and zero secrets or tokens in
     `secrets.bin`.
   - For `api_key` and `none`, SPA verifies the connection with `list_tools()` before writing to
     `config.json` or `secrets.bin`; any error masks the key and leaves nothing stored.
   - Connecting a server whose URL is already configured reconnects/re-authenticates it in place
     instead of adding a duplicate. A second Connect click while a sign-in is already waiting is
     idempotent and safe.
   - `mcp.disconnect` removes a connected server via `apply_settings`, which stops its connection,
     deletes its secrets and OAuth tokens, and invalidates any watch read grants (ADR-0060).
4. **Manual configuration stays available.** The existing manual *Add server* / program / custom
   URL controls remain in **Settings → MCP servers** as the advanced path (since the amendment, at the
   top of the page).

## Consequences

- Users can connect supported remote MCP servers in one click (or one pasted key) with no URL
  copying, no JSON editing, and no separate Save step, while keeping ADR-0031's secret isolation,
  host visibility, and unknown-risk defaults intact.
- Opening **Settings → MCP servers** stays 100% offline; network traffic occurs only on an
  explicit **Connect** or **Search MCP Registry** click.
- The bundled list was checked on 2026-12-12 against each server's public sign-in metadata only. No
  account was used, so a vendor may still refuse the redirect back to SPA; the card then shows the
  reason and nothing is saved.
- **Revisit triggers:** hosting a public `https://` SPA Client ID Metadata Document (CIMD) so
  CIMD-only servers (such as PagerDuty) become one-click; servers requiring pre-registered OAuth
  clients; periodic catalog refreshes as vendors add or change DCR support.

## Amendment 2026-12-12: icons, everyday services, page layout and links

The project owner asked for Gmail, Outlook and similar services, a proper icon for every server,
custom servers and the registry search at the top of the page, working Docs links, and SPA's logo
on the sign-in page.

### Service icons

The first version allowed no vendor artwork. That made the list hard to scan, so each bundled entry
now has an icon. Options considered: category icons only (services still look alike), loading each
vendor's favicon (network requests on opening the page, untrusted images), and bundled drawings
(chosen).

- `companion/src/features/settings/mcpIcons.ts` holds one 24 × 24 path and one colour per catalog
  id. Nothing is loaded at run time and no dependency is added.
- Where Simple Icons 16.40.0 (CC0-1.0) has the service's mark, its path data is copied. The marks
  stay trademarks of their owners. SPA uses them only to name the service, in one colour, and the
  page says it is not affiliated with them. If an owner objects, replace the mark with a glyph.
- Services without an openly licensed mark there (such as Slack, Microsoft Outlook, Canva and AWS),
  and marks that are unreadable when small (Zoom, Wix, Cal.com), get an original line drawing.
- An icon is chosen by the bundled catalog entry with **exactly the server's address**, never by its
  name. A registry or custom server that calls itself "Gmail" gets two letters on a tinted tile, with
  a dashed frame if it comes from the registry.
- Icons are decorative (`aria-hidden`); the name is always next to them as text.

### Catalog

The catalog has 87 services: 59 with browser sign-in, 6 without sign-in, 2 with a key and 20 not
supported yet. Public metadata is not enough to decide: several vendors advertise open client
registration but document that only approved apps get in. So an entry offers **Connect** only when
the vendor's documentation does not rule SPA out, and `source_url` is a documentation page for
people, not a metadata file.

| Service | Result | Why |
| --- | --- | --- |
| Gmail, Google Calendar, Drive, Docs, Sheets, Tasks | Not supported yet | [Google](https://developers.google.com/workspace/guides/configure-mcp-servers) has official servers but no dynamic registration. It needs a client ID and secret from the user's own Google Cloud project, marked for an AI-powered agent. |
| Microsoft Outlook & 365 | Not supported yet | [Work IQ](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/claude) needs a work or school account, an app registered in the organization with admin consent, and usage billing. Personal Outlook.com accounts can't use it. |
| Dropbox, Gamma, Ramp, Strava, Vercel | Not supported yet | Their docs limit sign-in to apps they approved or list (Vercel also takes Client ID Metadata Documents). Ramp and Vercel had a Connect button that would have failed. |
| Zoom, Docusign | Not supported yet | Need an app registered with the vendor. |
| Superhuman Mail, Fastmail, Zapier | Connect | Email that works today. Superhuman Mail and Zapier reach Gmail and Outlook accounts through the user's account with them. |
| Semgrep | Address changed | Its docs now name `https://semgrep.dev/api/mcp`. |

SPA does not offer unofficial bridges to Gmail or Outlook. [Square](https://developer.squareup.com/docs/mcp)
documents an allowlist of redirect host names and does not say whether `127.0.0.1` is on it, so its
Connect is untested and may be refused.

### Page, links and sign-in logo

- **Your servers** comes first: one row per server with its icon, state and switch, settings that
  open in place, and **Add custom server**. **Find a server** follows, with one search box. Typing
  filters the bundled list offline. Only the **Search MCP Registry** button sends the text, and the
  page names where it goes. Services SPA can't connect yet are folded away until a search finds them.
- The web view drops links that open a new window, so Docs and Create key did nothing. They now go
  through `mcp.open_link`, which opens remote `https://` pages only, in the user's browser.
- SPA registers with its public project page (`client_uri`) and icon (`logo_uri`), so a service's
  sign-in page can show them. The icon is the one in this repository at a fixed release tag. SPA
  never loads it; the service or the user's browser may fetch it from GitHub. A server that refuses
  these fields is asked once more without them.

**Revisit triggers:** letting the user enter their own OAuth client ID and secret, which would make
the Google, Zoom, Slack, Box and HubSpot servers possible; a hosted Client ID Metadata Document.

## Note — 2026-12-14: connected server logos, tool inspection and sign-in callback page

- **Connected server logos:** Browsing the bundled catalog and registry search remain offline with
  bundled marks only. Once a user explicitly connects an MCP server that has no bundled catalog
  mark, `spa-core` checks `server_info.icons` from the MCP handshake and, for remote `https://`
  servers, falls back to standard raster icons on the connected server's own origin (or its
  parent registrable domain when on a subdomain like `connect.example.dev`, skipping shared
  hosting suffixes). Only verified raster formats (PNG, ICO, JPEG, WebP, GIF — never SVG) up to
  128 KiB are accepted, cached in memory as `data:` URIs, and passed through `state.get` so the
  companion web view never performs external network requests.
- **Inspecting connected tools:** Connected servers in **Your servers** (and connected catalog
  cards) let the user expand the server's tool count badge to inspect every tool's name,
  description, approval state, and input parameters, with an inline filter for large servers.
- **Sign-in callback page:** Both MCP OAuth (`mcp_oauth.py`) and ChatGPT OAuth (`chatgpt_auth.py`)
  render one shared, offline, self-contained HTML page (`shared/oauth_page.py`) matching SPA's
  visual style, scrubbing `?code=` and `?state=` from the browser URL bar with
  `history.replaceState`, and offering a close-tab action.
