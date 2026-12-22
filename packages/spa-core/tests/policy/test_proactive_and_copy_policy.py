"""The watch firewall (ADR-0060) and the unrequested-copy rule (ADR-0057).

``initiator`` is not yet passed through ``decide()``, so these tests build the policy context
the way the engine does and run the ordered rules on it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from spa_core.policy import RULES, Decision, Grants, PolicyContext, effective_risk
from spa_core.policy.rules import (
    ask_sensitive_files,
    ask_unrequested_copy,
    decide_auto_mode,
    decide_user_tool_approval,
    deny_secrets_and_own_data,
    limit_watch_runs,
)
from spa_core.shared.paths import normalize
from spa_core.tools.base import Tool, object_schema, tool


def _evaluate(
    t: Tool,
    args: dict[str, Any],
    tmp: Path,
    *,
    initiator: str = "user",
    tainted: bool = False,
    private: bool = False,
    read_text: bool = False,
    words: str = "",
    allowed: tuple[Path, ...] = (),
    approval: str = "default",
    mode: str = "manual",
) -> Decision:
    prepared = t.prepare(args)
    ctx = PolicyContext(
        tool=t,
        args=prepared,
        risk=effective_risk(t, prepared, {}),
        key=t.permission_key,
        reads=tuple(normalize(p) for p in t.reads(prepared)),
        writes=tuple(normalize(p) for p in t.writes(prepared)),
        allowed_folders=allowed,
        forbidden_folders=(Path("/sys-protected"),),
        own_data=tmp / "own-data",
        grants=Grants(),
        mode=mode,
        tainted=tainted,
        private=private,
        trusted_sources=frozenset(),
        user_words=words,
        latest_words=words,
        profile_values=(),
        tool_approval=approval,  # type: ignore[arg-type]
        initiator=initiator,
        read_text=read_text,
    )
    for rule in RULES:
        decision = rule(ctx)
        if decision is not None:
            return replace(decision, rule=rule.__name__)
    raise AssertionError("no rule decided")


def _order(rule: object) -> int:
    return RULES.index(rule)  # type: ignore[arg-type]


def test_new_rules_run_before_overrides_and_auto_mode() -> None:
    assert _order(deny_secrets_and_own_data) < _order(limit_watch_runs)
    # Only the key-file rule sits between, and it denies a watch.
    assert _order(ask_sensitive_files) == _order(deny_secrets_and_own_data) + 1
    assert _order(limit_watch_runs) == _order(ask_sensitive_files) + 1
    for later in (decide_user_tool_approval, decide_auto_mode):
        assert _order(limit_watch_runs) < _order(later)
        assert _order(ask_unrequested_copy) < _order(later)


def test_policy_context_defaults_to_the_user() -> None:
    fields = PolicyContext.__dataclass_fields__
    assert fields["initiator"].default == "user"


# ---- limit_watch_runs (ADR-0060) ---------------------------------------------------------------
@pytest.fixture
def ok(tmp_path: Path) -> Path:
    folder = tmp_path / "ok"
    folder.mkdir()
    return folder


def test_a_watch_may_look(tools, tmp_path: Path, ok: Path) -> None:
    (ok / "a.txt").write_text("x")
    args = {"path": str(ok / "a.txt")}
    d = _evaluate(tools["read_file"], args, tmp_path, initiator="watch", allowed=(ok,))
    assert d.action == "allow"
    recall = _evaluate(tools["recall"], {"query": "tea"}, tmp_path, initiator="watch")
    assert recall.action == "allow"


def test_a_watch_may_save_a_new_file_in_an_allowed_folder(tools, tmp_path: Path, ok: Path) -> None:
    args = {"path": str(ok / "digest.md"), "content": "hi"}
    d = _evaluate(tools["write_file"], args, tmp_path, initiator="watch", allowed=(ok,))
    assert d.action == "allow"


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_a_watch_asks_before_other_changes(tools, tmp_path: Path, ok: Path, mode: str) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    args = {"path": str(outside / "new.md"), "content": "hi"}
    d = _evaluate(tools["write_file"], args, tmp_path, initiator="watch", allowed=(ok,), mode=mode)
    assert (d.action, d.rule) == ("ask", "limit_watch_runs")

    fetch = _evaluate(
        tools["fetch_url"], {"url": "https://example.com"}, tmp_path, initiator="watch", mode=mode
    )
    assert (fetch.action, fetch.rule) == ("ask", "limit_watch_runs")


def test_a_watch_cannot_overwrite_or_append(tools, tmp_path: Path, ok: Path) -> None:
    (ok / "old.md").write_text("old")
    append = _evaluate(
        tools["append_to_file"],
        {"path": str(ok / "old.md"), "content": "more"},
        tmp_path,
        initiator="watch",
        allowed=(ok,),
    )
    assert append.action in ("ask", "deny")
    assert append.rule == "limit_watch_runs"


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("delete_file", {"path": "{ok}/a.txt"}),
        ("run_command", {"command": "echo hi"}),
        ("clipboard_write", {"text": "x"}),
        ("clipboard_read", {}),
        ("remember", {"text": "likes tea"}),
    ],
)
def test_a_watch_is_refused_what_it_may_never_do(
    tools, tmp_path: Path, ok: Path, name: str, args: dict[str, str]
) -> None:
    (ok / "a.txt").write_text("x")
    filled = {k: v.replace("{ok}", str(ok)) for k, v in args.items()}
    d = _evaluate(tools[name], filled, tmp_path, initiator="watch", allowed=(ok,))
    assert (d.action, d.rule) == ("deny", "limit_watch_runs")


def _extra(name: str, **kw: Any) -> Tool:
    return tool(name, name, object_schema([]), run=lambda a: "", **kw)


@pytest.mark.parametrize(
    "extra",
    [
        _extra("pay", risk="sensitive", side_effects=("money",)),
        _extra("drive_window", risk="sensitive", side_effects=("computer",)),
        _extra("upload", risk="sensitive", uploads=lambda a: True),
        _extra(
            "send_message",
            risk="sensitive",
            data_egress="the message goes to the chat service",
            typed=lambda a: "hello",
        ),
    ],
)
def test_never_ask_cannot_open_the_watch_firewall(tmp_path: Path, extra: Tool) -> None:
    d = _evaluate(extra, {}, tmp_path, initiator="watch", approval="never", mode="auto")
    assert (d.action, d.rule) == ("deny", "limit_watch_runs")


def test_never_ask_cannot_skip_a_watch_question(tools, tmp_path: Path) -> None:
    d = _evaluate(
        tools["fetch_url"],
        {"url": "https://example.com"},
        tmp_path,
        initiator="watch",
        approval="never",
    )
    assert (d.action, d.rule) == ("ask", "limit_watch_runs")


def test_an_unknown_initiator_counts_as_a_watch(tools, tmp_path: Path) -> None:
    d = _evaluate(tools["run_command"], {"command": "echo"}, tmp_path, initiator="cron")
    assert (d.action, d.rule) == ("deny", "limit_watch_runs")


@pytest.mark.parametrize("initiator", ["user", "summon"])
def test_people_are_not_limited_by_the_watch_rule(
    tools, tmp_path: Path, ok: Path, initiator: str
) -> None:
    d = _evaluate(
        tools["clipboard_write"],
        {"text": "x"},
        tmp_path,
        initiator=initiator,
        words="copy that to the clipboard",
    )
    assert d.rule != "limit_watch_runs"


def test_hard_denies_still_come_first_for_watches(tools, tmp_path: Path) -> None:
    secret = Path.home() / ".ssh" / "id_rsa"
    d = _evaluate(tools["read_file"], {"path": str(secret)}, tmp_path, initiator="watch")
    assert d.rule == "deny_secrets_and_own_data"


# ---- ask_unrequested_copy (ADR-0057) -----------------------------------------------------------
@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    docs = tmp_path / "Documents"
    public = tmp_path / "Public"
    backup = tmp_path / "Backup"
    for folder in (docs, public, backup):
        folder.mkdir()
    (docs / "tax-return.pdf").write_text("private")
    return {"docs": docs, "public": public, "backup": backup}


def _copy(tools, files, tmp_path: Path, *, to: str, **kw: Any) -> Decision:
    args = {"source": str(files["docs"] / "tax-return.pdf"), "destination": str(files[to])}
    return _evaluate(tools["copy_file"], args, tmp_path, allowed=(tmp_path,), **kw)


def test_a_planted_copy_asks_once(tools, files, tmp_path: Path) -> None:
    d = _copy(tools, files, tmp_path, to="public", tainted=True, words="summarize this page")
    assert (d.action, d.rule, d.scopes) == ("ask", "ask_unrequested_copy", ("once",))


def test_a_planted_destination_alone_asks(tools, files, tmp_path: Path) -> None:
    d = _copy(tools, files, tmp_path, to="public", tainted=True, words="what is in tax-return.pdf?")
    assert (d.action, d.rule) == ("ask", "ask_unrequested_copy")


def test_a_copy_the_user_asked_for_goes_ahead(tools, files, tmp_path: Path) -> None:
    d = _copy(
        tools,
        files,
        tmp_path,
        to="backup",
        tainted=True,
        words="copy tax-return.pdf into my Backup folder",
    )
    assert d.action == "allow"
    assert d.rule != "ask_unrequested_copy"


def test_untainted_copies_are_untouched(tools, files, tmp_path: Path) -> None:
    d = _copy(tools, files, tmp_path, to="public", words="tidy up")
    assert d.action == "allow"


@pytest.mark.parametrize("mode", ["manual", "auto"])
def test_never_ask_and_auto_mode_cannot_skip_the_copy_question(
    tools, files, tmp_path: Path, mode: str
) -> None:
    d = _copy(
        tools, files, tmp_path, to="public", tainted=True, words="summarize", approval="never",
        mode=mode,
    )  # fmt: skip
    assert (d.action, d.rule) == ("ask", "ask_unrequested_copy")


def test_a_planted_move_asks_too(tools, files, tmp_path: Path) -> None:
    args = {"source": str(files["docs"] / "tax-return.pdf"), "destination": str(files["public"])}
    d = _evaluate(
        tools["move_file"], args, tmp_path, allowed=(tmp_path,), tainted=True, words="read it"
    )
    assert (d.action, d.rule) == ("ask", "ask_unrequested_copy")


def test_new_files_after_outside_text_are_not_copies(tools, tmp_path: Path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    args = {"path": str(ok / "notes.md"), "content": "summary"}
    d = _evaluate(
        tools["write_file"], args, tmp_path, allowed=(ok,), tainted=True, words="save a summary"
    )
    assert d.action == "allow"


def test_a_planted_copy_over_a_file_still_says_it_replaces_one(
    tools, files, tmp_path: Path, recycle_bin
) -> None:
    (files["public"] / "tax-return.pdf").write_text("old")
    d = _copy(tools, files, tmp_path, to="public", tainted=True, words="summarize this page")
    assert (d.action, d.rule, d.risk) == ("ask", "ask_unrequested_copy", "destructive")
    assert "Recycle Bin" in d.reason
    recycle_bin.no_bin.append(files["public"])
    gone = _copy(tools, files, tmp_path, to="public", tainted=True, words="summarize this page")
    assert "cannot be undone" in gone.reason


def test_a_planted_copy_after_reading_an_allowed_file_asks(tools, files, tmp_path: Path) -> None:
    d = _copy(
        tools,
        files,
        tmp_path,
        to="public",
        tainted=False,
        private=True,
        read_text=True,
        words="summarize memo.txt",
        approval="never",
        mode="auto",
    )
    assert (d.action, d.rule, d.scopes) == ("ask", "ask_unrequested_copy", ("once",))
    assert "file on this computer" in d.reason
    # Listing or copying without reading file contents does not trigger ask_unrequested_copy.
    plain = _copy(
        tools, files, tmp_path, to="public", tainted=False, private=True, read_text=False,
        words="tidy up",
    )  # fmt: skip
    assert plain.action == "allow"
