# runtime/

The local model runtime: supervising `llama-server` (`llama.py`), detecting the hardware and
suggesting model setups, with each model's vision projector and its memory cost (`profiles.py`),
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
- `setup.py` pins the CPU and Vulkan llama.cpp builds that first-run setup downloads.
