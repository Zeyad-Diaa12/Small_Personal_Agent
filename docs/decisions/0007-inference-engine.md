# ADR-0007: llama.cpp (GGUF) as the primary local inference engine

- **Status:** Accepted (direction; to be confirmed by Phase 1 benchmarks)
- **Date:** 2026-11-30
- **Related:** Q-003, [ADR-0003](0003-target-hardware-tiers.md) (tiers), [ADR-0004](0004-base-model-selection-process.md) (model interface), [ADR-0005](0005-os-targets.md) (OS), [ADR-0006](0006-languages-and-python-tooling.md) (Python)

## Context

SPA must run its model locally on all three hardware tiers (CPU-only to discrete GPU and Apple
Silicon) and, over time, all three OSes. Training and evaluation have different needs from
running the model on a user's machine.

## Options considered

- **llama.cpp / GGUF:** CPU, CUDA, ROCm, Metal and Vulkan on Windows, macOS and Linux. Strong CPU
  performance, many quantization levels, small footprint, Python bindings, grammar-constrained
  output (useful for structured tool calls). MIT licensed.
- **Ollama:** easy, built on llama.cpp, but adds a separate daemon and model store, with less
  control.
- **ONNX Runtime GenAI:** strong on Windows (DirectML) and NPUs, but fewer ready-made models and
  more conversion work.
- **MLX:** fastest on Apple Silicon, but Apple only.
- **Hugging Face Transformers:** universal but heavy; right for training and evaluation, not for
  users.
- **vLLM / SGLang:** built for server GPUs; out of scope.

## Decision

1. **llama.cpp with GGUF models is the primary engine** for running SPA on users' devices on all
   tiers and OSes. Python access is through bindings or a local llama.cpp server process; which
   one is decided when the agent core is built.
2. **Hugging Face Transformers (PyTorch) is the reference stack** for training, fine-tuning and
   evaluation. Trained models are converted to GGUF for deployment, and evaluation checks that
   quantized GGUF models do not lose unacceptable quality compared with the reference.
3. **All engines sit behind the model interface** (ADR-0004). The agent core never calls engine
   APIs directly.
4. **Secondary engines may be added by ADR** when measurements justify them: ONNX Runtime
   GenAI for Windows NPUs/DirectML, and MLX for macOS.
5. **Confirmation:** Phase 1 benchmarks llama.cpp on representative T1 and T2 hardware. The
   direction is revisited if it fails the ADR-0003 budgets, or if an alternative is clearly
   better on a tier (e.g. more than ~30% faster or using clearly less memory at equal quality).

## Consequences

- The model shortlist (ADR-0004) must have good GGUF conversion and quantization support. A
  model that converts poorly is a negative criterion.
- One model format across tiers and OSes simplifies packaging and model downloads (Q-017, Q-018).
- Quantization quality loss becomes a standard part of evaluation (Q-016).
- Revisit triggers: see Decision §5.

**Note (2026-12-02, ADR-0030):** llama-server also loads the model's vision projector
(`--mmproj`) when the user turns vision on for that model. `Message` in the model interface
can carry images, sent as data URLs.
