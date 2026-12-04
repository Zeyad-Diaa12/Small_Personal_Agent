# storage/

What the core keeps on disk: the audit log (`audit.py`), the user's saved notes (`memory.py`)
and past chats (`chats.py`, with a full-text index of their messages for recall, ADR-0034),
all local (ADR-0018), and the secrets the user gives MCP servers
(`secrets.py`): keys, headers and sign-in tokens, encrypted for the Windows user and never
shown again (ADR-0031), and the user's skills (`skills.py`): folders with a `SKILL.md`, changed
only from Settings (ADR-0032).
