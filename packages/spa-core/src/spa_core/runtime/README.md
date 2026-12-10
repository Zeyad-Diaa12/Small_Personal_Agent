# runtime/

The local model runtime: supervising `llama-server` (`llama.py`), detecting the hardware, and
the model catalog with where each model runs here and its vision projector (`profiles.py`),
and downloading model files the user asked for, checked against their SHA-256 (`downloads.py`,
ADR-0030).

Hardware-aware performance (ADR-0033):

- `gguf.py` reads a model file's header (metadata and tensor sizes) with hard limits, because
  a model file is untrusted input.
- `sizing.py` turns that into memory: weights per layer, KV cache for a context, and how many
  layers fit on a GPU (partial offload included).
- `devices.py` asks a llama-server build which GPUs it can use (`--list-devices`).
- `benchmark.py` is the speed test: up to three setups (CPU, SPA's Vulkan build, the user's
  own llama-server), each timed on a fixed prompt, and the fastest kept.
- `setup.py` pins the CPU and Vulkan llama.cpp builds. The Windows installer carries both;
  first-run setup downloads whichever is missing, as when SPA runs from source.

Cloud models the user chooses instead (ADR-0043):

- `cloud.py` holds the OpenRouter key (in the secret store), builds the backend for the chosen
  OpenRouter or ChatGPT model, audits each call (provider, model, token counts; never
  content) and says provider errors in plain words.
- `chatgpt_auth.py` is the "Sign in with ChatGPT" flow: PKCE on a `127.0.0.1` callback, the
  issued client ID, one refresh at a time, and sign-out that revokes the token.
