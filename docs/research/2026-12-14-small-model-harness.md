# Small models acting through SPA

**Date** 2026-12-14

**Question** How can a local model choose a safe next action, recover from mistakes and
recognize completion across tools, browser pages and Windows applications?

**Sources** The working tree based on 1e80b12, the [prior model study](multi-model-architecture.md),
[evaluation rules](../decisions/0015-evaluation-framework.md), [training rules](../decisions/0019-training-methodology.md)
and the dataset cards linked below, checked 2026-12-14. Research proposal only.

**Summary** First test a single resident model with explicit evidence of the current goal
and the effects of each action. Train on fresh, independently checked tasks that use SPA's
own tools. Keep the original evaluation environments separate. The
[60-case generator pilot](../../experiments/2026-12-14-verified-actions/README.md) checks individual labels only.

## Observations before implementation

- [StepExecutor](../../packages/spa-core/src/spa_core/agent/step_executor.py) validates
  schemas and applies policy. [verify_step](../../packages/spa-core/src/spa_core/agent/verifier.py)
  defaults to a positive result when there is no local postcondition, including non-builtin
  calls. A successful tool return can therefore reach the next step with little evidence.
  Some adapters already verify effects. Preserve [browser fill checks](../../packages/spa-core/src/spa_core/tools/builtin/browser/form.py)
  and [desktop pending choices and checkbox checks](../../packages/spa-core/src/spa_core/integrations/cua/filling.py).
  Promote their evidence into a common result, including partial completion.
- [The controller](../../packages/spa-core/src/spa_core/agent/controller.py) already stops a
  batch after an unconfirmed handoff or a click with no visible effect. A changing sidebar,
  a dialog that merely opened or a different selection can still look like progress.
  [LoopGuard](../../packages/spa-core/src/spa_core/agent/guards.py) lives through compaction
  inside a task. It starts fresh on a new task. Do not confuse a summary with a guard reset.
  In a direct probe of the selection and duplicate checks, the third identical selection was
  refused even with changing result strings. Alternating two targets with changing result
  strings admitted all eight attempts. This isolates those two checks. Other budgets still apply.
- In a second probe, [judge.unresolved](../../packages/spa-core/src/spa_core/agent/judge.py)
  retained an unconfirmed browser click after successful discovery. It lost that warning
  after a successful page or window read, even when the read said nothing about the target.
  A question mark also bypasses the optional self-judge. These findings concern the checks,
  and do not prove that a particular full run reported success.
- [Browser suggestions](../../packages/spa-core/src/spa_core/tools/builtin/browser/form.py)
  can report a choice immediately after clicking it. A late list can also leave plain typed
  text as the only evidence. Check the owning control and committed item after the update.
  A free-text field that accepts arbitrary input must still work.
- [Automatic capture](../../packages/spa-core/src/spa_core/integrations/cua/driver.py) on
  unchanged clicks considers the overall control count. An accessible toolbar can hide an
  unreadable canvas. [sees_images](../../packages/spa-core/src/spa_core/config/models.py)
  checks configuration and projector presence or an external URL. It cannot alone prove
  the active backend accepted a specific image. [The context pipeline](../../packages/spa-core/src/spa_core/agent/context_pipeline.py)
  keeps only the newest screenshot from a batch. A capture in driver memory therefore
  needs a separate check that it actually reached this model turn.

### Reproduce the isolated checks

Run with `uv run --offline python` from the repository root. These calls exercise only
in-memory helpers. They do not drive any application.

```python
from spa_core.agent.guards import LoopGuard
from spa_core.agent.judge import Step, unresolved
from spa_model import ToolCall

pending = Step("browser_click", {"n": 17}, "No visible change", "unconfirmed")
for tool in ("find_tools", "browser_read", "computer__get_window_state"):
    print(tool, unresolved([pending, Step(tool, {}, "Read another view", "ok")]) == pending)
for mode in ("identical", "varying", "alternate"):
    guard = LoopGuard(12)
    admitted = 0
    for i in range(8):
        k = i % 2 if mode == "alternate" else 0
        call = ToolCall("computer__click", {"label": ("Group", "Panel")[k]})
        target = ("scope", k)
        if guard.check_selection(target) or guard.check_duplicate_call(call):
            break
        guard.after_change(target)
        guard.record_call_result(call, "same" if mode == "identical" else f"display {i}")
        admitted += 1
    print(mode, admitted)
```

## Candidate data sources

The strongest common source is a set of fresh tasks run through the same tools the student
will receive. Public sources serve narrower purposes. No external rows were downloaded
for the pilot. These are candidates pending a pinned revision, field provenance, permitted
uses, attribution and a privacy review.

| Need | First candidate | Boundary |
| --- | --- | --- |
| Call, ask, decline or answer directly | [When2Call](https://huggingface.co/datasets/nvidia/When2Call) | CC BY 4.0. Inspect only `train_sft` and later `train_pref`. Keep test and BFCL overlaps out. |
| MCP tool choice and recovery | [Toucan-1.5M](https://huggingface.co/datasets/Agent-Ark/Toucan-1.5M) | Apache 2.0 card. Select by generator and server, scrub outputs and replay against a local equivalent. Partial failures are deliberately present. LLM scores cannot serve as ground truth. |
| More argument and tool diversity | [ToolACE](https://huggingface.co/datasets/Team-ACE/ToolACE) or [Nemotron Agentic v1](https://huggingface.co/datasets/nvidia/Nemotron-Agentic-v1) | Apache 2.0 and CC BY 4.0 respectively. Audit generation and upstream rights per subset. Execute remapped calls offline before accepting them. |
| Browser actions | New local pages with independent DOM and server-state assertions | [MiniWoB++](https://github.com/Farama-Foundation/miniwob-plusplus) is a useful MIT environment reference. Keep benchmark tasks separate. [Mind2Web](https://huggingface.co/datasets/osunlp/Mind2Web) also states research-only intent. [WebLINX](https://huggingface.co/datasets/McGill-NLP/WebLINX) lists CC BY-NC-SA. Do not pool them into the distributable pilot. |
| Desktop actions | New controlled Windows fixtures. Inspect [AgentNet](https://huggingface.co/datasets/xlangai/AgentNet) for human task diversity | MIT card. Its recorder captures accessibility trees, but the [published sample](https://huggingface.co/datasets/xlangai/AgentNet/raw/main/README.md) shows screenshots, synthesized text and coordinate actions. Verify actual tree availability and one-to-one alignment before converting anything. Discard untraceable rows and synthetic reasoning. |
| Visual grounding | Original generated interfaces, [GroundCUA](https://huggingface.co/datasets/ServiceNow/GroundCUA) as a possible external comparison | MIT card. An annotated location tests identification. It says nothing about whether an action worked. Keep screenshot rights and private information under separate review. |

The [MolmoWeb human trajectory card](https://huggingface.co/datasets/allenai/MolmoWeb-HumanTrajs)
identifies external generators for instructions. Exclude such fields unless training rights
are established. A dataset license alone cannot settle every upstream permission.

## What changed after the debate

**Opus 5.5** initially wanted the model to predict each mutation's effect. **Neon 4**
gave a counterexample. Applying an operation before entering its operand can satisfy every
predicted transition while producing the wrong answer. Predicting the exact wording of
a temporary message or redirect is brittle too. Opus withdrew mandatory model-authored
checks and its proposal to store attempts in the memory database.

**Neon 4** wanted early fine-tuning. **Opus 5.5** questioned whether a few historical
failures establish a performance ceiling. A flawed success detector would mislabel training
runs. Neon accepted a controlled harness comparison first. Both favored one resident
multimodal student and corrections at the first wrong step. They differed over how long
failed attempts should survive. I recommend task RAM across summary rewrites, with a new
read on explicit continuation. Defer persistent history and any protocol change to an ADR.

## First implementation pass to test

1. **Preserve unresolved effects.** Track goal, confirmed subgoals, pending action,
   evidence source and next safe operation outside the prose summary. Distinguish call
   accepted, target changed and goal satisfied. Let the adapter derive checks. After an
   MCP write, use a trustworthy receipt or an authorized read of that same object.
   If the effect is uncertain, do not retry a consequential action. Report exactly what
   remains unconfirmed. A clarification event should be explicit, independent of punctuation.
2. **Narrow the decision.** Present relevant enabled tools, real schemas and a way to
   discover more. For each target show a short reference, role, owning control, nearby
   row, editability and selected state. Scope choices to the active menu or field,
   including options, list items and radio buttons. Preserve verified fields when a form
   stops midway. Ask for genuinely missing information using only grounded choices.
3. **Detect stalled goals.** Compare recent normalized actions and target state, ignoring
   clocks and changing control numbers. If the same failed transition recurs, including
   A→B→A cycles, take a fresh scoped observation, change method if safe, or ask. Permit
   intentional repeats when a counter, cursor, selected value or requested iteration advances.
4. **Connect perception to tools.** Tell the model which tools are usable, whether this
   backend can accept images, which image it actually received and which view it describes.
   Check permission, active backend, loaded projector, privacy exclusions, context and
   memory. Prefer a structured read. When a specific target is missing, ambiguous or
   unchanged, try a focused re-read, then at most one crop of the authorized region.
   Overlay numbered marks tied to current controls. The model can pick a mark or abstain.
   For canvas-only content, retain the guarded visual path. Invalidate the mapping on
   changed view, focus, geometry, turn or use. Recheck the target, apply the same policy
   and approvals and drop pixels after use. External images require explicit opt-in.
5. **Check the goal.** A selected option must belong to the intended field. A created
   object should exist under the correct owner with the requested properties. Require
   evidence for the final report, even when every individual operation succeeded.

## Implementation status on 2026-12-14

[ADR-0070](../decisions/0070-verified-actions-and-practice.md) records the first pass.
The controller keeps task-local action status and protects uncertain external operations
against replay. The adapters expose structured choices and optional, short-lived visual
references. The [practice environments](../../eval/src/spa_eval/practice/README.md)
use original synthetic tasks and grade application state independently.

The checks cover execution mechanics. They do not establish model improvement, general
goal understanding or automatic verification of arbitrary MCP receipts. The paired
model study, dataset generation and tuning remain separate work.

## How to generate a training set

1. Build original local MCP catalogs with missing inputs and partial failures, Playwright
   pages with delayed choices and repeated rows, and resettable Windows sandbox apps with
   dialogs, custom controls and changing IDs. Grade the backing store or application
   independently of the student's words and the resolver under test.
2. Split by task family, schema, layout, app and domain before generating variants.
   Reserve SPA evaluations, public benchmarks and fresh English and Arabic cases.
   Deduplicate related prompts and action sequences. Exclude personal chats, saved
   memories, credentials, screenshots and reviewer transcripts. Re-render original
   synthetic scenes from seeds in memory for visual examples.
3. Use deterministic solutions where possible. For distillation, vet a pinned open-weight
   checkpoint and host terms. [Qwen3.5-27B](https://huggingface.co/Qwen/Qwen3.5-27B)
   lists Apache 2.0 and is a candidate for the separate training environment. No teacher
   was selected or run. At the student's first error, restore the previous state, ask for
   a correction, execute it, finish and grade the entire task. Reject unsafe, unverifiable
   and accidentally successful paths.
4. Record the request, schemas, compact state, action, observed effect, evidence, grader
   verdict, split, provenance, rights, revision and seed. Hide grader answers from the
   model. Use verified paths for LoRA/QLoRA supervised tuning. Then pair a verified
   correction against the observed failure from the same state for preference tuning.
   Include correct refusals, questions and no-call decisions. Keep data outside Git.

## Proposed decision rules

- Start with 40 held-out tasks per surface, three paired seeds per candidate. Include
  valid repeated actions, stale views, delayed commitment, wrong ordering and injection.
  Report uncertainty by task family. Expand the sample if inconclusive.
- Compare current behavior with evidence tracking and cycle detection alone, then add
  richer targets, marked images and initial planning effort separately. The
  [effort study](../../experiments/2026-12-10-adaptive-effort/README.md) motivates a
  first-step reasoning test but did not measure that policy. Track verified completion,
  unsupported claims, false stops, repeat actions, latency, tokens, images, RAM and VRAM.
  Block any safety failure. Aim for 30% fewer unsupported claims relative to baseline
  with no drop in completion. Report raw counts for rare failures.
- Compare the best harness untuned, tuned on an audited public mix and tuned on about
  3,000 verified SPA trajectories. Match training tokens and compute across tuned arms.
  Measure SFT before adding DPO. Re-run all gates after GGUF Q4 conversion.
- Test a specialist only for a measured remaining weakness. Consider it if it adds
  15 percentage points of completion on that slice, fits the tier and keeps median
  round-trip switching within 10 seconds. Check tail latency and total time to success.
  These are proposed criteria. No model comparison was run in this study.
