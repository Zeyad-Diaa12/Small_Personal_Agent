# storage/

What the core keeps on disk: the audit log (`audit.py`), the user's saved notes (`memory.py`)
and past chats (`chats.py`), all local (ADR-0018), and the secrets the user gives MCP servers
(`secrets.py`): keys, headers and sign-in tokens, encrypted for the Windows user and never
shown again (ADR-0031).
