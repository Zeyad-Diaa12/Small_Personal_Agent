"""Tools that act on the computer: opening things, archives, the shell, files, the clipboard."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest
from spa_core.policy import Grants
from spa_core.tools import ToolFailed
from spa_core.tools.builtin import apps


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record what would be opened instead of opening it."""
    calls: list[str] = []
    monkeypatch.setattr(apps, "open_with_default_app", calls.append)
    return calls


def test_the_tool_list_says_which_tools_always_ask(tools) -> None:
    """The Tools page offers "Don't ask" only where the policy allows it (2026-12-05)."""
    assert tools["run_command"].describe()["spa"]["always_ask"] is True
    assert tools["read_file"].describe()["spa"]["always_ask"] is False


def test_open_path_risk_follows_what_the_file_can_do(tools, check, tmp_path: Path) -> None:
    deck = tmp_path / "rec_sys.pptx"
    deck.write_bytes(b"x")
    d = check(tools["open_path"], {"path": str(deck)}, allowed=[tmp_path])
    assert (d.action, d.risk) == ("allow", "reversible")
    d = check(tools["open_path"], {"path": str(deck)}, allowed=[tmp_path / "other"])
    assert d.action == "ask" and d.scopes == ("once", "task")
    names = ("setup.exe", "run.ps1", "budget.xlsm", "link.lnk", "notes.weird", "README")
    # Windows opens these as setup.exe, so their suffix must not count.
    names += ("setup.exe.", "setup.exe ", "setup.exe...", "notes.pdf:setup.exe")
    for name in names:
        d = check(tools["open_path"], {"path": str(tmp_path / name)}, allowed=[tmp_path])
        assert (d.action, d.risk, d.scopes) == ("ask", "destructive", ("once",)), name
    assert check(tools["open_path"], {"path": str(tmp_path)}, allowed=[tmp_path]).action == "allow"


def test_open_path_opens_and_never_reads(tools, tmp_path: Path, opened: list[str]) -> None:
    deck = tmp_path / "rec_sys.pptx"
    deck.write_bytes(b"secret slide text")
    result = tools["open_path"].run({"path": str(deck)})
    assert opened == [str(deck)] and "secret" not in result
    with pytest.raises(ToolFailed):
        tools["open_path"].run({"path": str(tmp_path / "missing.pptx")})
    for name in ("rec_sys.pptx.", "rec_sys.pptx ", "rec_sys.pptx:x.exe"):
        with pytest.raises(ToolFailed):
            tools["open_path"].run({"path": str(tmp_path / name)})
    assert opened == [str(deck)]


def test_open_url_and_launch_app_refuse_what_they_should(tools, check) -> None:
    with pytest.raises(ToolFailed):
        tools["open_url"].run({"url": "file:///C:/Windows/System32/cmd.exe"})
    with pytest.raises(ToolFailed):
        tools["open_url"].run({"url": "javascript:alert(1)"})
    assert check(tools["open_url"], {"url": "https://example.com"}).action == "ask"
    for shell in ("cmd", "PowerShell", "wt.exe", "C:\\Windows\\notepad.exe", "python", "mshta"):
        with pytest.raises(ToolFailed):
            tools["launch_app"].run({"name": shell})


def test_open_url_opens_the_browser_the_user_names(tools, monkeypatch: pytest.MonkeyPatch) -> None:
    """Asked for YouTube Music in Brave, SPA used its own browser (reported 2026-12-05). A
    named browser opens the page in that browser, with no shell, and says what comes next."""
    from spa_core.integrations.browser import installed

    brave = Path("C:/Brave/brave.exe")
    monkeypatch.setattr(installed, "find_program", {"brave.exe": brave}.get)
    started: list[list[str]] = []
    monkeypatch.setattr(
        "spa_core.tools.builtin.apps.subprocess.Popen", lambda args, **kw: started.append(args)
    )
    out = tools["open_url"].run({"url": "https://music.youtube.com/", "browser": "Brave"})
    assert started == [[str(brave), "https://music.youtube.com/"]]
    assert "Brave" in out and "computer use" in out
    with pytest.raises(ToolFailed, match=r"Brave, Google Chrome|not installed"):
        tools["open_url"].run({"url": "https://music.youtube.com/", "browser": "Chrome"})
    with pytest.raises(ToolFailed, match="http and https"):
        tools["open_url"].run({"url": "--remote-debugging-port=9222", "browser": "Brave"})
    assert len(started) == 1


def test_launch_app_refuses_a_shell_matched_by_part_of_its_name(
    tools, monkeypatch: pytest.MonkeyPatch, opened: list[str]
) -> None:
    shortcuts = {
        "windows powershell": Path("Windows PowerShell.lnk"),
        "python 3.13 (64-bit)": Path("Python 3.13 (64-bit).lnk"),
        "snipping tool": Path("Snipping Tool.lnk"),
    }
    monkeypatch.setattr(apps, "_start_menu_apps", lambda: shortcuts)
    monkeypatch.setattr(sys, "platform", "win32")
    for partial in ("power", "python 3"):
        with pytest.raises(ToolFailed, match="use run_command"):
            tools["launch_app"].run({"name": partial})
    assert tools["launch_app"].run({"name": "snipping"}) == "Started Snipping Tool."
    assert opened == ["Snipping Tool.lnk"]


def test_run_command_always_asks_once_and_stays_in_allowed_folders(tmp_path: Path) -> None:
    from spa_core.policy import Grants, decide
    from spa_core.storage import Memory
    from spa_core.tools import builtin_tools

    ok = tmp_path / "ok"
    ok.mkdir()
    tools = {t.name: t for t in builtin_tools(Memory(tmp_path / "m.db"), lambda: [str(ok)])}
    cmd = tools["run_command"]
    args = {"command": "echo hi", "folder": str(ok)}
    for grants, overrides in (
        (Grants(always={"run_command"}), {}),
        (Grants(), {"run_command": "read_only"}),
    ):
        d = decide(
            cmd, args, allowed_folders=[str(ok)], overrides=overrides, grants=grants, forbidden=[]
        )
        assert (d.action, d.scopes) == ("ask", ("once",))
    assert "hi" in cmd.run(args)
    with pytest.raises(ToolFailed, match="allowed folders"):
        cmd.run({"command": "echo hi", "folder": str(tmp_path)})
    with pytest.raises(ToolFailed, match="administrator"):
        cmd.run({"command": "Start-Process notepad -Verb RunAs", "folder": str(ok)})


def test_zip_round_trip_and_unzip_refuses_escapes_and_overwrites(tools, tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("A")
    (src / "sub" / "b.txt").write_text("B")
    out = tmp_path / "pack.zip"
    assert "2 files" in tools["zip_files"].run({"paths": [str(src)], "destination": str(out)})
    dest = tmp_path / "unpacked"
    assert "2 files" in tools["unzip"].run({"archive": str(out), "destination": str(dest)})
    assert (dest / "src" / "sub" / "b.txt").read_text() == "B"
    with pytest.raises(ToolFailed, match="overwritten"):
        tools["unzip"].run({"archive": str(out), "destination": str(dest)})
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../escaped.txt", "x")
    with pytest.raises(ToolFailed, match="outside"):
        tools["unzip"].run({"archive": str(evil), "destination": str(tmp_path / "e")})
    assert not (tmp_path / "escaped.txt").exists()


def test_file_info_and_system_tools_are_read_only(tools, check, tmp_path: Path) -> None:
    folder = tmp_path / "docs"
    folder.mkdir()
    f = folder / "a.txt"
    f.write_text("hello")
    assert "5 bytes" in tools["file_info"].run({"path": str(f)})
    assert "1 files" in tools["file_info"].run({"path": str(folder)})
    for name in ("file_info", "system_info", "list_processes"):
        assert check(tools[name], {"path": str(f)}).action == "allow"
    assert "Memory:" in tools["system_info"].run({})
    assert tools["list_processes"].run({"name": "python"})


def test_clipboard_read_asks_and_write_does_not(tools, check) -> None:
    said = {"user_words": "copy this and read my clipboard"}
    assert check(tools["clipboard_read"], {}, **said).action == "ask"
    assert check(tools["clipboard_write"], {"text": "x"}, **said).action == "allow"


@pytest.mark.parametrize("name", ["clipboard_read", "clipboard_write"])
@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_a_clipboard_use_nobody_asked_for_asks_first(tools, check, name: str, mode: str) -> None:
    """A small model copied and read the clipboard in the middle of a web search (v0.2.0
    report). It may still try, but the user decides (ADR-0053)."""
    args = {"text": "x"} if name == "clipboard_write" else {}
    searching = "search the news for rain"
    d = check(tools[name], args, mode=mode, user_words=searching)
    assert (d.action, d.scopes) == ("ask", ("once", "task"))
    assert "copying or pasting" in d.reason
    # Only the latest message counts: an earlier "copy" does not cover a new request.
    earlier = f"copy that\n{searching}"
    d = check(tools[name], args, mode=mode, user_words=earlier, latest_words=searching)
    assert d.action == "ask"
    # Nor does an "always allow" given when the clipboard was asked for.
    d = check(tools[name], args, mode=mode, user_words=searching, grants=Grants(always={name}))
    assert d.action == "ask"
    # Allowed for the task, it does not ask again.
    grants = Grants(task={name})
    d = check(tools[name], args, mode=mode, user_words=searching, grants=grants)
    assert d.action == "allow"


def test_download_refuses_local_addresses(tools, tmp_path: Path) -> None:
    tmp_path = tmp_path / "downloads"
    tmp_path.mkdir()
    for url in ("http://127.0.0.1/x", "http://localhost/x", "http://10.0.0.1/x", "ftp://x.org/y"):
        with pytest.raises(ToolFailed):
            tools["download_file"].run({"url": url, "destination": str(tmp_path)})
    assert not any(tmp_path.iterdir())


def test_launching_a_browser_says_how_to_open_a_site_in_it(
    tools, monkeypatch: pytest.MonkeyPatch, opened: list[str]
) -> None:
    """Asked to play a song on YouTube Music in Brave, Qwen 3.5 4B and 9B started Brave with
    launch_app and had no page to work in (routing check, 2026-12-05). Brave still starts, and
    the result names the call that opens the site in it."""
    monkeypatch.setattr(apps, "_start_menu_apps", lambda: {"brave": Path("Brave.lnk")})
    monkeypatch.setattr(sys, "platform", "win32")
    out = tools["launch_app"].run({"name": "Brave"})
    assert opened == ["Brave.lnk"]
    assert out.startswith("Started Brave.") and "open_url" in out and "'Brave'" in out


@pytest.mark.skipif(sys.platform != "win32", reason="the Start-menu lookup is Windows only")
def test_launch_app_suggests_names_when_nothing_matches(tools) -> None:
    with pytest.raises(ToolFailed, match="no app called"):
        tools["launch_app"].run({"name": "definitely-not-an-installed-app-xyz"})


def test_zip_overwrite_uses_real_destination(tools, check, tmp_path: Path):
    src = tmp_path / "notes.txt"
    src.write_text("test", encoding="utf-8")
    actual = tmp_path / "bundle.zip"
    actual.write_text("existing", encoding="utf-8")
    tool = tools["zip_files"]
    plan = tool.prepare({"paths": [str(src)], "destination": str(tmp_path / "bundle.other")})
    assert plan["destination"] == str(actual)
    decision = check(tool, plan, allowed=[str(tmp_path)])
    assert decision.action == "ask" and decision.risk == "destructive"


def test_clipboard_tools_are_sent_when_the_user_talks_about_the_clipboard(tools) -> None:
    """Otherwise they wait behind find_tools (ADR-0053)."""
    for name in ("clipboard_read", "clipboard_write"):
        offered = tools[name].offered
        assert not offered("open the news site and search for rain")
        assert offered("copy this address") and offered("Paste it into the note")
        assert offered("انسخ الرابط") and offered("what is on my clipboard?")
