# storage/memory/

Local SQLite memory store (`memory.db`, ADR-0018, ADR-0036, ADR-0044):
- `schema.py` — profile field specs, default-app constants, secret filter, FTS5 query builder.
- `facts.py` — `FactStore` (saved notes CRUD, FTS5 ranking, `for_task`).
- `profile.py` — `ProfileStore` ("About you" fields).
- `defaults.py` — `DefaultAppStore` (default apps and websites per task).
- `undo.py` — `UndoStack` (in-memory undo actions and change event dispatch).
- `__init__.py` — `Memory` facade composing the four stores over one SQLite connection.
