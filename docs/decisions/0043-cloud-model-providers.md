# ADR-0043: Models from cloud providers, chosen by the user

- **Status:** Proposed
- **Date:** 2026-12-05
- **Related:** [ADR-0007](0007-inference-engine.md) (model interface),
  [ADR-0012](0012-permission-approval-policy.md), [ADR-0017](0017-computer-use-perception.md),
  [ADR-0022](0022-eval-harness-dependencies.md), [ADR-0028](0028-chat-compaction.md),
  [ADR-0030](0030-vision.md), [ADR-0031](0031-remote-mcp-servers-and-secrets.md),
  [ADR-0041](0041-fewer-approvals.md); open question Q-002 (final base model) is not changed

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
  `generate` call; `OpenAICompatBackend` already talks to any OpenAI-style
  `/v1/chat/completions` server and refuses non-loopback hosts unless `allow_remote=True`.
- **Secrets.** ADR-0031 gave SPA a DPAPI-encrypted secret store that keeps keys out of
  `config.json`, events, the audit log and errors.
- **The providers' own rules** decide which subscriptions may be used at all
  (checked on 2026-12-05, sources below):
  - **ChatGPT plan: allowed.** OpenAI's "Sign in with ChatGPT" lets a user spend their Go, Plus,
    Pro or Business allowance in other apps. At launch it is open to open-source projects and
    personal apps that run locally, which SPA is (Apache-2.0, on-device), through self-serve
    client registration: no client secret and no partner key. OAuth with PKCE and a
    `127.0.0.1` redirect. Calls go to the Responses API (`store: false`, streaming), models are
    listed at runtime, tools and image input work. Users can set a weekly per-app cap in
    ChatGPT; OpenAI asks apps to show "Using ChatGPT plan" with a "Manage usage" link.
  - **Claude Pro / Max: not allowed.** Anthropic's terms say subscription OAuth is for Claude's
    own apps and Claude Code. Third-party apps may not offer Claude.ai login or route requests
    through plan credentials, and must use API keys (or Anthropic's linked billing).
  - **Antigravity / Google AI Pro: not allowed.** Google's Antigravity terms bar using its OAuth
    tokens in third-party software outside its own runtime; offenders lose Antigravity access.
    Google points third-party agents to a Gemini API key from Google AI Studio.
  - **OpenRouter: allowed.** An API key, an OpenAI-compatible endpoint, and hundreds of models.
    Requests can be limited to zero-data-retention endpoints (`provider.zdr`).

## Options considered

### Option A — Stay local only
- Pros: nothing ever leaves the device; no new code or risk.
- Cons: users who want a strong model, or whose PC cannot run one, cannot use SPA.

### Option B — API keys, one OpenAI-compatible client
OpenRouter, OpenAI, Google Gemini (its OpenAI-compatible endpoint) and any other
OpenAI-compatible URL through `OpenAICompatBackend` with `allow_remote=True`; Anthropic through
its OpenAI-compatible endpoint too.
- Pros: no new dependency; one code path.
- Cons: Anthropic's compatibility layer is meant for trying it out, not for production use, and
  it drops prompt caching, which makes SPA's long, stable system prompt and tool list far
  cheaper. No subscriptions at all.

### Option C — B, plus native backends where they matter, plus the ChatGPT plan *(recommended)*
- OpenAI-compatible client (existing, stdlib only) for **OpenRouter, OpenAI API keys, Gemini API
  keys and custom URLs**.
- A **native Anthropic backend** on the Messages API through the official `anthropic` Python SDK
  (MIT), with prompt caching on the system prompt and tools, for **Anthropic API keys**.
- A **ChatGPT plan backend**: "Sign in with ChatGPT" (OAuth + PKCE, loopback redirect, tokens in
  the secret store, refresh serialized) and the Responses API over streaming HTTP, models
  listed at runtime.
- Claude and Google *subscriptions* are not offered, because their providers forbid it; the
  Model page says so and points to the API key instead.
- Pros: every route the providers allow; good cost on Anthropic; nothing against anyone's terms.
- Cons: three backends to keep working; one new dependency; the ChatGPT route is a preview on
  OpenAI's side and may change.

### Option D — Also reuse Claude or Antigravity subscription tokens
- Cons: against Anthropic's and Google's terms; users' accounts can be suspended. Rejected.

## Decision (proposed)

Option C, with these rules:

1. **Off until the user adds one.** Local models stay the default. A cloud model is added on the
   Model page (provider, key or sign-in, model), and choosing it shows one plain confirmation
   naming what leaves the device: "Your chats, what SPA reads for you (files, pages, windows)
   and your About you profile go to <provider> while this model is in use."
2. **Always visible.** While a cloud model is active, the chat header, the companion's menu and
   every approval card show "Cloud · <provider> · <model>". The audit log records the provider,
   model and token counts of each call, never its content. Nothing falls back silently: a cloud
   failure says so and offers the local model; a local failure never switches to the cloud.
3. **Images stay home unless the user says otherwise.** Screenshots and other images go to a
   cloud model only if the user turns on "Send images to <provider>" for it (off by default).
   Without it, a cloud model gets the accessibility text only (ADR-0017 order already allows
   this). Images are still never stored (ADR-0030).
4. **Keys and tokens in the secret store only** (ADR-0031), under `model/<provider>/…`; never
   in `config.json`, events, logs, errors or the companion. Remote URLs must be `https`, with no
   user info (the ADR-0031 URL rule).
5. **SPA adds nothing.** No analytics headers (OpenRouter's optional `HTTP-Referer` / `X-Title`
   are not sent), no IDs beyond what the provider's protocol requires (the ChatGPT host ID is a
   random per-install value). OpenRouter's "zero-data-retention endpoints only" is offered as a
   switch, on by default.
6. **The same policy for every model.** Approvals, the kill switch, budgets and the taint rules
   (ADR-0012, ADR-0016, ADR-0041) are code, not prompts, so they apply unchanged. The model
   provider is the processor the user chose, not a tool, so a model call is not "sending data
   off the computer" in the ADR-0041 sense; tools that send still ask as before.
7. **Chat summaries (ADR-0028/0034)** use the active model, so with a cloud model they run in the
   cloud too; the confirmation in item 1 covers this.
8. **ChatGPT plan specifics.** Sign-in is started only by the user, opens the system browser,
   listens on `127.0.0.1` with a state and nonce check and a 5-minute timeout, and shows "Using
   ChatGPT plan" with a "Manage usage" link. Sign-out revokes the token.
9. **Dependencies:** `anthropic` (MIT) is added for the Anthropic backend (an ADR-0022 note). The
   OpenAI-compatible and ChatGPT backends use the standard library, like today's client.

## Consequences

- Users can use the model they want, and SPA stays local by default with every cloud use labelled.
- Three remote backends need tests against local fake servers; no test calls a real provider.
- Hosted models are far stronger than the 2–9B local ones; evaluation (ADR-0015) must keep
  measuring the local models on their own, so cloud results don't hide local regressions.
- The local fine-tuning plan and Q-002 are unchanged.

**Revisit triggers:** Anthropic or Google allow third-party use of their subscriptions; OpenAI
ends or restricts the ChatGPT plan route for open-source apps; a provider changes its data
retention terms; users ask for per-chat model choice or routing between local and cloud.

## Sources (read 2026-12-05)

- OpenAI, [Sign in with ChatGPT](https://developers.openai.com/siwc),
  [open-source token sharing](https://developers.openai.com/siwc/token-sharing-open-source),
  [cookbook](https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt),
  [help: using your ChatGPT plan in other apps](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
- Anthropic, [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance);
  [The Register, 2026-02-20](https://www.theregister.com/software/2026/02/20/anthropic-clarifies-ban-on-third-party-tool-access-to-claude/5014546)
- Google Antigravity terms, as reported by
  [InfoWorld](https://www.infoworld.com/article/4255695/google-limits-antigravity-bans-to-the-coding-tool-spells-out-banned-agent-setups.html)
- OpenRouter, [zero data retention](https://openrouter.ai/docs/guides/privacy/zero-data-retention)
