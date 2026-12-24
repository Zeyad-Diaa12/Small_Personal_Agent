# services/

Application-level domain services extracted from the composition root (`app.py`, ADR-0025):
- `model_service.py` — local vs. cloud model switching, catalog, vision toggles, and cloud auth.
- `setup_service.py` — inference downloads, first-run setup, GPU runtime fetches, and speed tests.
- `mcp_service.py` — MCP server lifecycle, computer-use restarts, secrets, and sign-ins (one-click, your own app, service account).
  Marketplace connections verify the server before saving. Reconnect replaces only that
  server's credentials with the verified set and rejects intervening edits or sign-outs.
  If saving settings fails, the secret store restores its previous contents. Existing
  read grants are revoked only after a successful save.
- `skill_service.py` — user-managed skill CRUD, import, enable/disable sync, and the user's
  trust in an imported skill's exact files (`skills.trust`, ADR-0079).
- `browser_service.py` — SPA browser status, sign-in windows, data clearing, and site rate-limiting.
- `reflex_service.py` — the fast path (ADR-0061): SPA's own commands and enabled reflexes,
  run without the model.
- `watch_service.py` — proactive watches (ADR-0060): one scheduler thread (never with proactivity
  off), Tier 1 checks, the inbox, dry runs with an egress preview, and the kill switch.
- `sensors/` — the deterministic checks per kind of watch and the anti-nagging `NoticeGate`.
- `routine_service.py` — approving a proposed watch and saving routines (ADR-0060, ADR-0061);
  Act needs a rehearsal that was reviewed.

Each service receives its collaborators through its constructor; only `app.py` wires them.
