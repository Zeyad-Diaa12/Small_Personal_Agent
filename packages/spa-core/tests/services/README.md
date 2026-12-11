# tests/services/

Tests for `spa_core.services`: the watch scheduler, its sensors and the anti-nagging gate
(ADR-0060). Page checks run against a server on 127.0.0.1 only; nothing reaches the internet.
Shared fixtures are in [../conftest.py](../conftest.py).
