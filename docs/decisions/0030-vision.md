# ADR-0030: Letting the model see screenshots

- **Status:** Accepted
- **Date:** 2026-12-02
- **Related:** the third rung of perception in [ADR-0017](0017-computer-use-perception.md)
  (API → accessibility tree → vision); llama.cpp from [ADR-0007](0007-inference-engine.md);
  downloads only after the user asks, from [ADR-0020](0020-packaging-distribution.md);
  computer use from [ADR-0026](0026-computer-use-cua-driver.md) and
  [ADR-0029](0029-deferred-tools.md); memory needs from the setups of
  [ADR-0024](0024-first-preview-runtime.md)

## Context

Computer use reads windows as accessibility trees. Some things are only visible: canvases,
images, custom-drawn controls, whether a result looks right. Qwen 3.5 and Gemma 4 can see
images through a vision projector (an `mmproj` GGUF file) that llama.cpp loads beside the
model. The user asked for vision now, switchable per model, recommended in Settings, with
the hardware needs recalculated to include it.

## Options considered

### Option A: The model's own projector, loaded by llama-server, per model (chosen)

- Pros: stays on the device; one process; the same interface for both model families.
- Cons: more memory (measured below); the projector is a separate download.

### Option B: A separate captioning model

- Cons: a second model to run and ship; its captions lose detail the agent needs.

### Option C: No vision; accessibility trees only

- Cons: blind to canvases and images, which the user wants covered.

## Decision

1. **Per model.** `ModelSettings.vision` and `ModelSettings.projectors` map a model's alias to
   on/off and to its projector file. Each model keeps its own choice when the user switches
   setups. Vision is active only when it is on for the model in use **and** its projector is
   on disk (or the user runs their own server).
2. **Runtime.** `llama-server` gets `--mmproj <file>` when vision is active. Only changes that
   affect `llama-server` restart it; another model's vision choice does not.
3. **Download.** SPA's catalog (`runtime/profiles.py`) records, for each model, the projector's
   Hugging Face repository, file, size and SHA-256. A projector is downloaded only when the
   user presses its button. It comes only from `huggingface.co` over HTTPS and is checked
   against the SHA-256 before use; a file that fails the check is deleted. Start and finish
   are written to the audit log.
4. **Memory.** A projector costs about its file size plus 0.25 GB. This was measured on
   2026-12-02 with Qwen 3.5 4B at 16k context on the GPU:

   | | GPU memory |
   |---|---|
   | Text only | 3.52 GB |
   | With the projector (0.67 GB file) loaded | +0.87 GB |
   | After encoding images | +0.06 GB more |

   The setup picker counts the projector for every model whose vision is on. So a setup that
   no longer fits falls back to a smaller model or a shorter context; for example, 8 GB holds
   Qwen 3.5 9B without vision but not with it. Each setup card shows its estimate.
5. **Settings.** The Model page lists each model with its projector (ready, or Download with
   size and source) and an on/off switch. While vision is off for the model in use, a
   "Recommended" card suggests turning it on: the agent can then check its work on screen.
6. **Images in a task.** Tool results may carry images; the core passes them on only while
   vision is active:
   - Images go to the model in a user message after the step's tool results, so tool calls
     and results stay paired.
   - Only the newest image is kept in a task; older ones become a one-line note.
   - Image cost is estimated at 1,000 tokens until the server's count corrects it. Measured:
     800×600 took 491 tokens, 1280×720 took 896.
   - Without vision, image results say so and point to `get_window_state`.
7. **Screenshots in computer use.** No screenshot is taken unless vision is active:
   - `get_window_state` takes one only when the model asks (`include_screenshot`), so `zoom`
     can enlarge part of it.
   - `get_desktop_state` is capped at 1280 pixels and refused while a private window is
     visible.
8. **Never stored** (ADR-0017). Images live in memory for the task only:
   - They are stripped before the chat history is saved.
   - The audit log records how many images a result had, never their bytes.
   - Events carry only text previews.

## Consequences

- Measured on 2026-12-02: Qwen 3.5 4B with its projector read a Calculator display correctly
  ("42") from a window screenshot of about 250 tokens. In a full task it asked for window
  screenshots on its own. That task's arithmetic still came out wrong because of the model's
  own clicks, which is a model-quality limit, not a vision one.
- Users without enough memory see that the setup changes when they turn vision on.
- **Revisit triggers:**
  - smaller or quantized projectors become available;
  - the fine-tuned model (Q-002) ships with a different projector;
  - images need to persist (for example a "show me what you saw" view), which would need its
    own ADR under ADR-0017.

**Note (2026-12-25, ADR-0081):** point 8 changes in one way. The last pictures stay in the core's memory until
SPA closes, so the user can see in the chat what SPA saw. Events carry their ids, never their bytes. A desktop
picture can now be one for each display.
