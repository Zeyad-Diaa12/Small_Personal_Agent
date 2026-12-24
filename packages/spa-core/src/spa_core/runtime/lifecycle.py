"""Priority access to one inference slot and standby for its idle managed model."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any, Protocol

from spa_model import BackendError, GenerationConfig, Message, ModelResponse, ToolSpec

from spa_core.runtime.llama import WARM_WAIT_S

WarmUp = Callable[[float, Callable[[], bool] | None], bool]
"""Wake the model and wait up to the given seconds, or until the predicate says stop."""

P0_INTERACTIVE = 0
P1_PROACTIVE = 1
P2_LEARNING = 2

RESTART_WAIT_S = 60.0
"""How long a task waits for a model server it started again after it died (ADR-0075)."""


@dataclass
class InferenceLease:
    priority: int
    preempt_event: threading.Event = field(default_factory=threading.Event)
    ready: bool = True


class InferenceArbiter:
    """Grant one slot in priority order, FIFO among requests of the same priority.

    Preemption requests cooperation from the owner. The slot remains reserved until that
    owner finishes or drains its inference and exits the lease.
    """

    def __init__(
        self, warm_up: WarmUp | None = None,
        *, is_ready: Callable[[], bool] = lambda: True,
    ) -> None:  # fmt: skip
        self._changed = threading.Condition()
        self._warm_up = warm_up
        self._is_ready = is_ready
        self._waiters: set[tuple[int, int]] = set()
        self._sequence = itertools.count()
        self._owner: InferenceLease | None = None
        self._holds = 0
        self._last_release = time.monotonic()

    @property
    def active_leases(self) -> int:
        with self._changed:
            return self._holds + int(self._owner is not None)

    @contextmanager
    def hold(self) -> Iterator[None]:
        """Keep the model resident across task steps, including a pending approval."""
        with self._changed:
            self._holds += 1
        try:
            yield
        finally:
            with self._changed:
                self._holds -= 1
                self._last_release = time.monotonic()
                self._changed.notify_all()

    @contextmanager
    def acquire(
        self,
        priority: int,
        *,
        timeout_s: float | None = None,
        warm_timeout_s: float = WARM_WAIT_S,
        cancelled: Callable[[], bool] | None = None,
        scheduled_wake: bool = False,
    ) -> Iterator[InferenceLease | None]:
        """Acquire the slot or yield None on timeout. A zero timeout never queues or preempts.

        While a user task holds the model between its steps, only interactive requests are
        granted: background work never slips in between a task's steps (ADR-0058 §3).
        ``cancelled`` ends an interactive warm-up wait early (Stop or the kill switch)."""

        def free() -> bool:
            return self._owner is None and (priority == P0_INTERACTIVE or not self._holds)

        with self._changed:
            ticket = (priority, next(self._sequence))
            lease = None
            if timeout_s != 0 or (free() and not self._waiters):
                self._waiters.add(ticket)
                try:
                    if self._owner is not None and priority < self._owner.priority:
                        self._owner.preempt_event.set()
                    granted = self._changed.wait_for(
                        lambda: free() and ticket == min(self._waiters), timeout_s
                    )
                    if granted:
                        lease = self._owner = InferenceLease(priority)
                finally:
                    self._waiters.remove(ticket)
                    self._changed.notify_all()
        try:
            if lease is not None:
                if priority == P1_PROACTIVE and scheduled_wake and self._warm_up:
                    interrupted = lease.preempt_event
                    lease.ready = self._warm_up(
                        warm_timeout_s,
                        lambda: interrupted.is_set() or bool(cancelled and cancelled()),
                    )
                elif priority == P0_INTERACTIVE and self._warm_up is not None:
                    lease.ready = self._warm_up(warm_timeout_s, cancelled)
                else:
                    lease.ready = self._is_ready()
            yield lease
        finally:
            if lease is not None:
                with self._changed:
                    self._owner = None
                    self._last_release = time.monotonic()
                    self._changed.notify_all()

    def warm(self, timeout_s: float = WARM_WAIT_S) -> bool:
        """Speculatively warm the model if there is no queued or running inference."""
        if self._warm_up is None:
            return False
        with self.acquire(P0_INTERACTIVE, timeout_s=0, warm_timeout_s=timeout_s) as lease:
            return lease is not None and lease.ready

    def while_idle(self, operation: Callable[[float], bool]) -> bool:
        """Run an idle transition atomically with respect to pending and active leases."""
        with self._changed:
            if self._owner is not None or self._holds or self._waiters:
                return False
            return operation(time.monotonic() - self._last_release)


class RestartableServer(Protocol):
    @property
    def generation(self) -> int: ...

    def restart_if_dead(self, generation: int) -> bool: ...


class LeasedBackend:
    """The agent's view of the local model: every request holds the interactive slot (P0),
    which wakes a parked model first and keeps standby from parking it mid-request.
    ``cancelled`` says the task was stopped, which ends a wait for the model to wake.
    ``server`` runs the model, when SPA does: a request it died on can then be made again."""

    def __init__(
        self,
        backend: Callable[[], Any],
        arbiter: InferenceArbiter,
        cancelled: Callable[[], bool] | None = None,
        server: RestartableServer | None = None,
    ) -> None:
        self._backend = backend
        self._arbiter = arbiter
        self._cancelled = cancelled
        self._server = server
        self._asked: int | None = None  # the server's generation when last asked

    def _current(self) -> Any:
        backend = self._backend()
        if backend is None:
            raise BackendError("The model is not ready yet. Check Settings > Model.")
        return backend

    def _woken(self) -> Any:
        """The backend, waking a parked model first (the task's first look at it)."""
        backend = self._backend()
        if backend is None:
            with self._arbiter.acquire(P0_INTERACTIVE, cancelled=self._cancelled):
                backend = self._backend()
        return backend

    def info(self) -> Any:
        backend = self._woken()
        if backend is None:
            raise BackendError("The model is not ready yet. Check Settings > Model.")
        return backend.info()

    def generate(
        self, messages: Sequence[Message], tools: Sequence[ToolSpec], config: GenerationConfig
    ) -> ModelResponse:
        with self._arbiter.acquire(P0_INTERACTIVE, cancelled=self._cancelled) as lease:
            if lease is None:
                raise BackendError("The model is busy.")
            if self._cancelled is not None and self._cancelled():
                raise BackendError("Stopped while the model was waking.")
            # After waking, which starts a parked server anew.
            self._asked = self._server.generation if self._server is not None else None
            return self._current().generate(messages, tools, config)

    def restart_if_dead(self) -> bool:
        """Start the model server again if the one last asked has died."""
        if self._server is None or self._asked is None:
            return False
        return self._server.restart_if_dead(self._asked)

    def wait_ready(self, cancelled: Callable[[], bool] | None = None) -> bool:
        """Wait up to ``RESTART_WAIT_S`` for a server started again, until ``cancelled``."""
        with self._arbiter.acquire(
            P0_INTERACTIVE, warm_timeout_s=RESTART_WAIT_S, cancelled=cancelled
        ) as lease:
            return lease is not None and lease.ready

    def abort(self) -> None:
        """Stop: end the call in flight. Never wakes the model or waits for the slot."""
        abort = getattr(self._backend(), "abort", None)
        if callable(abort):
            abort()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        backend = self._woken()
        if backend is None:
            raise AttributeError(name)
        return getattr(backend, name)


class ManagedModel(Protocol):
    @property
    def status(self) -> Mapping[str, object]: ...

    def ensure_warm(
        self, timeout_s: float = WARM_WAIT_S, cancelled: Callable[[], bool] | None = None
    ) -> bool: ...

    def unload(self, reason: str = "idle") -> None: ...


class ModelLifecycle:
    """Park the managed process when it has been idle for the user's chosen time."""

    def __init__(
        self,
        llama: ManagedModel,
        *,
        idle_unload_minutes: float = 15.0,
        poll_interval_s: float = 5.0,
    ) -> None:
        self._llama = llama
        self._idle_s = idle_unload_minutes * 60.0
        self._poll_interval_s = max(0.01, poll_interval_s)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.arbiter = InferenceArbiter(
            llama.ensure_warm, is_ready=lambda: llama.status.get("state") == "ready"
        )

    def set_idle_minutes(self, minutes: float) -> None:
        """Follow the user's idle setting (0 = never unload for idleness)."""
        self._idle_s = max(0.0, minutes) * 60.0

    def start(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(
                    target=self._watch_idle, daemon=True, name="spa-model-standby"
                )
                self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        with self._lock:
            worker = self._thread
            self._stop.set()
        if worker is not None:
            worker.join(timeout_s)

    def _watch_idle(self) -> None:
        while not self._stop.wait(self._poll_interval_s):
            with suppress(OSError):
                self.check_idle()  # An OS refusal is retried at the next check.

    def check_idle(self) -> bool:
        """Check the standby policy once. Returns whether the managed model parked."""
        if self._llama.status.get("state") != "ready":
            return False

        def park(idle_s: float) -> bool:
            return 0 < self._idle_s <= idle_s and self._park("idle")

        return self.arbiter.while_idle(park)

    def unload_if_idle(self, reason: str = "user") -> bool:
        return self.arbiter.while_idle(lambda _: self._park(reason))

    def _park(self, reason: str) -> bool:
        if self._llama.status.get("state") != "ready":
            return False
        self._llama.unload(reason)
        return self._llama.status.get("state") == "standby"

    def warm(self) -> bool:
        """Pre-warm on user intent (the companion saw the user coming). Starts the load and
        returns at once, so the slot stays free: a task that follows joins the same load,
        and Stop can end its wait."""
        return self.arbiter.warm(0.0)
