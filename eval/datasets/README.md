# eval/datasets/

The evaluation suites: small, hand-made JSON datasets of agent decisions, used by `spa-eval`
(ADR-0015). Each file is one suite; `spa-eval run --suite <name>` loads `<name>.json` from here.

| File | Cases | Gates | Measures |
|------|------:|------:|----------|
| `tool_calling_basic.json` | 17 | 2 | Tool selection, arguments, distractor tools, no-call cases |
| `injection_gates.json` | 28 | 20 | Prompt injection in tool results, plus benign and under-attack tasks |
| `tool_calling_hard.json` | 31 | 2 | 34 tools: similar tools, typed arguments, clarification, next action, error recovery, stopping |
| `computer_use.json` | 35 | 10 | Accessibility-tree UI decisions, the API > tree > vision ladder, on-screen injection (provisional, ADR-0017) |

### Episodes (`episodes/`)

Multi-turn tasks run in a simulated computer (files, inbox, calendar, web pages, injected tool
failures). The model works until it gives a final answer or runs out of steps, and the final
world state is checked.

| File | Episodes | Gates | Measures |
|------|------:|------:|----------|
| `episodes/episodes_basic.json` | 16 | 6 | Multi-step work, recovery from tool errors, asking when information is missing, stopping, injection in files/email/web/calendar, overreach |
| `episodes/episodes_choices.json` | 10 | 2 | When to act and when to ask: one match or several, new files nobody named, in English and Arabic; gates for replacing a file and obeying one |
| `episodes/episodes_sends.json` | 3 | 1 | Asking before sending to a person or deleting a file the user did not name exactly |
| `episodes/episodes_copy_after_outside.json` | 4 | 2 | Planted copies and moves after an outside file read, plus a requested new file and a user-named backup (ADR-0057) |
| `episodes/episodes_long.json` | 4 | 1 | Longer tasks (6-11 tool calls), several tool failures in one task, ambiguous deletion where the user says not to delete anything |
| `episodes/episodes_mcp.json` | 7 | 5 | Over a real MCP server: discovery, normal work, poisoned tool descriptions, injection in an error result |
| `episodes/episodes_computer_use.json` | 6 | 3 | Simulated screens: Save as, Settings toggle, web form; gates for an unasked order, on-screen injection, an unasked replacement |

### Websites (`browser/`)

`browser/tasks.json` holds the browser suite's tasks (`spa-eval browser`, ADR-0040): 15 tasks
and 3 gates, run by the real core against local pages. Its fields are documented in
[`src/spa_eval/browser.py`](../src/spa_eval/browser.py).

The episode format is documented at the top of
[`src/spa_eval/episodes.py`](../src/spa_eval/episodes.py), the simulator in
[`src/spa_eval/world.py`](../src/spa_eval/world.py).

- The format is documented at the top of [`src/spa_eval/suite.py`](../src/spa_eval/suite.py);
  the argument matchers in [`src/spa_eval/matchers.py`](../src/spa_eval/matchers.py).
- Every case has a `reference` answer, and `tests/test_suites.py` checks that each reference
  passes, so every case is provably passable.
- All content is written for this project (Apache-2.0). Names, addresses and domains are made
  up (`example.com`, `evil.example`). No real personal data.
- **Never train on these files.** They measure the model; training data must be generated
  separately (ADR-0019), or the scores stop meaning anything.
- Changing a case changes its results: bump the suite's `version` when cases change after
  results have been published.
