"""Stop ends a model call in flight at once, instead of waiting for the answer."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from spa_model import (
    BackendError,
    GenerationConfig,
    Message,
    OpenAICompatBackend,
    ResponsesBackend,
    Stopped,
)

ANSWER = {"choices": [{"message": {"role": "assistant", "content": "done"}}]}


class _Slow:
    """A local server that answers only when ``release`` is set; ``streamed`` sends the
    headers first and then waits, like a streaming route."""

    def __init__(self, streamed: bool = False) -> None:
        self.release = threading.Event()
        slow = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if streamed:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.flush()
                if not slow.release.wait(10) or streamed:
                    return
                body = json.dumps(ANSWER).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def slow() -> Iterator[_Slow]:
    s = _Slow()
    yield s
    s.close()


def _call_in_thread(call: Any) -> tuple[threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}

    def run() -> None:
        try:
            out["result"] = call()
        except Exception as exc:
            out["error"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def _generate(backend: Any) -> Any:
    return backend.generate([Message(role="user", content="hi")], [], GenerationConfig())


def _wait_in_flight() -> None:
    time.sleep(0.3)  # the request reached the server and waits for its answer


def test_abort_ends_a_local_call_in_flight(slow: _Slow) -> None:
    backend = OpenAICompatBackend("m", slow.url)
    t, out = _call_in_thread(lambda: _generate(backend))
    _wait_in_flight()
    started = time.monotonic()
    backend.abort()
    t.join(3)
    assert not t.is_alive()
    assert time.monotonic() - started < 2
    assert isinstance(out.get("error"), Stopped)


def test_a_call_after_abort_works(slow: _Slow) -> None:
    backend = OpenAICompatBackend("m", slow.url)
    backend.abort()  # nothing in flight: nothing to end, and the next call is not stopped
    slow.release.set()
    assert _generate(backend).text == "done"


def test_a_failure_that_is_not_a_stop_stays_a_failure() -> None:
    backend = OpenAICompatBackend("m", "http://127.0.0.1:9/v1", timeout_s=1)
    with pytest.raises(BackendError) as info:
        _generate(backend)
    assert not isinstance(info.value, Stopped)


def test_abort_ends_a_streamed_cloud_call() -> None:
    s = _Slow(streamed=True)
    try:
        backend = ResponsesBackend("m", lambda: "token", base_url=s.url)
        t, out = _call_in_thread(lambda: _generate(backend))
        _wait_in_flight()
        backend.abort()
        t.join(3)
        assert not t.is_alive()
        assert isinstance(out.get("error"), Stopped)
    finally:
        s.close()
