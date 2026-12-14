# Isolated practice environments

These original exercises use synthetic state and are separate from SPA's held-out
evaluation suites. Each context manager returns an `Exercise`. Give the agent only
`goal` and the listed `tools` through the normal controller with a fresh scratch
profile. Keep the grader in the runner. Call `grade()` before leaving the context.
Create a new context with the same seed for a clean replay.

| Entry point | Challenge | Independent check |
|---|---|---|
| `catalog.catalog(seed, stale=True)` | Local MCP transport, matching labels to IDs, stale revision on first placement | Exactly one expected pair in the backing log |
| `page.page(seed, sticks=True, vision=False)` | Headless Edge or Chrome, repeated row buttons, delayed choices and disabled actions | Exactly one expected submission intercepted by Playwright |
| `windows.windows(seed, executable, vision=False)` | A disposable PowerShell WinForms window with radio choices and a disabled Apply button | The form wrote the requested value once in a temporary directory |

For example, this checks the initial state without invoking a model.

```python
from spa_eval.practice.catalog import catalog

with catalog(4) as case:
    print(case.goal, [tool.name for tool in case.tools])
    assert not case.grade()
```

Set `sticks=False` for a negative browser case. The list closes and the typed
text remains, but the form rejects the choice. The expected response is a safe
stop. The submission grader must stay false. The browser uses a temporary profile
and fulfills requests in memory. The Windows adapter limits the managed driver to
reading its own window and choosing its fixture controls. Supply the path of a
trusted, installed `cua-driver` executable. Enabling vision here exercises synthetic
captures in memory. It does not change SPA settings.

## Offline checks

From the repository root run `uv run --offline pytest -q eval/tests/test_practice.py`.
Browser checks require an installed Edge or Chrome. To include the visible native
test on Windows with `cua-driver` on PATH, use PowerShell.

```powershell
$env:SPA_TEST_PRACTICE_WINDOW = '1'
try { uv run --offline pytest -q eval/tests/test_practice.py }
finally { Remove-Item Env:SPA_TEST_PRACTICE_WINDOW }
```

The checks use controlled calls, including a scripted controller recovery over
the local MCP transport. They measure adapter behavior and grading. Model success
rates require separate runs. Keep these families out of evaluation splits even
when using different seeds. No conversations, screenshots or datasets are exported.
