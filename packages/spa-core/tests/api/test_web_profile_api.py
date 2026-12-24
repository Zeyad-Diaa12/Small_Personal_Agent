"""The agent profile through the companion's methods (ADR-0077)."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from spa_core.api.server import RpcError
from spa_core.storage.web_profile import Cipher, WebProfileStore

EMAIL = "zeb.quill@example.org"
CARD = "4111 1111 1111 1111"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    from spa_core import app as app_module

    flip = lambda data: bytes(b ^ 7 for b in data)  # noqa: E731
    monkeypatch.setattr(
        app_module, "open_web_profile",
        lambda folder: WebProfileStore(folder / "web_profile.bin", Cipher(flip, flip)),
    )  # fmt: skip
    application = app_module.Application(tmp_path)
    application._start_mcp = lambda: None  # type: ignore[method-assign]
    return application


def _call(app: Any, method: str, **params: Any) -> Any:
    return app.server._handlers[method](params)


def test_save_get_and_clear(app: Any, tmp_path: Path) -> None:
    empty = _call(app, "web_profile.get")
    assert {**empty, "revision": ""} == {
        "available": True, "reason": "", "unreadable": False, "details": {}, "answers": {},
        "revision": "",
    }  # fmt: skip
    saved = _call(app, "web_profile.save", details={"email": f" {EMAIL} "}, answers={"Size": "M"},
                  revision=empty["revision"])  # fmt: skip
    assert saved == _call(app, "web_profile.get") and saved["details"] == {"email": EMAIL}
    assert saved["revision"] != empty["revision"]
    cleared = _call(app, "web_profile.clear")
    assert cleared["details"] == {} and cleared["revision"] not in (
        saved["revision"],
        empty["revision"],
    )
    assert not (tmp_path / "web_profile.bin").exists()


def test_two_windows_can_not_overwrite_each_other(app: Any) -> None:
    old = _call(app, "web_profile.get")["revision"]
    _call(app, "web_profile.save", details={"email": EMAIL}, answers={}, revision=old)
    for revision in (old, "", None, 5):
        with pytest.raises(RpcError, match="another window"):
            _call(app, "web_profile.save", details={}, answers={}, revision=revision)
    with pytest.raises(RpcError, match="another window"):
        _call(app, "web_profile.save", details={}, answers={})
    assert _call(app, "web_profile.get")["details"] == {"email": EMAIL}


def test_no_input_or_output_reaches_a_log_an_event_or_an_error(
    app: Any, tmp_path: Path, caplog: Any
) -> None:
    caplog.set_level(logging.DEBUG)
    events: list[Any] = []
    app.server.emit = lambda m, p: events.append((m, p))

    def ask(method: str, params: Any) -> Any:
        raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        return asyncio.run(app.server._dispatch(raw))

    revision = ask("web_profile.get", {})["result"]["revision"]
    bad = [
        {"details": {"company": CARD}, "answers": {}, "revision": revision},
        {"details": {EMAIL: "x"}, "answers": {}, "revision": revision},
        {"details": [EMAIL], "answers": {}, "revision": revision},
        {"details": EMAIL, "answers": {}, "revision": revision},
        {"details": {}, "answers": {"Password": EMAIL}, "revision": revision},
        {"details": {"email": {"x": EMAIL}}, "answers": {}, "revision": revision},
        {"details": {"email": EMAIL}, "answers": {}, "revision": EMAIL},
    ]
    for params in bad:
        error = ask("web_profile.save", params)["error"]
        assert error["message"] and EMAIL not in repr(error) and "4111" not in repr(error)
    assert "result" in ask(
        "web_profile.save", {"details": {"email": EMAIL}, "answers": {}, "revision": revision}
    )
    assert "result" in ask("web_profile.get", {}) and "result" in ask("web_profile.clear", {})
    kept = [
        p.read_text(encoding="utf-8", errors="replace") for p in tmp_path.rglob("*") if p.is_file()
    ]
    for text in (*kept, repr(events), caplog.text):
        assert EMAIL not in text and "4111" not in text
    kinds = [e for e in app.audit.tail() if e["kind"].startswith("web_profile")]
    assert [e["kind"] for e in kinds] == ["web_profile_saved", "web_profile_cleared"]
    assert (
        kinds[0]["details"] == ["email"] and kinds[0]["answers"] == 0 and kinds[0]["by"] == "user"
    )


def test_a_file_that_can_not_be_read_says_so(tmp_path: Path, app: Any) -> None:
    (tmp_path / "web_profile.bin").write_bytes(b"broken")
    flip = lambda data: data  # noqa: E731
    app.web_profile = WebProfileStore(tmp_path / "web_profile.bin", Cipher(flip, flip))
    got = _call(app, "web_profile.get")
    assert not got["available"] and got["unreadable"] and "can't be read" in got["reason"]
    assert _call(app, "web_profile.clear")["available"]


def test_no_tool_can_read_or_change_the_file(app: Any, check: Any, tmp_path: Path) -> None:
    tools = app.tools.by_name()
    path = str(tmp_path / "web_profile.bin")
    for name, args in (
        ("read_file", {"path": path}), ("write_file", {"path": path, "content": "x"}),
        ("delete_file", {"path": path}), ("move_file", {"source": path, "destination": path + "2"}),
    ):  # fmt: skip
        assert check(tools[name], args, allowed=[tmp_path], mode="auto").action == "deny", name
    assert not any("web_profile" in name for name in tools)


def test_the_browser_offers_the_details_while_there_are_some(app: Any) -> None:
    revision = _call(app, "web_profile.get")["revision"]
    _call(app, "web_profile.save", details={"email": EMAIL}, answers={}, revision=revision)

    def names() -> set[str]:
        return {t.name for t in app.tools.all()}

    assert "browser_fill_profile" not in names()
    app.settings.browser_use = True
    assert {"browser_fill_profile", "browser_fill"} <= names()
    # Computer use hides what this browser shows, so both know the same details.
    assert app.mcp_service._own_browser._veil.hide(f"Hi {EMAIL}") == "Hi (your email)"
    _call(app, "web_profile.clear")
    assert "browser_fill_profile" not in names() and "browser_fill" in names()
