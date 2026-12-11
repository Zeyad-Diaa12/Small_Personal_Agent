"""Model calls another thread can end.

A model call blocks while the server writes its answer, which can take minutes on a small
computer. Stop must not wait for that: ``Inflight.abort()`` shuts the connections of the calls in
flight and the waiting call ends at once with ``Stopped``. The server sees the client leave; a
server that stops work for a closed connection then stops generating too. Standard library only.
"""

from __future__ import annotations

import contextlib
import http.client
import socket
import threading
import urllib.request
import weakref
from typing import Any

from spa_model.backend import Stopped

__all__ = ["Inflight", "Stopped"]


class Inflight:
    """The open connections of one backend. ``opener`` builds a urllib opener whose connections
    are tracked; ``abort`` ends every call that is in flight right now."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sockets: weakref.WeakSet[socket.socket] = weakref.WeakSet()
        self._epoch = 0

    @property
    def epoch(self) -> int:
        """Changes on every ``abort``: a call that saw it change while it ran was stopped."""
        return self._epoch

    def opener(self, *handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
        return urllib.request.build_opener(_Http(self), _Https(self), *handlers)

    def abort(self) -> None:
        with self._lock:
            self._epoch += 1
            open_now = list(self._sockets)
        for sock in open_now:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            # Windows wakes a thread blocked reading a socket only when the socket is closed,
            # and a socket the open response still reads from defers ``close()``: close the
            # handle itself. The reader then fails at once, and the server sees us leave.
            with contextlib.suppress(OSError):
                socket.SocketType.close(sock)

    def stopped_since(self, epoch: int) -> bool:
        return self._epoch != epoch

    def _track(self, sock: socket.socket | None) -> None:
        if sock is not None:
            with self._lock:
                self._sockets.add(sock)


class _TrackedHTTP(http.client.HTTPConnection):
    def __init__(self, inflight: Inflight, host: str, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._inflight = inflight

    def connect(self) -> None:
        super().connect()
        self._inflight._track(self.sock)


class _TrackedHTTPS(http.client.HTTPSConnection):
    def __init__(self, inflight: Inflight, host: str, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._inflight = inflight

    def connect(self) -> None:
        super().connect()
        self._inflight._track(self.sock)


class _Http(urllib.request.HTTPHandler):
    def __init__(self, inflight: Inflight) -> None:
        super().__init__()
        self._inflight = inflight

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(lambda host, **kw: _TrackedHTTP(self._inflight, host, **kw), req)


class _Https(urllib.request.HTTPSHandler):
    def __init__(self, inflight: Inflight) -> None:
        super().__init__()
        self._inflight = inflight

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            lambda host, **kw: _TrackedHTTPS(self._inflight, host, **kw),
            req,
            context=self._context,  # type: ignore[attr-defined]
        )
