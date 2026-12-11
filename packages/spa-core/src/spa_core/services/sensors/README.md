# services/sensors/

Tier 1 watch checks (ADR-0060): deterministic code that never calls the model.

- `base.py` — the `Reading` a check returns, `TargetRefused`, `SensorError` and the fingerprint helper.
- `fs_sensor.py` — a folder inside the allowed folders: files added or changed since the last check.
- `http_sensor.py` — one public `https://` page: conditional GET, no cookies, at most 256 KB, text only.
- `schedule_sensor.py` — a local time of day, an interval, or one moment.
- `mcp_sensor.py` — one user-chosen read-only MCP tool with fixed arguments.
- `spa_sensor.py` — SPA's own events (update ready, skill draft waiting, download finished).
- `gate.py` — `NoticeGate`, the anti-nagging contract: dedup, cooldown, daily interrupt budget,
  quiet hours, focus and busy suppression, demotion after dismissals and the noise breaker.

A first check only records a baseline; only a later change can make an inbox item.
`services/watch_service.py` is the only caller.
