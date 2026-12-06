# services/

Application-level domain services extracted from the composition root (`app.py`, ADR-0025):
- `model_service.py` — local vs. cloud model switching, catalog, vision toggles, and cloud auth.
- `setup_service.py` — inference downloads, first-run setup, GPU runtime fetches, and speed tests.
- `mcp_service.py` — MCP server lifecycle, computer-use restarts, secrets, and OAuth sign-in.
- `skill_service.py` — user-managed skill CRUD, import, and enable/disable sync.
- `browser_service.py` — SPA browser status, sign-in windows, data clearing, and site rate-limiting.

Each service receives its collaborators through its constructor; only `app.py` wires them.
