# tools/

The tool type with its `spa` block (`base.py`, ADR-0011), the registry of built-in and MCP
tools, and the built-in tools in `builtin/`.

`discovery.py` matches user requests to live service operations locally. Direct tools can
match by verb and object even for previously unseen operations. Only a closed vocabulary of
common capabilities supports fixed queries to remote gateways. Other searches keep the usual
argument checks and approvals (ADR-0072).

`changes.py` is how the built-in file tools delete and replace files: the old file goes to the
Recycle Bin where the drive has one, each change is noted in the running task's journal, and
`undo` reverses a task's changes, skipping any file that changed since (ADR-0045).
