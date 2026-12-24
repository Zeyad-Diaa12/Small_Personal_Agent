# tests/agent/traces/

What the agent loop does in each case of [../test_loop_traces.py](../test_loop_traces.py): one JSON file per
case with every request to the model, audit row, event, tool run and saved chat, in the order they happened.
All of it is made up; no real chat, page or file is in here.

- Ids, times and durations are normalised (`<id 1>`, `<ms>`). Nothing else is.
- A text of several lines is stored as `{"lines": [...]}`.
- `same_as_last_request` is the number of messages at the start of a request that are the same as in the
  request before it. Only the messages after those are listed.
- The system prompt is a short stand-in, so a change to its wording does not change the traces.

A trace changes only when the loop's behaviour is meant to change. Write them again from the repository root,
then read the diff before you commit it:

```bash
SPA_WRITE_TRACES=1 uv run pytest packages/spa-core/tests/agent/test_loop_traces.py
```

In PowerShell:

```powershell
$env:SPA_WRITE_TRACES = "1"; uv run pytest packages/spa-core/tests/agent/test_loop_traces.py; $env:SPA_WRITE_TRACES = ""
```

A case without a stored trace fails, and so does a stored trace without a case.
