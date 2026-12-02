# agent/

The agent controller loop (ADR-0016) and its parts: approvals waiting for the user, the
context budget, summarizing long chats (`compaction.py`, ADR-0028), the system prompt, the event type, and the open chat (`chats.py`: recording a
chat and switching between chats). No tools or transport code here.
