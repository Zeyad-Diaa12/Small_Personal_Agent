"""Resource measurement: speed summaries and the best-effort memory sampler."""

from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from spa_eval.resources import find_listening_pid, measure, process_memory_mb, speed_summary


def test_speed_summary_averages_and_skips_gaps() -> None:
    timings = [
        {"prompt_s": 0.2, "prompt_tokens_per_s": 1000.0, "generation_tokens_per_s": 60.0},
        {"prompt_s": 0.4, "prompt_tokens_per_s": None, "generation_tokens_per_s": 40.0},
        {},
    ]
    assert speed_summary(timings) == {
        "prompt_s_mean": 0.3,
        "prompt_tokens_per_s_mean": 1000.0,
        "generation_tokens_per_s_mean": 50.0,
    }
    assert speed_summary([])["prompt_s_mean"] is None


def test_own_process_memory_is_measurable() -> None:
    ram = process_memory_mb(os.getpid())
    assert ram is None or ram > 1  # None only where the OS tools are missing


def test_measure_finds_the_server_listening_on_a_port() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        pid = find_listening_pid(port)
        assert pid in (None, os.getpid())  # None only where the OS tools are missing
        result, data = measure(lambda: 42, port, interval_s=0.05)
        assert result == 42
        assert data["server_pid"] == pid
        if pid is not None:
            assert data["peak_server_ram_mb"] and data["peak_server_ram_mb"] > 1
        assert data["wall_s"] >= 0
    finally:
        server.shutdown()
        server.server_close()
