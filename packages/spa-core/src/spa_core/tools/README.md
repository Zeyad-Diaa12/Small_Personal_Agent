# tools/

The tool type with its `spa` block (`base.py`, ADR-0011), the registry of built-in and MCP
tools, and the built-in tools in `builtin/`.

`changes.py` is how the built-in file tools delete and replace files: the old file goes to the
Recycle Bin where the drive has one, each change is noted in the running task's journal, and
`undo` reverses a task's changes, skipping any file that changed since (ADR-0045).
