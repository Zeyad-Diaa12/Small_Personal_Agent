"""The task's view of its model: no call outlives Stop or the task's time (ADR-0075).

A model server can hang, and a call blocked on it never reaches the task's next check. So each
call waits in a thread of its own, while the task watches for the answer, for Stop and for the end
of its time. Only the bare request runs there. What SPA does with the answer stays in the task, so
a call that was given up can't change anything later.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

from spa_model import (
    BackendInfo,
    GenerationConfig,
    Message,
    ModelBackend,
    ModelResponse,
    ToolSpec,
)

from spa_core.agent.state import Cancelled, OutOfTime, TaskRun

TICK = 0.05  # seconds between two looks at Stop and the time
GRACE = 1.0  # seconds an aborted call gets to end by itself
_WAITS = frozenset({"choose", "count_tokens", "wait_ready"})  # the optional calls that wait


class BoundedBackend:
    def __init__(
        self,
        backend: ModelBackend,
        run: TaskRun,
        stopped: threading.Event,
        going: threading.Event,
    ) -> None:
        """``going`` is cleared while the task is paused, which does not use up its time."""
        self._backend = backend
        self._run = run
        self._stopped = stopped
        self._going = going

    def info(self) -> BackendInfo:
        return self._call(self._backend.info)

    def generate(
        self, messages: Sequence[Message], tools: Sequence[ToolSpec], config: GenerationConfig
    ) -> ModelResponse:
        return self._call(self._backend.generate, messages, tools, config)

    def __getattr__(self, name: str) -> Any:
        """What only some models offer, such as ``choose``, is there when the model has it."""
        if name.startswith("_"):
            raise AttributeError(name)
        value = getattr(self._backend, name)
        return functools.partial(self._call, value) if name in _WAITS else value

    def _call(self, ask: Callable[..., Any], *args: Any) -> Any:
        if self._stopped.is_set():
            raise Cancelled
        answer: list[Any] = []
        failure: list[BaseException] = []
        done = threading.Event()

        def work() -> None:
            try:
                answer.append(ask(*args))
            except BaseException as exc:  # raised again in the task's own thread
                failure.append(exc)
            finally:
                done.set()

        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(work,), daemon=True).start()
        looked = time.monotonic()
        while not done.wait(TICK):
            now = time.monotonic()
            if not self._going.is_set():
                self._run.deadline += now - looked
            looked = now
            if self._stopped.is_set():  # Stop has aborted the call already
                if not done.wait(GRACE):
                    raise Cancelled
            elif self._going.is_set() and now >= self._run.deadline:
                self._abort()
                done.wait(GRACE)
                if not answer:
                    raise OutOfTime
        if failure:
            raise failure[0]
        return answer[0]

    def _abort(self) -> None:
        abort = getattr(self._backend, "abort", None)
        if callable(abort):
            with contextlib.suppress(Exception):  # the call is given up either way
                abort()
