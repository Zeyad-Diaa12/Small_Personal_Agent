# ADR-0033: Hardware-aware model performance

- **Status:** Accepted; extended by [ADR-0074](0074-memory-and-disk-budget.md) (old prompts kept in memory)
- **Date:** 2026-12-03
- **Deciders:** project owner
- **Related:** extends [ADR-0003](0003-target-hardware-tiers.md) (tiers), [ADR-0007](0007-inference-engine.md)
  (llama.cpp), [ADR-0020](0020-packaging-distribution.md) (installer, downloads after
  confirmation) and [ADR-0030](0030-vision.md) (projector memory); evidence in the
  [CUDA vs Vulkan experiment](../../experiments/2026-12-01-qwen3-4b-tool-calling-baseline/README.md)

## Context

The installed preview ships only the CPU build of llama.cpp, so a PC with a graphics card
runs the model on the CPU. Setup also guesses its settings:

- memory is estimated as file size plus a flat 0.05 GB per 1k tokens of context;
- a model goes on the GPU entirely or not at all (`gpu_layers` 99 or 0);
- threads are half the logical CPUs.

Real needs differ a lot by model. Qwen 3.5 keeps a KV cache on only some of its layers, so
the flat estimate overstates its context cost several times. A model that almost fits on a
GPU runs fully on the CPU instead of mostly on the GPU. Nothing is ever measured.

From the experiment on an RTX 4060 Laptop GPU:

- Vulkan generates about as fast as CUDA (78.6 vs 81.7 tokens/s) and processes prompts
  about 1.75× slower;
- the Vulkan build is 38 MB; CUDA is 354 MB plus a 243 MB runtime, and works only on NVIDIA;
- Vulkan's default Flash Attention path changed the model's output on build b12870.
  With Flash Attention off, Vulkan's results matched CUDA's exactly.

## Options considered

### Option A: Exact sizing only (CPU)

- Pros: smallest change.
- Cons: the GPU in most gaming and creator PCs stays unused, which is the biggest loss.

### Option B: GPU runtime plus exact sizing

- Pros: uses the GPU; sizes from facts instead of guesses.
- Cons: still picks between setups by estimate, not by measured speed.

### Option C: GPU runtime, exact sizing and an on-device speed test (chosen)

- Pros: picks the setup that is actually fastest on this PC, and finds broken backends
  (like the Flash Attention problem) before the user meets them.
- Cons: about 20–40 seconds of measuring on first setup, plus the code to do it.

## Decision

1. **Runtimes.** Windows gets two pinned llama.cpp builds of the same release: CPU (as
   today) and **Vulkan**, which works on NVIDIA, AMD and Intel GPUs. Like every download,
   they are pinned by SHA-256. CUDA is not shipped: it is larger, NVIDIA-only, and
   generates no faster.
   - Whether the installer carries Vulkan or downloads it at setup is decided when the
     installer is built and recorded in its experiment. Either way nothing downloads
     without the user's confirmation (ADR-0020).
   - Flash Attention is **off** on Vulkan until the eval harness shows a newer build gives
     the same answers with it on.
2. **Exact sizing from the model file.** SPA reads the GGUF header itself (a small reader,
   no new dependency): layer count, which layers have attention, KV heads and head
   sizes, and tensor sizes. From these it computes:
   - weights per layer, KV cache bytes for a given context and cache type, and the
     projector's memory (ADR-0030);
   - **partial offload:** the number of layers that fit in a share of free VRAM, instead of
     all or nothing;
   - **KV cache type:** f16 when it fits, q8_0 when that fits a larger context or more
     layers, and never lower than q8_0;
   - **threads:** physical cores, not logical ones.
3. **Speed test.** On first setup, and from a "Measure again" button in Settings → Model,
   SPA starts the candidate setups (at most three) in turn:
   - each runs a fixed prompt of about 1,000 tokens, then generates 128 tokens;
   - SPA reads llama-server's own `timings` (prompt and generation tokens per second) and
     checks the answer is well formed, so a broken backend is dropped;
   - it chooses the fastest setup that meets a minimum speed (10 tokens/s generation),
     preferring the larger model when the speeds are close.

   Results are stored locally with a hardware fingerprint (CPU, RAM, GPU name and driver,
   runtime build). A changed fingerprint offers a new test; it never runs by itself
   unasked. The Model page shows the measured speeds next to each setup.
4. **The user stays in charge.** Light, Balanced and High remain, now sized and measured as
   above, and every value can still be changed by hand. Measuring only reads; it never
   downloads anything.

## Consequences

- PCs with a GPU become several times faster in the installed app, and the profiles show
  real numbers instead of estimates.
- The installer or first setup grows by about 38 MB for Vulkan.
- SPA owns a GGUF header reader. It must reject malformed files safely, because a model
  file is untrusted input; it gets fuzz-style tests.
- A short wait on first setup. It is shown with progress and can be skipped, in which case
  the sized setup is used unmeasured.
- **Revisit triggers:**
  - a llama.cpp release where Vulkan Flash Attention passes the eval harness;
  - CUDA becoming much faster at generation for SPA's models;
  - macOS and Linux targets (Metal; Vulkan on Linux);
  - users reporting that the test takes too long.

## Implementation notes (2026-12-03)

- **Vulkan is downloaded at first setup, not carried by the installer.** First-run setup
  already downloads the model after the user confirms, so the pinned Vulkan build (39 MB) joins
  that download and the installer stays at about 35 MB. Someone who points SPA at model files
  they already have gets a "Download · 39 MB from GitHub" button on the Model page instead.
- **What runs.** `runtime/benchmark.py` measures at most three setups: the CPU build with one
  thread per physical core, SPA's Vulkan build on the best dedicated GPU (sized by
  `runtime/sizing.py`, f16 cache), and the user's own llama-server when they set one (a CUDA
  build, say). The model is paused first (model state `measuring`), so the GPU's free memory
  does not count it. After the test the fastest setup is saved through the normal settings
  path, and the model starts again.
- **Results** are kept in `performance.json` in the data folder with a fingerprint of the
  CPU, RAM, GPU, model file, context, vision and the Vulkan runtime. A changed fingerprint
  shows "Measure again" on the Model page; nothing runs by itself.
- **Light, Balanced and High were replaced by one model list** (2026-12-03, after user
  testing). The profiles changed the model as a side effect: with vision on, Balanced
  silently switched from the 4B to the 2B model. They also applied only after Save, and they
  showed one family at a time. The Model page now has:
  - **Your model:** its state, with one fix button when it cannot start (download the file,
    install llama.cpp), plus Chat memory (8k, 16k or 32k tokens) and See the screen. These
    apply at once.
  - **A list of all five catalog models,** each pinned by SHA-256 and revision. Each shows
    where it runs here (GPU, partly on the GPU, CPU or too big), its memory, whether it is
    on this computer, and one button: Use, or Download with its size. Choosing one sizes it
    from the file (runtime, `--device`, layers, cache), saves it and starts it in one step
    (`model.use`). A missing file is downloaded after that button, then used.
  - **A model on the CPU while the GPU could take it** gets a "Use the GPU" offer. A faster
    setup is offered, never assumed.
  - **One "Best fit" badge** for the family in use: the largest model the GPU holds
    entirely, else the largest the memory holds on the CPU.
  - **Only Long chats and Advanced** still need Save.
- **Measured on the reference laptop** (i7-13700HX, RTX 4060 Laptop 8 GB, Qwen 3.5 4B,
  16k context): CPU 138 / 17 tokens per second (reading / writing), Vulkan 2,041 / 63.5,
  CUDA 2,731 / 70.6. The whole test took about 32 seconds.

**Note (2026-12-05): falling back to the processor.** On another PC the Vulkan build stopped
while loading the model, and SPA showed only an error. When llama-server exits while loading
on a GPU, SPA keeps that log as `llama-server-gpu.log` and starts the model on the CPU build;
the Model page says why and suggests a newer graphics driver.

**Note (2026-12-10): the installer carries Vulkan.** This replaces "Vulkan is downloaded at
first setup" above; the decision itself left that choice open. On a user's PC the download never
arrived and the model stayed on the CPU. Someone who already had a model file, or whose setup ran
before the GPU build existed, also had to find a button for it. The installer now carries the
pinned Vulkan build in `runtime/llama-vulkan/`, so using a graphics card needs no download. It
is larger for it. A PC that already runs the model on the CPU is still offered the GPU rather
than switched to it, and a copy downloaded earlier counts as SPA's own build, not the user's.
Run from source, SPA downloads it as before.

## Note (2026-12-12): screenshots are capped at 640 tokens on Vulkan

With Flash Attention off, the vision encoder needs memory for every pair of image patches. On the
RTX 4060 Laptop with Qwen 3.5 4B, a 1280x760 screenshot took 0.7 s at 640 image tokens, 1.0 s at
880 and **19 s** from about 900 on, where part of the work leaves the graphics card. SPA's
screenshots were just above that point, and a screenshot is encoded again whenever an earlier
message changes. SPA now passes `--image-max-tokens 640` on Vulkan for projectors that turn a
larger image into more tokens (read from the projector's own header). Flash Attention stays off
for the reason above; this limit goes when it can be turned on.
