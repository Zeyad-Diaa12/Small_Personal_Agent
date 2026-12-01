"""Policy, memory, the agent loop with approvals, and the locked-down server."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import Agent
from spa_core.audit import AuditLog
from spa_core.config import Settings
from spa_core.memory import Memory, MemoryRefused
from spa_core.policy import Grants, decide
from spa_core.server import EventServer
from spa_core.tools import builtin_tools
from spa_model import ModelResponse, ScriptedBackend
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus


@pytest.fixture
def memory(tmp_path: Path) -> Memory:
    return Memory(tmp_path / "memory.db")


@pytest.fixture
def tools(memory: Memory):
    return {t.name: t for t in builtin_tools(memory, lambda: [])}


def _decide(tool, args, allowed=(), grants=None, overrides=None):
    return decide(
        tool, args, allowed_folders=list(allowed), overrides=overrides or {},
        grants=grants or Grants(), forbidden=[Path("/sys-protected")],
    )  # fmt: skip


# ---- policy (ADR-0012) ----------------------------------------------------------------------
def test_read_only_runs_and_reversible_needs_allowed_folder(tools, tmp_path: Path) -> None:
    assert _decide(tools["list_files"], {"path": str(tmp_path)}).action == "allow"
    target = {"path": str(tmp_path / "a.txt"), "content": "x"}
    assert _decide(tools["write_file"], target, allowed=[tmp_path]).action == "allow"
    asked = _decide(tools["write_file"], target, allowed=[tmp_path / "other"])
    assert asked.action == "ask" and "always" not in asked.scopes


def test_overwriting_and_deleting_always_ask_without_always_allow(tools, tmp_path: Path) -> None:
    existing = tmp_path / "a.txt"
    existing.write_text("old")
    d = _decide(tools["write_file"], {"path": str(existing), "content": "new"}, allowed=[tmp_path])
    assert (d.action, d.risk, d.scopes) == ("ask", "destructive", ("once",))
    grants = Grants(always={"delete_file"}, task={"delete_file"})
    d = _decide(tools["delete_file"], {"path": str(existing)}, allowed=[tmp_path], grants=grants)
    assert d.action == "ask"


def test_sensitive_asks_until_granted(tools) -> None:
    args = {"url": "https://example.com"}
    assert _decide(tools["fetch_url"], args).action == "ask"
    assert _decide(tools["fetch_url"], args, grants=Grants(task={"fetch_url"})).action == "allow"


def test_protected_and_secret_paths_are_denied(tools) -> None:
    d = _decide(tools["write_file"], {"path": "/sys-protected/x", "content": "x"}, allowed=["/"])
    assert d.action == "deny"
    d = _decide(tools["read_file"], {"path": str(Path.home() / ".ssh" / "id_rsa")})
    assert d.action == "deny"


# ---- memory (ADR-0018) ----------------------------------------------------------------------
def test_memory_stores_searches_deletes_and_refuses_secrets(memory: Memory) -> None:
    note = memory.remember("My manager is Omar.")
    assert memory.search("who is my manager")[0]["id"] == note
    with pytest.raises(MemoryRefused):
        memory.remember("my password is hunter2")
    with pytest.raises(MemoryRefused):
        memory.remember("card 4111 1111 1111 1111")
    assert memory.delete(note) and memory.all() == []


# ---- the agent loop -------------------------------------------------------------------------
class Harness:
    def __init__(self, tmp_path: Path, script: list[ModelResponse]) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.settings = Settings(allowed_folders=[str(tmp_path / "ok")])
        self.memory = Memory(tmp_path / "m.db")
        self.audit = AuditLog(tmp_path / "audit.jsonl")
        self.agent = Agent(
            settings=lambda: self.settings,
            backend=lambda: ScriptedBackend(script),
            tools=lambda: builtin_tools(self.memory, lambda: []),
            audit=self.audit,
            memory=self.memory,
            emit=lambda m, p: self.events.append((m, p)),
            save_always=self.settings.always_allow.append,
        )

    def wait_for(self, method: str, timeout: float = 5.0) -> dict[str, Any]:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for m, p in self.events:
                if m == method:
                    return p
            time.sleep(0.01)
        raise AssertionError(f"no {method}; got {[m for m, _ in self.events]}")

    def methods(self) -> list[str]:
        return [m for m, _ in self.events]


def test_task_runs_tools_and_completes(tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "a.txt").write_text("hello")
    h = Harness(
        tmp_path,
        [
            ModelResponse.of_call("read_file", {"path": str(tmp_path / "ok" / "a.txt")}),
            ModelResponse.of_text("It says hello."),
        ],
    )
    h.agent.submit("What is in a.txt?")
    assert h.wait_for("task.completed")["answer"] == "It says hello."
    m = h.methods()
    assert m.index("instruction.received") < m.index("tool.started") < m.index("tool.finished")
    kinds = [e["kind"] for e in h.audit.tail()]
    assert kinds == ["instruction", "tool_check", "tool_result", "task_completed"]


def test_rejected_approval_does_not_run_the_tool(tmp_path: Path) -> None:
    target = tmp_path / "ok" / "keep.txt"
    target.parent.mkdir()
    target.write_text("keep")
    h = Harness(
        tmp_path,
        [ModelResponse.of_call("delete_file", {"path": str(target)}), ModelResponse.of_text("OK.")],
    )
    h.agent.submit("delete keep.txt")
    req = h.wait_for("approval.requested")
    assert req["risk"] == "destructive" and req["scopes"] == ["once"]
    with pytest.raises(ValueError, match="not offered"):
        h.agent.respond(req["approval_id"], "approve", "always")
    h.agent.respond(req["approval_id"], "reject")
    h.wait_for("task.completed")
    assert target.exists()
    assert "tool.started" not in h.methods()


def test_approved_for_task_is_not_asked_again(tmp_path: Path) -> None:
    out = tmp_path / "elsewhere"
    out.mkdir()
    (tmp_path / "ok").mkdir()
    h = Harness(
        tmp_path,
        [
            ModelResponse.of_call("create_folder", {"path": str(out / "a")}),
            ModelResponse.of_call("create_folder", {"path": str(out / "b")}),
            ModelResponse.of_text("Done."),
        ],
    )
    h.agent.submit("make two folders")
    h.agent.respond(h.wait_for("approval.requested")["approval_id"], "approve", "task")
    h.wait_for("task.completed")
    assert (out / "a").is_dir() and (out / "b").is_dir()
    assert h.methods().count("approval.requested") == 1


def test_invalid_calls_are_never_run_and_kill_switch_blocks_new_tasks(tmp_path: Path) -> None:
    h = Harness(
        tmp_path,
        [ModelResponse.of_call("delete_file", {"path": 3}), ModelResponse.of_text("Sorry.")],
    )
    h.agent.submit("x")
    h.wait_for("task.completed")
    assert "approval.requested" not in h.methods()
    h.agent.stop()
    with pytest.raises(RuntimeError, match="stopped"):
        h.agent.submit("y")
    h.agent.unstop()


def test_cancel_while_waiting_for_approval(tmp_path: Path) -> None:
    h = Harness(tmp_path, [ModelResponse.of_call("fetch_url", {"url": "https://example.com"})])
    h.agent.submit("fetch")
    h.wait_for("approval.requested")
    h.agent.cancel()
    h.wait_for("task.cancelled")
    assert "tool.started" not in h.methods()


# ---- server (ADR-0013) ----------------------------------------------------------------------
def _serve(server: EventServer) -> tuple[asyncio.AbstractEventLoop, int]:
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    port = asyncio.run_coroutine_threadsafe(server.start(), loop).result(5)
    return loop, port


def _auth(token: str) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "auth", "params": {"token": token}})


def test_server_requires_token_and_checks_origin() -> None:
    server = EventServer("secret-token", "s1")
    server.handle("state.get", lambda p: {"ok": True})
    loop, port = _serve(server)
    url = f"ws://127.0.0.1:{port}"

    async def scenario() -> None:
        async with connect(url) as ws:  # wrong token: closed
            await ws.send(_auth("nope"))
            with pytest.raises(ConnectionClosed):
                await ws.recv()
        with pytest.raises(InvalidStatus):  # a web page's origin is refused
            async with connect(url, origin="https://evil.example"):  # type: ignore[arg-type]
                pass
        async with connect(url, origin="http://tauri.localhost") as ws:  # type: ignore[arg-type]
            await ws.send(_auth("secret-token"))
            assert json.loads(await ws.recv())["result"]["schema"] == "spa.events/1"
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "state.get"}))
            assert json.loads(await ws.recv())["result"] == {"ok": True}
            server.emit("agent.thinking", {"step": 1})
            event = json.loads(await ws.recv())
            assert event["method"] == "agent.thinking" and event["params"]["seq"] == 1
            await ws.send("not json")
            with pytest.raises(ConnectionClosed):
                await ws.recv()

    asyncio.run(scenario())
    asyncio.run_coroutine_threadsafe(server.close(), loop).result(5)
    loop.call_soon_threadsafe(loop.stop)


def test_secret_folders_cannot_be_reached_by_odd_spellings(tools) -> None:
    home = Path.home()
    for raw in (home / ".ssh." / "id_rsa", home / "x" / ".." / ".SSH" / "config",
                home / ".config" / "gh" / "hosts.yml", home / ".netrc"):  # fmt: skip
        assert _decide(tools["read_file"], {"path": str(raw)}).action == "deny", raw


def test_memory_writes_always_ask_once(tools) -> None:
    d = _decide(tools["remember"], {"text": "x"}, grants=Grants(always={"remember"}))
    assert (d.action, d.scopes) == ("ask", ("once",))


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8080/", "http://localhost/", "http://192.168.1.1/", "http://[::1]/",
            "http://169.254.169.254/latest/meta-data", "file:///C:/Windows/win.ini"],
)  # fmt: skip
def test_fetch_refuses_local_and_private_addresses(tools, url: str) -> None:
    from spa_core.tools import ToolFailed

    with pytest.raises(ToolFailed):
        tools["fetch_url"].run({"url": url})


# ---- reading documents and staying inside the model's context ------------------------------
def _zip(path: Path, members: dict[str, str]) -> Path:
    import zipfile

    with zipfile.ZipFile(path, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return path


def test_read_file_extracts_office_text_and_refuses_binary(tools, tmp_path: Path) -> None:
    from spa_core.tools import ToolFailed

    read = tools["read_file"].run
    slide = (
        "<p:sld><a:p><a:r><a:t>Recommender systems</a:t></a:r></a:p>"
        "<a:p><a:r><a:t>Q&amp;A</a:t></a:r></a:p></p:sld>"
    )
    pptx = _zip(tmp_path / "deck.pptx", {
        "ppt/slides/slide2.xml": slide.replace("Recommender systems", "Second"),
        "ppt/slides/slide1.xml": slide,
    })  # fmt: skip
    text = read({"path": str(pptx)})
    assert text.index("Slide 1") < text.index("Recommender systems") < text.index("Slide 2")
    assert "Q&A" in text and "<a:t>" not in text
    docx = _zip(tmp_path / "note.docx", {
        "word/document.xml": '<w:body><w:p><w:r><w:t xml:space="preserve">Hello </w:t></w:r>'
        '<w:r><w:t>world</w:t></w:r></w:p></w:body>',
    })  # fmt: skip
    assert read({"path": str(docx)}) == "Hello world"
    blob = tmp_path / "image.bin"
    blob.write_bytes(b"\x89PNG\x00\x01\x02" * 100)
    with pytest.raises(ToolFailed, match="binary"):
        read({"path": str(blob)})
    with pytest.raises(ToolFailed, match="PDF"):
        (tmp_path / "a.pdf").write_bytes(b"%PDF-1.7")
        read({"path": str(tmp_path / "a.pdf")})
    long = tmp_path / "long.txt"
    long.write_text("x" * 30_000)
    first = read({"path": str(long)})
    assert "start=12000" in first and len(first) < 12_200
    assert "start=" not in read({"path": str(long), "start": 24_000}).split("[")[-1]


class _Recorder:
    """A backend that records the size of every request; optionally overflows once."""

    def __init__(self, replies: list[ModelResponse], overflow_first: bool = False) -> None:
        self.replies = replies
        self.sizes: list[int] = []
        self.overflow = overflow_first

    def generate(self, messages, tools, config):
        from spa_model import BackendError

        size = sum(len(m.content) for m in messages) + len(json.dumps([t.to_mcp() for t in tools]))
        self.sizes.append(size)
        if self.overflow:
            self.overflow = False
            raise BackendError(
                'HTTP 400 from model server: {"error":{"code":400,"message":"request (9000 '
                'tokens) exceeds the available context size (4096 tokens), try increasing it",'
                f'"type":"exceed_context_size_error","n_prompt_tokens":{size // 2},"n_ctx":4096}}}}'
            )
        return self.replies.pop(0)


def test_large_tool_results_are_cut_to_fit_and_kept_short_in_history(tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    big = tmp_path / "ok" / "big.txt"
    big.write_text("word " * 6000)
    h = Harness(tmp_path, [])
    h.settings.model.context, h.settings.model.max_tokens = 4096, 512
    rec = _Recorder([
        ModelResponse.of_call("read_file", {"path": str(big)}),
        ModelResponse.of_text("It is a long file."),
        ModelResponse.of_text("Hi again."),
    ])  # fmt: skip
    h.agent._backend = lambda: rec  # type: ignore[assignment]
    h.agent.submit("Read big.txt")
    h.wait_for("task.completed")
    budget = (4096 - 512 - 384) * 3
    assert max(rec.sizes) <= budget
    tool_msgs = [m for m in h.agent._history if m.role == "tool"]
    assert tool_msgs and all(len(m.content) < 800 for m in tool_msgs)
    h.events.clear()
    h.agent.submit("Hello")
    assert h.wait_for("task.completed")["answer"] == "Hi again."


def test_context_overflow_is_retried_smaller_once(tmp_path: Path) -> None:
    (tmp_path / "ok").mkdir()
    big = tmp_path / "ok" / "big.txt"
    big.write_text("lorem ipsum " * 900)
    h = Harness(tmp_path, [])
    rec = _Recorder(
        [ModelResponse.of_call("read_file", {"path": str(big)}), ModelResponse.of_text("Done.")]
    )
    h.agent._backend = lambda: rec  # type: ignore[assignment]
    h.agent.submit("Read it")
    assert h.wait_for("task.completed")["answer"] == "Done."
    rec2 = _Recorder([ModelResponse.of_text("x")], overflow_first=True)
    rec2.overflow = True
    h.events.clear()
    h.agent._backend = lambda: rec2  # type: ignore[assignment]
    h.agent.submit("Again")
    h.wait_for("task.completed")
    assert len(rec2.sizes) == 2 and rec2.sizes[1] <= rec2.sizes[0]


def test_companion_settings_round_trip_and_are_clamped() -> None:
    s = Settings.from_dict(
        {"companion": {"sleep_after_minutes": 999, "sleep_corner": "middle", "scale": 7}}
    )
    assert (s.companion.sleep_after_minutes, s.companion.sleep_corner, s.companion.scale) == (
        240, "bottom-right", 3,
    )  # fmt: skip
    back = Settings.from_dict(json.loads(json.dumps(s.to_dict())))
    assert back.companion == s.companion
    assert Settings.from_dict({}).companion.sleep_after_minutes == 5


def test_hardware_profiles_prefer_the_gpu_and_scale_with_the_machine() -> None:
    from spa_core.hardware import Hardware, profiles

    def pick(hw: Hardware) -> dict[str, tuple[str, int]]:
        return {p.id: (p.alias, p.gpu_layers) for p in profiles(hw, "qwen")}

    laptop = pick(Hardware(32, 24, "RTX 4060", 8, False))
    assert laptop == {
        "light": ("qwen3.5-2b", 99), "balanced": ("qwen3.5-4b", 99), "high": ("qwen3.5-9b", 99),
    }  # fmt: skip
    cpu_only = pick(Hardware(8, 8, None, 0, False))
    assert all(alias == "qwen3.5-2b" and layers == 0 for alias, layers in cpu_only.values())
    assert [p.recommended for p in profiles(Hardware(8, 8, None, 0, False))] == [False, True, False]
