"""Credential files are refused, files that often hold keys ask, and reading outside the allowed
folders asks (ADR-0073). Offline, in temporary folders."""

from __future__ import annotations

import importlib
import sys
import zipfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from spa_core.integrations.browser.session import BrowserSession
from spa_core.policy import Decision, Grants, Refused, prepare_checked
from spa_core.policy.paths import is_secret, is_sensitive_file
from spa_core.services.sensors.fs_sensor import FolderSensor
from spa_core.tools.base import Tool, ToolFailed
from spa_core.tools.builtin.browser import browser_tools
from spa_model import ToolSpec

REFUSE = (
    ".m2/settings.xml",
    ".cargo/credentials.toml",
    "AppData/Roaming/GitHub CLI/hosts.yml",
    "AppData/Roaming/gcloud/credentials.db",
    ".terraform.d/credentials.tfrc.json",
    ".vault-token",
    "AppData/Roaming/rclone/rclone.conf",
    ".cache/huggingface/token",
    ".claude/.credentials.json",
    ".codex/auth.json",
    "vaults/passwords.kdbx",
    "keys/id_rsa",
    "keys/id_ecdsa",
    "keys/id_ed25519",
    ".ssh/server.pem",  # a key file in .ssh is refused, not only asked about
    "AppData/Roaming/Microsoft/Credentials/blob",
    "AppData/Local/Microsoft/Credentials/blob",
    "AppData/Roaming/Microsoft/Protect/blob",
    "AppData/Local/Microsoft/Protect/blob",
    "AppData/Roaming/Opera Software/Opera Stable/Login Data",
    "AppData/Local/Vivaldi/User Data/Default/Cookies",
    "AppData/Local/Google/Chrome Beta/User Data/Default/Cookies",
    "AppData/Roaming/Code/User/globalStorage/state.vscdb",
    "AppData/Roaming/discord/Local Storage/leveldb/000003.log",
    # the same stores under another release channel, an older name or a backup's name
    "AppData/Local/Google/Chrome Dev/User Data/Default/Cookies",
    "AppData/Local/Google/Chrome SxS/User Data/Default/Cookies",
    "AppData/Local/Microsoft/Edge Beta/User Data/Default/Cookies",
    "AppData/Local/Microsoft/Edge Dev/User Data/Default/Cookies",
    "AppData/Local/Microsoft/Edge SxS/User Data/Default/Cookies",
    "AppData/Local/Chromium/User Data/Default/Cookies",
    "AppData/Roaming/Code/User/globalStorage/state.vscdb.backup",
    ".cargo/credentials",
    ".m2/settings-security.xml",
    # refused before ADR-0073 too
    "AppData/Local/Google/Chrome/User Data/Default/Cookies",
    "AppData/Local/Microsoft/Edge/User Data/Default/Cookies",
    "AppData/Roaming/Mozilla/Firefox/Profiles/x.default/key4.db",
    "AppData/Local/BraveSoftware/Local State",
    ".aws/credentials",
    ".config/gh/hosts.yml",
)
ASK = (
    ".env",
    ".env.local",
    ".env.production",
    "project/.ENV",
    "project/.npmrc",
    ".pypirc",
    "certs/server.pem",
    "certs/client.pfx",
    "certs/client.p12",
    "certs/server.key",
)
FREE = (
    ".env.example",
    ".env.sample",
    "environment.md",
    "keynote.pem.txt",
    "tokens/list.txt",
    "credentials",
    "keys/id_rsa.pub",
    "keys/id_ed25519.pub",
    "project/.m2/settings.xml",
    "project/.cargo/config.toml",
    "project/.cargo/credentials",
    "docs/microsoft/credentials-guide.txt",
    "site/google/chrome user data notes.txt",
    ".env/lib/site.py",  # a folder named .env does not make what is in it sensitive
)
TABLE = [
    *((rel, "refuse") for rel in REFUSE),
    *((rel, "ask") for rel in ASK),
    *((rel, "free") for rel in FREE),
]


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path / "spa-data"))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder of the test's own, alone in its parent."""
    folder = tmp_path / "users" / "alex"
    folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    return folder


def _file(path: Path, text: str = "data") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _link_dir(target: Path, link: Path) -> None:
    """A junction on Windows, which needs no admin rights; a symlink elsewhere."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        importlib.import_module("_winapi").CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


# ---- the table ------------------------------------------------------------------------------
@pytest.mark.parametrize(("rel", "expected"), TABLE)
def test_the_table(home: Path, rel: str, expected: str) -> None:
    spellings = (home / rel, home / "x" / ".." / rel, Path(str(home / rel).upper()))
    for path in spellings:
        assert is_secret(path) == (expected == "refuse"), path
        assert is_sensitive_file(path) == (expected == "ask"), path


def test_a_folder_named_like_a_secret_word_is_not_one(home: Path) -> None:
    for name in ("tokens", "credentials", ".env"):
        (home / name).mkdir()
        assert not is_secret(home / name)
        assert not is_sensitive_file(home / name)


def test_a_link_to_a_refused_folder_is_refused(home: Path, tmp_path: Path) -> None:
    _file(home / ".codex" / "auth.json")
    _link_dir(home / ".codex", tmp_path / "ok" / "notes")
    assert is_secret(tmp_path / "ok" / "notes" / "auth.json")


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS streams")
def test_a_stream_spelling_is_the_same_file(tmp_path: Path) -> None:
    assert is_secret(tmp_path / "id_rsa::$DATA")
    assert is_secret(tmp_path / "vault.kdbx::$DATA")
    assert is_sensitive_file(tmp_path / "server.pem::$DATA")
    assert is_sensitive_file(tmp_path / ".env:other")


# ---- every tool that reaches a file ----------------------------------------------------------
@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "ok"
    folder.mkdir()
    return folder


@pytest.fixture
def every(tools: dict[str, Tool]) -> dict[str, Tool]:
    browser = browser_tools(BrowserSession(Path("unused")), list, list)
    return {**tools, **{t.name: t for t in browser}}


def _calls(root: Path, file: Path) -> dict[str, tuple[str, dict[str, Any]]]:
    """One call of each tool that reaches ``file``; ``file`` sits in its own folder."""
    packed = root / "packed.zip"
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr(f"{file.parent.name}/{file.name}", "data")
    out = root / "out"
    return {
        "read": ("read_file", {"path": str(file)}),
        "info": ("file_info", {"path": str(file)}),
        "append": ("append_to_file", {"path": str(file), "content": "x"}),
        "write": ("write_file", {"path": str(file), "content": "x"}),
        "delete": ("delete_file", {"path": str(file)}),
        "copy": ("copy_file", {"source": str(file), "destination": str(root / "copy.txt")}),
        "move": ("move_file", {"source": str(file), "destination": str(root / "moved.txt")}),
        "zip": ("zip_files", {"paths": [str(file.parent)], "destination": str(root / "a.zip")}),
        "unzip": ("unzip", {"archive": str(packed), "destination": str(out)}),
        "upload": ("browser_upload", {"n": 1, "path": str(file)}),
    }


def _decided(
    check: Callable[..., Decision], tool: Tool, args: dict[str, Any], **kw: Any
) -> Decision:
    try:
        prepared = prepare_checked(tool, args)
    except Refused as exc:
        return exc.decision
    return check(tool, prepared, **kw)


TOOLS = ("read", "info", "append", "write", "delete", "copy", "move", "zip", "unzip", "upload")


SPELLINGS = ("plain", "dotdot", "link")


def _spelled(base: Path, rel: str, how: str, links: Path) -> Path:
    """A new file at ``rel``, written plainly, through ``..``, or through a link to its folder."""
    path = _file(base / rel)
    if how == "dotdot":
        (base / "x").mkdir()
        return base / "x" / ".." / rel
    if how == "link":
        link = links / "via"  # outside ``base``, so the link never leads into itself
        _link_dir(path.parent, link)
        return link / path.name
    return path


def _each_tool(check, every, file: Path, root: Path, home: Path) -> dict[str, Decision]:
    """What each tool that takes an existing file is told, in Auto mode with Never ask."""
    return {
        what: _decided(check, every[tool], args, allowed=[root, home], mode="auto",
                       tool_approvals={every[tool].permission_key: "never"})
        for what, (tool, args) in _calls(root, file).items()
        if what != "unzip"  # it makes new files: see the test of unzipping
    }  # fmt: skip


@pytest.mark.parametrize("how", SPELLINGS)
@pytest.mark.parametrize("rel", REFUSE)
def test_every_tool_is_refused_each_credential_path(check, every, root, home, rel, how) -> None:
    for what, decision in _each_tool(
        check, every, _spelled(home, rel, how, root), root, home
    ).items():
        assert decision.action == "deny", (what, decision.reason)


@pytest.mark.parametrize("how", SPELLINGS)
@pytest.mark.parametrize("rel", ASK)
def test_every_tool_asks_about_each_key_file_path(check, every, root, home, rel, how) -> None:
    file = _spelled(home, rel, how, root)
    for what, decision in _each_tool(check, every, file, root, home).items():
        got = (decision.action, decision.scopes, decision.grant)
        assert got == ("ask", ("once",), None), (what, decision.reason)
        assert "holds keys" in decision.reason, (what, decision.reason)


@pytest.mark.parametrize(
    ("rel", "expected"), [*((r, "deny") for r in REFUSE), *((r, "ask") for r in ASK)]
)
def test_unzipping_onto_each_path(check, every, root, home, rel, expected) -> None:
    packed = root / "packed.zip"
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr(rel, "data")
    args = {"archive": str(packed), "destination": str(home)}
    decision = _decided(check, every["unzip"], args, allowed=[root, home], mode="auto")
    assert decision.action == expected, decision.reason


def test_attaching_a_file_does_not_lift_its_own_rules(check, tools, root, outside) -> None:
    env, key = _file(outside / ".env"), _file(outside / "id_ecdsa")
    decision = _read(check, tools, env, root, attached=(env,))
    assert (decision.action, decision.scopes) == ("ask", ("once",)), decision.reason
    assert _read(check, tools, key, root, attached=(key,)).action == "deny"


@pytest.mark.parametrize("what", TOOLS)
@pytest.mark.parametrize("name", [".env", "server.pem", ".npmrc"])
@pytest.mark.parametrize(
    ("mode", "approval", "tainted"),
    [("manual", "default", False), ("auto", "never", False), ("auto", "never", True)],
)
def test_every_tool_asks_once_for_a_key_file(
    check, every, root, what, name, mode, approval, tainted
) -> None:
    file = _file(root / "project" / name)
    tool, args = _calls(root, file)[what]
    decision = _decided(
        check, every[tool], args, allowed=[root], mode=mode, tainted=tainted,
        user_words=f"use {file}", tool_approvals={every[tool].permission_key: approval},
    )  # fmt: skip
    assert (decision.action, decision.scopes, decision.grant) == ("ask", ("once",), None)
    assert name in decision.reason and "holds keys" in decision.reason


@pytest.mark.parametrize("what", TOOLS)
def test_a_watch_is_refused_a_key_file(check, every, root, what) -> None:
    file = _file(root / "project" / ".env")
    tool, args = _calls(root, file)[what]
    decision = _decided(check, every[tool], args, allowed=[root], initiator="watch")
    assert decision.action == "deny", decision.reason


def test_the_card_for_a_replaced_key_file_still_says_it_is_replaced(check, every, root) -> None:
    file = _file(root / "project" / ".env")
    decision = _decided(check, every["delete_file"], {"path": str(file)}, allowed=[root])
    assert decision.action == "ask" and "Recycle Bin" in decision.reason


def test_a_key_file_stays_in_a_listing_and_a_refused_one_does_not(every, root) -> None:
    _file(root / "notes.txt")
    _file(root / ".env")
    _file(root / ".codex" / "auth.json")
    _file(root / "vault.kdbx")
    _file(root / "id_rsa")
    _file(root / ".ssh" / "findme.txt")
    listing = every["list_files"].run({"path": str(root)})
    assert ".env" in listing and "notes.txt" in listing and ".codex/" in listing
    assert "vault.kdbx" not in listing and "id_rsa" not in listing and ".ssh" not in listing
    assert "3 entries that hold keys or credentials were left out" in listing
    inside = every["list_files"].run({"path": str(root / ".codex")})
    assert inside == "(empty folder)\n(1 entry that holds keys or credentials was left out)"


def test_search_neither_names_nor_walks_into_refused_entries(every, root) -> None:
    _file(root / ".env")
    _file(root / "id_rsa")
    _file(root / "vault.kdbx")
    _file(root / ".ssh" / "findme.txt")
    _file(root / "sub" / "findme-too.txt")
    found = every["search_files"].run({"query": "findme", "folder": str(root)})
    assert "findme-too.txt" in found and "findme.txt" not in found
    assert "left out" in found
    assert ".env" in every["search_files"].run({"query": ".env", "folder": str(root)})
    assert "vault" not in every["search_files"].run({"query": "vault", "folder": str(root)})


def test_search_does_not_follow_a_link_out_of_the_folder(every, root, tmp_path) -> None:
    _file(tmp_path / "elsewhere" / "findme.txt")
    _link_dir(tmp_path / "elsewhere", root / "shortcut")
    found = every["search_files"].run({"query": "findme", "folder": str(root)})
    assert "findme.txt" not in found


def test_a_folder_watch_skips_key_and_credential_files(tmp_path: Path) -> None:
    watched = tmp_path / "ok"
    for name in ("notes.txt", ".env", "server.pem", "id_rsa", ".env.example"):
        _file(watched / name)
    sensor = FolderSensor(
        lambda: [str(watched)], forbidden=lambda: [], own_data=lambda: tmp_path / "own"
    )
    assert set(sensor.snapshot({"path": str(watched)})) == {"notes.txt", ".env.example"}


# ---- refusals come before a tool opens anything ----------------------------------------------
def test_a_refused_path_stops_the_call_before_prepare(every, root) -> None:
    opened: list[dict[str, Any]] = []
    _file(root / ".ssh" / "id_rsa")

    def spy(a: dict[str, Any]) -> dict[str, Any]:
        opened.append(a)
        return a

    for name, args in (
        ("zip_files", {"paths": [str(root / ".ssh")], "destination": str(root / "a.zip")}),
        ("unzip", {"archive": str(root / ".ssh" / "a.zip"), "destination": str(root / "out")}),
        ("copy_file", {"source": str(root / ".ssh" / "id_rsa"), "destination": str(root / "c")}),
    ):
        with pytest.raises(Refused):
            prepare_checked(replace(every[name], prepare=spy), args)
    assert opened == []


def test_notes_a_model_writes_for_itself_are_not_read_as_prepared(every, root) -> None:
    _file(root / "notes.txt")
    args = {"paths": [str(root / "notes.txt")], "destination": str(root / "a.zip"), "_files": 3}
    assert prepare_checked(every["zip_files"], args)["_files"][0][1] == "notes.txt"


# ---- reading outside the allowed folders -----------------------------------------------------
@pytest.fixture
def outside(tmp_path: Path) -> Path:
    folder = tmp_path / "other" / "reports"
    folder.mkdir(parents=True)
    _file(folder / "a.txt")
    _file(folder / "b.txt")
    _file(folder / "sub" / "c.txt")
    _file(folder.parent / "drafts" / "d.txt")
    return folder


def _read(check, tools, path: Path, root: Path, **kw: Any) -> Decision:
    return check(tools["read_file"], {"path": str(path)}, allowed=[root], **kw)


def _summary(d: Decision) -> tuple[str, tuple[str, ...], str | None]:
    return d.action, d.scopes, d.grant


ASKS_FOR_TASK = ("ask", ("once", "task"))


def test_inside_the_allowed_folders_is_quiet(check, tools, root) -> None:
    assert _read(check, tools, _file(root / "a.txt"), root).action == "allow"


def test_the_first_outside_read_asks_and_a_task_answer_covers_the_folder(
    check, tools, root, outside
) -> None:
    first = _read(check, tools, outside / "a.txt", root)
    assert (first.action, first.scopes) == ASKS_FOR_TASK
    assert first.grant == f"read:{outside.resolve()}"
    assert str(outside.resolve()) in first.reason and "subfolders" in first.reason
    granted = Grants(task={str(first.grant)})
    for path in (outside / "b.txt", outside / "sub" / "c.txt"):
        assert _read(check, tools, path, root, grants=granted).action == "allow", path
    listing = check(tools["list_files"], {"path": str(outside)}, allowed=[root], grants=granted)
    assert listing.action == "allow"
    sibling = _read(check, tools, outside.parent / "drafts" / "d.txt", root, grants=granted)
    assert sibling.action == "ask"


def test_a_listing_or_a_search_covers_the_folder_itself(check, tools, root, outside) -> None:
    for name, key in (("list_files", "path"), ("search_files", "folder")):
        args = {key: str(outside), "query": "a"}
        decision = check(tools[name], args, allowed=[root])
        assert decision.grant == f"read:{outside.resolve()}"


@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("approval", ["default", "never"])
def test_auto_mode_and_never_ask_still_ask_about_outside_reads(
    check, tools, root, outside, mode, approval
) -> None:
    decision = _read(check, tools, outside / "a.txt", root, mode=mode,
                     tool_approvals={"read_file": approval})  # fmt: skip
    assert (decision.action, decision.scopes) == ASKS_FOR_TASK


def test_ask_first_still_asks_once_about_every_call(check, tools, root, outside) -> None:
    decision = _read(check, tools, outside / "a.txt", root,
                     grants=Grants(task={f"read:{outside.resolve()}"}),
                     tool_approvals={"read_file": "ask"})  # fmt: skip
    assert (decision.action, decision.scopes) == ("ask", ("once",))


def test_a_broad_folder_is_answered_per_call(
    check, tools, root, home, tmp_path, monkeypatch
) -> None:
    system = tmp_path / "system"
    (system / "inner").mkdir(parents=True)
    monkeypatch.setattr("spa_core.policy.paths.system_folders", lambda: [system])
    anchor = Path(tmp_path.anchor)
    for folder in (anchor, home, home.parent, system, system / "inner"):
        decision = _read(check, tools, folder / "note.txt", root)
        assert _summary(decision) == ("ask", ("once",), None), folder
    # A folder under home is an ordinary one.
    assert _read(check, tools, home / "stuff" / "note.txt", root).grant


def test_windows_and_program_folders_are_system_folders() -> None:
    from spa_core.policy.paths import is_broad_folder, system_folders

    for folder in system_folders():
        assert is_broad_folder(folder), folder


def test_a_typed_file_passes_and_its_neighbour_does_not(check, tools, root, outside) -> None:
    words = f"summarize {outside / 'a.txt'} please"
    assert _read(check, tools, outside / "a.txt", root, user_words=words).action == "allow"
    assert _read(check, tools, outside / "b.txt", root, user_words=words).action == "ask"
    listing = check(tools["list_files"], {"path": str(outside)}, allowed=[root], user_words=words)
    assert listing.action == "ask"  # the user gave the file, not its folder


@pytest.mark.parametrize(
    "words",
    [
        "what does a.txt in the reports folder say",
        "what does reports\\a.txt say",  # part of its path
        "read other/reports/a.txt, then copy it to D:\\kept",
    ],
)
def test_a_named_file_passes(check, tools, root, outside, words) -> None:
    assert _read(check, tools, outside / "a.txt", root, user_words=words).action == "allow"
    assert _read(check, tools, outside / "b.txt", root, user_words=words).action == "ask"


def test_a_typed_path_that_is_not_there_passes(check, tools, root, tmp_path) -> None:
    file = tmp_path / "nowhere" / "note.txt"
    assert _read(check, tools, file, root, user_words=f"read {file}").action == "allow"


def test_a_typed_file_at_a_drive_root_passes(check, tools, root, tmp_path) -> None:
    file = Path(tmp_path.anchor) / "spa-test-note.txt"
    assert _read(check, tools, file, root, user_words=f"read {file}").action == "allow"


def test_a_named_folder_covers_what_is_in_it(check, tools, root, outside) -> None:
    for words in (f"look through {outside}", f"look through {outside}\\ today",
                  "look through the reports folder in other"):  # fmt: skip
        for path in (outside / "a.txt", outside / "sub" / "c.txt"):
            decision = _read(check, tools, path, root, user_words=words)
            assert decision.action == "allow", (words, path)
    words = f"look through {outside}"
    sibling = _read(check, tools, outside.parent / "drafts" / "d.txt", root, user_words=words)
    assert sibling.action == "ask"


def test_a_typed_folder_does_not_cover_a_way_out_of_it(check, tools, root, outside) -> None:
    path = outside / ".." / "drafts" / "d.txt"
    assert _read(check, tools, path, root, user_words=f"look through {outside}").action == "ask"


@pytest.mark.parametrize(
    ("typed", "beside"),
    [
        ("work/notes/notes.txt", "work/notes/other.txt"),
        ("dev/app/__init__.py", "dev/app/settings.py"),
        ("dev/app-old/x.txt", "dev/app/x.txt"),
        ("dev/app.bak/x.txt", "dev/app/x.txt"),
        ("dev/app two/x.txt", "dev/app/x.txt"),
        ("dev/app, old/x.txt", "dev/app/x.txt"),
        ("dev/app two/", "dev/app/x.txt"),
        ("dev/app (copy).txt", "dev/app/x.txt"),
        ("dev/app.py", "dev/app/x.txt"),
        ("dev/my app/", "dev/app/x.txt"),
        ("dev/my.app/", "dev/app/x.txt"),
        ("dev/my app/x.txt", "dev/app/x.txt"),
    ],
)
def test_a_typed_path_opens_neither_its_folder_nor_a_neighbour(
    check, tools, root, tmp_path, typed, beside
) -> None:
    base = tmp_path / "elsewhere"
    given = base / typed
    if typed.endswith("/"):
        _file(given / "inside.txt")
        given_file = given / "inside.txt"
    else:
        given_file = _file(given)
    other = _file(base / beside)
    for words in (f"read {base / typed}", f"read {(base / typed).as_posix()} please"):
        assert _read(check, tools, given_file, root, user_words=words).action == "allow", words
        assert _read(check, tools, other, root, user_words=words).action == "ask", words


@pytest.mark.skipif(sys.platform != "win32", reason="a drive letter ends the path before it")
def test_a_folder_typed_beside_a_longer_name_still_passes(check, tools, root, tmp_path) -> None:
    base = tmp_path / "elsewhere" / "dev"
    app, old = _file(base / "app" / "x.txt"), _file(base / "app two" / "x.txt")
    words = f"compare {base / 'app'} with {base / 'app two'}"
    for path in (app, old):
        assert _read(check, tools, path, root, user_words=words).action == "allow", path


@pytest.mark.parametrize(
    ("folder", "inside"),
    [
        (".codex", "auth.json"),
        (".claude", ".credentials.json"),
        ("GitHub CLI", "hosts.yml"),
        ("project", ".codex/auth.json"),
        ("project", "keys/id_ecdsa"),
    ],
)
def test_a_folder_holding_a_credential_file_is_not_moved(every, root, folder, inside) -> None:
    """Moving it would change the path the file is known by."""
    _file(root / folder / inside)
    move = {"source": str(root / folder), "destination": str(root / "stuff")}
    with pytest.raises(ToolFailed) as failed:
        prepare_checked(every["move_file"], move)
    assert Path(inside).name not in str(failed.value)


def test_a_folder_without_one_is_still_moved(every, root) -> None:
    _file(root / "project" / "sub" / "a.txt")
    _file(root / "project" / ".env")  # known by its own name, so it still asks afterwards
    move = {"source": str(root / "project"), "destination": str(root / "stuff")}
    every["move_file"].run(prepare_checked(every["move_file"], move))
    assert (root / "stuff" / "sub" / "a.txt").is_file()


def test_naming_a_broad_folder_does_not_open_all_of_it(check, tools, root, home) -> None:
    words = f"what is in {home}"
    assert check(tools["list_files"], {"path": str(home)}, allowed=[root], user_words=words
                 ).action == "allow"  # fmt: skip
    assert _read(check, tools, home / "stuff" / "note.txt", root, user_words=words).action == "ask"


def test_an_attached_file_or_folder_passes(check, tools, root, outside) -> None:
    file = (outside / "a.txt",)
    assert _read(check, tools, outside / "a.txt", root, attached=file).action == "allow"
    assert _read(check, tools, outside / "b.txt", root, attached=file).action == "ask"
    for path in (outside / "a.txt", outside / "sub" / "c.txt"):
        assert _read(check, tools, path, root, attached=(outside,)).action == "allow", path
    leaving = outside / ".." / "drafts" / "d.txt"
    assert _read(check, tools, leaving, root, attached=(outside,)).action == "ask"


def test_a_refused_file_in_a_granted_folder_stays_refused(check, tools, root, outside) -> None:
    secret = _file(outside / "id_rsa")
    granted = Grants(task={f"read:{outside.resolve()}"})
    decision = _read(check, tools, secret, root, grants=granted, user_words=f"read {secret}")
    assert decision.action == "deny"


def test_a_link_in_a_granted_folder_does_not_widen_it(check, tools, root, outside) -> None:
    _link_dir(outside.parent / "drafts", outside / "shortcut")
    granted = Grants(task={f"read:{outside.resolve()}"})
    path = outside / "shortcut" / "d.txt"
    assert _read(check, tools, path, root, grants=granted).action == "ask"


def test_several_outside_folders_ask_once(check, every, root, outside) -> None:
    args = {"paths": [str(outside), str(outside.parent / "drafts")],
            "destination": str(root / "a.zip")}  # fmt: skip
    decision = _decided(check, every["zip_files"], args, allowed=[root])
    assert _summary(decision) == ("ask", ("once",), None)
    assert str(outside.resolve()) in decision.reason and "1 more folder" in decision.reason


def test_one_outside_folder_with_subfolders_is_one_folder(check, every, root, outside) -> None:
    args = {"paths": [str(outside)], "destination": str(root / "a.zip")}
    decision = _decided(check, every["zip_files"], args, allowed=[root])
    assert decision.grant == f"read:{outside.resolve()}"


def test_a_granted_folder_does_not_allow_what_asks_later(check, every, root, outside) -> None:
    granted = Grants(task={f"read:{outside.resolve()}"})
    args = {"n": 1, "path": str(outside / "a.txt")}
    decision = check(every["browser_upload"], args, allowed=[root], grants=granted, tainted=True,
                     mode="auto")  # fmt: skip
    assert decision.action == "ask" and decision.rule == "ask_tainted_uploads"


def test_an_outside_read_card_says_the_stronger_thing_too(check, every, root, outside) -> None:
    args = {"n": 1, "path": str(outside / "a.txt")}
    upload = check(every["browser_upload"], args, allowed=[root], tainted=True)
    assert (upload.scopes, upload.grant) == (("once",), None)
    assert "uploads" in upload.reason and "allowed folders" in upload.reason
    _file(root / "a.txt", "old")
    copy = {"source": str(outside / "a.txt"), "destination": str(root / "a.txt")}
    replaced = _decided(check, every["copy_file"], copy, allowed=[root],
                        tool_approvals={"copy_file": "never"})  # fmt: skip
    assert _summary(replaced) == ("ask", ("once",), None)
    assert "allowed folders" in replaced.reason and "Recycle Bin" in replaced.reason


def test_what_the_tool_refuses_itself_does_not_ask(check, tools, root) -> None:
    assert check(tools["read_file"], {"path": "notes.txt"}, allowed=[root]).action == "allow"
    args = {"query": "a", "folder": ""}
    assert check(tools["search_files"], args, allowed=[root]).action == "allow"


# ---- what a connected server is sent ---------------------------------------------------------
def _server_tool(**kw: Any) -> Tool:
    spec = ToolSpec("mail__send", "", {"type": "object", "properties": {}})
    return Tool(spec=spec, risk="sensitive", run=lambda a: "", server_identity="abc",
                data_egress="sends email", **kw)  # fmt: skip


def test_an_underscore_argument_of_a_server_is_checked_for_addresses(check) -> None:
    decision = check(_server_tool(), {"_to": "alex@example.org"}, mode="auto")
    assert decision.rule == "ask_unseen_address"


def test_an_underscore_argument_of_a_server_is_checked_for_own_data(check) -> None:
    decision = check(_server_tool(), {"_note": "Alex Doe lives at Elm Row"}, tainted=True,
                     mode="auto", profile_values=("Alex Doe",))  # fmt: skip
    assert decision.rule == "ask_tainted_private_egress"
