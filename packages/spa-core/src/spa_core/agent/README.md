# agent/

The agent controller loop (ADR-0016) and its parts: approvals waiting for the user, the
context budget, summarizing long chats (`compaction.py`, ADR-0028, a rolling summary since
ADR-0034), looking back at their summarized part (`recall.py`: automatic excerpts and the
`recall_chat` tool, ADR-0034), folding older steps of a long running task (`context.py`) and keeping big input aside to read in pieces (`pieces.py`, ADR-0037), `find_tools` for
deferred tools (`tool_finder.py`, ADR-0029, loaded for the whole chat), the system prompt (kept the same all day so the server's cache holds, ADR-0028 note), the event type, and the open chat (`chats.py`: recording a
chat and switching between chats). No tools or transport code here.

`report.py` writes the task report from the recorded file changes and the calls SPA could not
track, and `undo.py` runs Undo task from the open chat's records (ADR-0045).

`skills.py` gives the controller the list of turned-on skills for the end of the system prompt,
and turns a message starting with `/skill-name` into that skill plus the request (ADR-0032).
