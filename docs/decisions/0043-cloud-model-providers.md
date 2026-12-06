# ADR-0043: Cloud models through OpenRouter and the ChatGPT plan

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** project owner
- **Related:** [ADR-0007](0007-inference-engine.md) (model interface),
  [ADR-0012](0012-permission-approval-policy.md), [ADR-0017](0017-computer-use-perception.md),
  [ADR-0028](0028-chat-compaction.md), [ADR-0030](0030-vision.md),
  [ADR-0031](0031-remote-mcp-servers-and-secrets.md), [ADR-0041](0041-fewer-approvals.md);
  open question Q-021; Q-002 (final base model) is not changed

## Context

Users asked to run SPA with models they already pay for or like, not only the local GGUF
models and SPA's own fine-tunes: GPT through a ChatGPT subscription, Claude through a Claude
subscription, Gemini through Google's Antigravity / AI Pro subscription, and any model through
OpenRouter.

What constrains the choice:

- **Local first (AGENTS.md §3.1).** Inference is on-device by default; anything that leaves the
  device must be explicit, visible and under the user's control. With a cloud model, everything
  the model reads leaves the device: the chat, the About you profile and saved facts, file text
  and pages the tools read, window contents, and screenshots when vision is on.
- **No telemetry (§3.2).** SPA must add nothing of its own to what goes out.
- **The model interface already allows it (ADR-0007).** `spa_model.ModelBackend` has one
  `generate` call; `OpenAICompatBackend` already speaks the OpenAI chat format and refuses
  non-loopback hosts unless `allow_remote=True`.
- **Secrets.** ADR-0031 gave SPA a DPAPI-encrypted secret store that keeps keys out of
  `config.json`, events, the audit log and errors.
- **The providers' own rules** decide which subscriptions may be used (checked 2026-12-05,
  sources below):
  - **ChatGPT plan: allowed.** OpenAI's "Sign in with ChatGPT" lets a user spend their Go, Plus,
    Pro or Business allowance in other apps. At launch it is open to open-source projects and
    personal apps that run locally, through self-serve registration: no client secret and no
    partner key. SPA is Apache-2.0 and runs on the user's computer; while the repository is
    private, its eligibility rests on running locally.
  - **Claude Pro / Max: not allowed.** Anthropic's terms keep subscription sign-in to Claude's
    own apps; other apps must use API keys.
  - **Antigravity / Google AI Pro: not allowed.** Google's terms bar its sign-in tokens in
    software outside its own runtime.
  - **OpenRouter: allowed**, with an API key, an OpenAI-compatible endpoint and many models.

## Options considered

### Option A — Stay local only
- Pros: nothing ever leaves the device.
- Cons: users who want a strong model, or whose PC cannot run one, cannot use SPA.

### Option B — Every API key provider (OpenAI, Anthropic, Gemini, custom URLs) plus the ChatGPT plan
- Pros: the widest choice.
- Cons: more backends to keep working (Anthropic needs its own SDK); OpenRouter already
  reaches the same models with one key.

### Option C — OpenRouter and the ChatGPT plan only *(chosen by the user, 2026-12-05)*
- Pros: one key reaches most hosted models; ChatGPT subscribers use what they pay for; no new
  dependency (both speak HTTP that the standard library handles).
- Cons: no direct provider keys; the ChatGPT route is a preview on OpenAI's side and may change.

### Option D — Reuse Claude or Antigravity subscription sign-ins
- Rejected: against Anthropic's and Google's terms; users' accounts can be suspended.

## Decision

Option C. Claude and Google subscriptions are not offered; the Model page says why and that
their models are reachable through OpenRouter.

1. **Off until the user turns it on.** The local model stays the default. On the Model page the
   user picks where the model runs: this computer, OpenRouter or ChatGPT. Choosing a cloud
   provider shows one confirmation naming what leaves the device: "Your chats, what SPA reads
   for you (files, pages, windows) and your About you profile go to <provider> while this model
   is in use." While a cloud model is in use, llama-server is stopped to free memory.
2. **Always visible.** The chat header, the character's menu and every approval card say
   "Cloud · <provider> · <model>". The audit log records each call's provider, model and token
   counts, never its content. Nothing falls back on its own: a cloud error says so and points
   to the Model page; the local model never switches to the cloud.
3. **Images stay home unless the user says otherwise.** Screenshots and other images go to a
   cloud model only if the user turns on "Send images" for that provider (off by default).
   Without it the model gets text only. Images are still never stored (ADR-0030).
4. **Keys and tokens in the secret store only** (ADR-0031): `model/openrouter/api_key`,
   `model/chatgpt/oauth/tokens`, `model/chatgpt/client`. Never in `config.json`, events, logs,
   errors or the companion. The store's masking already covers values under `…/oauth/tokens`.
5. **SPA adds nothing.** No analytics headers (OpenRouter's optional `HTTP-Referer` and
   `X-OpenRouter-Title` are not sent). The ChatGPT host ID is a random per-install value that
   OpenAI's protocol requires.
6. **The same policy for every model.** Approvals, the kill switch, budgets and the taint rules
   (ADR-0012, ADR-0016, ADR-0041) are code, so they apply unchanged. The provider is the
   processor the user chose, not a tool: a model call is not "sending data off the computer" in
   the ADR-0041 sense; tools that send still ask as before. Chat summaries (ADR-0028) use the
   active model, so with a cloud model they run there too; the confirmation covers this.
7. **OpenRouter.** Fixed base URL `https://openrouter.ai/api/v1` (users cannot point SPA at
   another host, so the loopback-only rule for model servers stays). The API key goes in the
   secret store. The model list comes from `GET /models` when the user asks, limited to models
   that take tools; a model's `context_length` sets SPA's context budget. "Only providers that
   keep no data" is a switch, on by default, sent as `provider: {"zdr": true}`.
8. **ChatGPT plan.** The flow OpenAI documents for open-source apps:
   - Sign-in is started only by the user. OAuth 2.0 authorization code with PKCE (S256), state
     and nonce; redirect `http://127.0.0.1:<free port>/auth/callback`; 5-minute timeout.
     First sign-in uses `client_id=dynamic_agent_client` with `agent_name_hint=SPA` and a stable
     `ext_agent_host_id` (`urn:uuid:…`, saved before the first sign-in); the issued client ID
     comes back on the callback and is used from then on. Scopes: `openid profile email
     offline_access resource.invoke chatgpt.tokens.use.direct`, resource
     `https://api.openai.com/v1`.
   - **The ID token is checked without a signature check.** It comes straight from OpenAI's
     token endpoint over TLS, which OpenID Connect allows in place of checking the signature;
     SPA still checks issuer, audience (the issued client ID), expiry and nonce, and uses it
     only for the account's e-mail shown on the Model page. No JWT library is added.
   - Refreshes run one at a time and keep the rotated refresh token. A refresh the server
     refuses for good clears the tokens and shows "Sign in again"; SPA never opens a browser
     on its own. Sign-out revokes the refresh token.
   - Calls go to `POST https://api.openai.com/v1/responses` with `store: false` and
     `stream: true`, the system prompt as `instructions`, later system notes as developer
     messages, and none of the fields the route refuses (temperature, max output tokens and
     others). Tools are sent in one namespace, as the route asks. Models come from
     `GET /v1/models` (`visibility == "list"`); their context size is not published, so SPA
     budgets 128,000 tokens.
   - The Model page shows "Using ChatGPT plan" with a "Manage usage" link
     (`https://chatgpt.com/settings/usage`). Usage-limit errors say so and link there.
   - **Reasoning items are not kept between calls**: with `store: false` they would need
     `include: ["reasoning.encrypted_content"]`, which the route's docs neither allow nor
     forbid. Each call still gets the whole visible history.
9. **Tests use local fake servers only**; no test reaches OpenRouter or OpenAI. The first real
   sign-in and the first real OpenRouter call are made by the user.

**Not confirmed by OpenAI's documentation (2026-12-05), to check on the first real use:**
whether plain top-level function tools work without a namespace; where token usage sits in
the stream (SPA reads `response.usage` of `response.completed`, the general Responses shape).

## Consequences

- Users can use the model they want, and SPA stays local by default with every cloud use
  labelled.
- Two remote backends need tests against fake servers. The ChatGPT route may change while it
  is a preview; its request is built in one function so a change stays small.
- Hosted models are far stronger than the 2–9B local ones; evaluation (ADR-0015) keeps
  measuring the local models on their own, so cloud results don't hide local regressions.
- The local fine-tuning plan and Q-002 are unchanged.

**Revisit triggers:** Anthropic or Google allow other apps to use their subscriptions; OpenAI
ends or restricts the ChatGPT plan route for open-source apps; OpenRouter changes its data
retention terms; users ask for direct provider keys, per-chat model choice, or routing between
local and cloud.

## Sources (read 2026-12-05)

- OpenAI, [Sign in with ChatGPT](https://developers.openai.com/siwc),
  [open-source token sharing](https://developers.openai.com/siwc/token-sharing-open-source),
  [sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in),
  [models and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference),
  [help: using your ChatGPT plan in other apps](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
- Anthropic, [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- Google Antigravity terms, as reported by
  [InfoWorld](https://www.infoworld.com/article/4255695/google-limits-antigravity-bans-to-the-coding-tool-spells-out-banned-agent-setups.html)
- OpenRouter, [provider routing](https://openrouter.ai/docs/guides/routing/provider-selection),
  [models API](https://openrouter.ai/docs/api-reference/list-available-models),
  [zero data retention](https://openrouter.ai/docs/guides/privacy/zero-data-retention)
