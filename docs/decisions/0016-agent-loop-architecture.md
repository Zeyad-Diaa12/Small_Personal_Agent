# ADR-0016: Code-driven agent controller with planning and per-step ReAct

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-007; [ADR-0004](0004-base-model-selection-process.md) (model interface), [ADR-0007](0007-inference-engine.md) (constrained output), [ADR-0011](0011-tool-description-format.md), [ADR-0012](0012-permission-approval-policy.md), [ADR-0013](0013-agent-event-contract.md), [ADR-0015](0015-evaluation-framework.md)

## Context

SPA must turn an instruction into a finished, verified result: plan, execute, monitor, verify,
recover, and ask for clarification when needed. Small models are less reliable over long,
free-form reasoning chains than large ones, so the architecture should give them small,
checkable decisions and make failures visible.

## Options considered

- **ReAct only:** flexible, but small models drift, loop or lose track over long tasks.
- **Plan-then-execute only:** easy to follow and show, but brittle when reality differs from the plan.
- **Code-driven controller with bounded model decisions:** reliable, checkable, and each state
  maps onto an agent event.
- **Multi-agent (planner/executor/critic):** too costly on T1/T2; can be imitated with prompts.

## Decision

1. **A Python controller (state machine) owns the flow:**
   `understand → (clarify) → plan → for each step: [select tool → validate → policy check →
   execute → observe] → verify step → (recover) → report`.
   - The **plan** is a short list of steps that is shown to the user and can be edited.
   - Each step runs a **small ReAct loop** (choose tool and arguments, act, observe).
   - **Recovery options:** retry, try an alternative tool, re-plan the remaining steps, or ask
     the user.
2. **The model answers only bounded, structured questions** through the model interface: is
   clarification needed, what is the plan, which tool and arguments, did this step succeed,
   what is the final summary. Outputs use structured formats, constrained by grammars or JSON
   schema where the engine supports it.
3. **Hard budgets per task:** maximum steps, retries, re-plans, tokens and wall-clock time. When
   a budget is exhausted the agent stops and asks the user; it never loops indefinitely.
4. **Every state transition emits an agent event** (ADR-0013). Every tool call goes through
   schema validation (ADR-0011) and the permission policy (ADR-0012). There is no path around
   them.
5. **Own minimal implementation, no agent framework** (e.g. LangChain, LangGraph). Allowed core
   dependencies are the official MCP Python SDK and inference-engine bindings; others need an ADR.
6. **Phase 1 evaluates variants** with the ADR-0015 harness: how much freedom the model gets
   per step, whether model-based verification is worth its cost versus rule-based checks, and
   plan granularity.

## Consequences

- Behavior is predictable and debuggable; the companion shows real progress through the
  controller's states.
- More orchestration code to own, but no framework lock-in and fewer dependencies.
- Prompts for each bounded question become versioned assets evaluated like code.
- Revisit triggers: evaluation shows freer loops perform better at T2/T3, or the controller's
  complexity outgrows a simple state machine.

**Note (2026-12-05): guards against loops, and research.** Small models of every size repeated
a failing action with small changes until the step budget ran out. The controller now counts
each tool's failures by their error: the second identical failure tells the model to stop and
explain, the third ends the task with that error. A built-in `research` tool does in one call
what small models could not chain: up to three searches, the best five pages read at once,
and only the passages that share words with the question, each with its address, as web page
data. A message written mostly in a non-Latin script carries a note for that task naming the
language to reply in; the prompt asks for the user's language too.

**Note (2026-12-05, later):** a model in a loop repeated one action whose result never
changed, with an approval card each time. The controller keeps the last two results of each
exact call in a task. After two equal results the same call is refused without running or
asking, and that refusal counts as a failure: three of them end the task. A call whose result
changes (scrolling, re-reading a window that updates) may repeat.

**Note (2026-12-06): a ceiling, not a working budget, and always an answer.** A 12-step budget
cut real work short: a task that had already found what it needed ran out of steps and ended
with only an error. Loops are now stopped by what they do, not by a small step count:
- **Default ceiling:** 60 steps (the most is 200). A saved 12, the old default, moves to 60.
- **Same failure:** the same failure three times stops the work, as before.
- **Same result:** the same result three times stops the work, as before.
- **No progress:** eight failed calls in a row, of any kind, also stop it.

Whatever stops the work, one last model call without tools answers from what was found and
says what is missing. The task fails only if that call gives no answer. A failed fetch now
says whether the site refused (HTTP 429, 401 or 403) or was too slow, and tells the model to
move on rather than try that site again. Search results point to `research` for reading
several pages at once. None of this depends on the kind of task.

**Note (2026-12-07): no progress, even without failures.** In a 0.2.0 report, a small model
clicked page elements at random for about 20 steps. Each click worked, so the failure count
never grew, and it said the same sentence on every step. Two more checks now apply:
- **Same words:** the same text from the model on 3 steps in a row adds a nudge to the next tool
  result (try another way, or tell the user what is in the way). On the 8th in a row, the work
  stops.
- **Nothing changed:** 4 browser actions in a row that changed nothing on the page get the same
  nudge. The 6th stops the work.

A browser element number that misses now comes back with the page read again and the numbers
to use. The error's first line no longer names the number, so the same mistake counts as the
same failure.

A real run of the reported request on the same model showed three more causes, now fixed:
- **No elements on first read.** A page built by script after it loads showed nothing to act
  on. After opening a page, SPA now waits up to 4 seconds for something to act on.
- **A hidden frame's error text.** An invisible helper frame's "Error 401" text made the model
  think the address was wrong. Frames that aren't drawn on the page are no longer read.
- **Clicks on covered elements.** A click on an element behind an open menu waited 20 seconds
  and blamed a window outside the page. Clicks and typing now give up after 5 seconds and say
  that something on the page covers the element.
- **What covers it.** In later runs the model clicked a site's search buttons while a
  suggestion list and a promo dialog lay on top of them, and kept trying other numbers. The
  error now names what is on top (its number, or the dialog or list it belongs to) and lists
  that box's own controls, so the model can close it or pick from it. It also gets its own
  recovery hint instead of "unknown".

The same model wrote to and read the clipboard in the middle of a web search. The clipboard
tools are now offered only once the user's words in the chat are about copying, pasting or the
clipboard (`shared/intents.py`, English and Arabic).

In other runs the same model answered that it could not open websites, without trying a tool.
A first answer that says it cannot do something, before any tool was tried, now gets one note
once per task: look at your tools, call one that can do it, or give the answer again. An
answer that ends in a question to the user ("which file do you mean?") gets no note. The
answer and the note are left out of the saved chat.

**Note (2026-12-10): a stumble does not end the task.** A review of the loop found three places
where it was harsher or poorer than intended. A reply cut off at the length limit failed the
task; it is now asked for again once with twice the room, an answer still cut off is shown and
says so, and a cut-off tool call is never run. The second identical failure lost its recovery
hint; the model now gets the hint and the warning together. Calls that could not run (unknown
tool, bad arguments) were not covered by the repeated-call guard; the exact same bad call is
now refused the third time, while a corrected call is always looked at again.

**Note (2026-12-10): watching is not a loop.** Tools that only watch something that changes by
itself (waiting, reading a page or a window, listing windows) may give the same result five
times before the call is refused, and waiting does not count toward the "nothing changed" stop
([ADR-0053](0053-fewer-limits-on-the-model.md)).
