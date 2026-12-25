"""What the model looked at can be opened in the step, and never leaves memory (ADR-0081)."""

from __future__ import annotations

import base64
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from typing import Any

from spa_core.agent.chats import ChatSession
from spa_core.agent.pictures import Pictures
from spa_core.api.routers import agent_rpc
from spa_core.storage.chats import ChatStore
from spa_model import Image

PIXELS = b"\x89PNG-secret-pixels"


def image(data: bytes = PIXELS) -> Image:
    return Image("image/png", data)


def test_old_pictures_make_room_for_new_ones() -> None:
    few = Pictures(max_pictures=2)
    a, b = few.keep("chat", (image(b"a"), image(b"b")))
    (c,) = few.keep("chat", (image(b"c"),))
    assert few.get(a) is None and few.get(b) == image(b"b") and few.get(c) == image(b"c")
    small = Pictures(max_bytes=10)
    (d,) = small.keep("chat", (image(b"123456"),))
    (e,) = small.keep("chat", (image(b"1234567"),))
    assert small.get(d) is None and small.get(e)
    (f,) = small.keep("chat", (image(b"x" * 11),))  # larger than all the room there is
    assert small.get(e) is None and small.get(f) is None


def test_ids_cannot_be_guessed_and_belong_to_one_picture() -> None:
    ids = Pictures().keep(None, tuple(image() for _ in range(5)))
    assert len(set(ids)) == 5 and all(len(i) == 16 for i in ids)


class Fixture:
    def __init__(self, tmp_path: Path) -> None:
        self.file = tmp_path / "chats.db"
        self.chats = ChatSession(
            ChatStore(self.file),
            emit=lambda m, p: None,
            load_history=lambda *a: None,
            busy=lambda: False,
        )
        self.calls: dict[str, Any] = {}
        server = SimpleNamespace(handle=self.calls.__setitem__)
        app = SimpleNamespace(agent=SimpleNamespace(), chats=self.chats)
        agent_rpc.register(server, app, RLock())  # type: ignore[arg-type]

    def look(self, text: str) -> tuple[str, str]:
        """A new chat in which SPA looked at something: its id and the picture's."""
        self.chats.new()
        self.chats.record("instruction.received", {"task_id": "t", "text": text})
        (key,) = self.chats.keep_pictures((image(),))
        self.chats.record("tool.pictures", {"task_id": "t", "tool": "x__zoom", "pictures": [key]})
        assert self.chats.active
        return self.chats.active, key

    def picture(self, key: str) -> dict[str, Any]:
        return self.calls["chats.picture"]({"id": key})


def test_the_step_keeps_an_id_and_the_picture_stays_in_memory(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    chat, key = fx.look("look")
    data = base64.b64encode(PIXELS).decode()
    assert fx.picture(key) == {"kept": True, "mime": "image/png", "data": data}
    # A chat opened again still names its pictures...
    fx.look("another")
    events = fx.chats.open(chat)["events"]
    assert events[-1]["method"] == "tool.pictures" and events[-1]["params"]["pictures"] == [key]
    # ...and nothing of them is on the disk.
    fx.chats.close()
    stored = b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.is_file())
    assert key.encode() in stored
    assert b"secret-pixels" not in stored and data.encode() not in stored


def test_a_deleted_chat_takes_its_pictures_along(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    first, gone = fx.look("first")
    _, stays = fx.look("second")
    fx.chats.delete(first)
    assert fx.picture(gone) == {"kept": False} and fx.picture(stays)["kept"]
    fx.chats.delete_all()
    assert fx.picture(stays) == {"kept": False}


def test_after_a_restart_the_step_says_that_its_picture_is_gone(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    _, key = fx.look("look")
    fx.chats.close()
    again = Fixture(tmp_path)
    again.chats.restore()
    assert again.chats.current()["events"][-1]["params"]["pictures"] == [key]
    assert again.picture(key) == {"kept": False}
