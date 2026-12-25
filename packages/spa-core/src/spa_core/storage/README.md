# storage/

What the core keeps on disk: the audit log (`audit.py`: decisions, sizes and short hashes,
not the text of files, pages or command output; four files of 5 MB at most, dropped after the
time the user chooses, ADR-0073), the one scrubber that masks keys in everything kept
(`redact.py`), the user's profile, saved facts
and default apps (`memory.py`, ADR-0036, ADR-0044) and past chats (`chats.py`, with a full-text index of their messages
for recall, ADR-0034, the file changes of their tasks for Undo task, ADR-0045, and the steps of a
running task until its end is saved, ADR-0075), all local (ADR-0018), and the secrets the user gives MCP servers
(`secrets.py`): keys, headers, sign-in tokens and the client secret of the user's own app,
encrypted for the Windows user and never shown again (ADR-0031, ADR-0078), and the user's skills (`skills.py`): folders with a `SKILL.md`, changed
only from Settings (ADR-0032). The agent profile (`web_profile.py`, ADR-0077) has an encrypted file
of its own: the details SPA fills into websites, which only the user changes and no tool reads.
