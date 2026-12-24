"""A stand-in for llama-server that answers, drops or dies as a plan says (ADR-0075 tests).

``python fake_llama.py <port> <plan.json>``. The plan is ``{"load_s": seconds, "replies": [...]}``:
``load_s`` is how long a server started again takes to get ready, and each chat request over all
starts takes the next reply. A reply is ``{"say": text}`` or ``{"call": tool name}``, with ``do``:

- ``die``: exit without answering
- ``cut``: exit after half an answer
- ``drop``: close the connection and stay up
- ``die_after``: answer, then exit

``<plan>.starts`` gets a line for each start and ``<plan>.chats`` each chat request's messages.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

port, plan = int(sys.argv[1]), Path(sys.argv[2])
starts, chats = plan.with_suffix(".starts"), plan.with_suffix(".chats")
with starts.open("a", encoding="utf-8") as file:
    file.write(f"{os.getpid()}\n")
again = len(starts.read_text(encoding="utf-8").split()) > 1
ready_at = time.monotonic() + (
    json.loads(plan.read_text(encoding="utf-8")).get("load_s", 0) if again else 0
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def answer(self, code: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def do_GET(self) -> None:
        if self.path == "/health":
            self.answer(200 if time.monotonic() >= ready_at else 503, {})
        elif self.path == "/v1/models":
            self.answer(200, {"data": [{"id": "fake"}]})
        else:
            self.answer(404, {})

    def do_POST(self) -> None:
        sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path != "/v1/chat/completions":
            self.answer(404, {})
            return
        seen = len(chats.read_text(encoding="utf-8").splitlines()) if chats.exists() else 0
        with chats.open("a", encoding="utf-8") as file:
            file.write(json.dumps(json.loads(sent)["messages"]) + "\n")
        replies = json.loads(plan.read_text(encoding="utf-8"))["replies"]
        reply = replies[min(seen, len(replies) - 1)]
        do = reply.get("do", "")
        if do == "die":
            os._exit(3)
        if do == "cut":
            self.send_response(200)
            self.send_header("Content-Length", "500")
            self.end_headers()
            self.wfile.write(b"{")
            self.wfile.flush()
            os._exit(3)
        if do == "drop":
            self.close_connection = True
            return
        message: dict[str, Any] = {"role": "assistant", "content": reply.get("say", "")}
        if "call" in reply:
            function = {"name": reply["call"], "arguments": "{}"}
            message["tool_calls"] = [
                {"id": f"call_{seen}", "type": "function", "function": function}
            ]
        finish = "tool_calls" if "call" in reply else "stop"
        self.answer(200, {"choices": [{"message": message, "finish_reason": finish}]})
        if do == "die_after":
            server.socket.close()  # nothing more is answered, though it still runs a moment
            self.connection.shutdown(socket.SHUT_WR)
            time.sleep(0.5)
            os._exit(3)


server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
server.serve_forever()
