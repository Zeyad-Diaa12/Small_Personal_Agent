"""Manual and Auto approvals (ADR-0027), and SPA's own data folder (protected in both)."""

from __future__ import annotations

from pathlib import Path

from spa_core.policy import Grants, decide
from spa_core.policy.paths import off_limits_folders
from spa_core.tools.base import Tool
from spa_model import ToolSpec


def _external(risk: str = "unknown", source: str = "notes") -> Tool:
    spec = ToolSpec(f"{source}__do", "", {"type": "object", "properties": {}})
    return Tool(spec=spec, risk=risk, run=lambda a: "", source=source, untrusted=True)


def test_auto_runs_what_manual_asks_for(tools, check, tmp_path: Path) -> None:
    target = str(tmp_path / "elsewhere" / "old.txt")
    for name, args in [
        ("write_file", {"path": target, "content": "x"}),
        ("fetch_url", {"url": "https://example.com"}),
        ("clipboard_read", {}),
    ]:
        said = {"user_words": "write old.txt in elsewhere"}
        assert check(tools[name], args, allowed=[tmp_path / "ok"], **said).action == "ask", name
        d = check(tools[name], args, allowed=[tmp_path / "ok"], mode="auto", **said)
        assert (d.action, d.reason) == ("allow", "auto mode"), name


def test_auto_still_asks_for_code_and_money(tools, check, tmp_path: Path) -> None:
    d = check(tools["run_command"], {"command": "dir"}, allowed=[tmp_path], mode="auto")
    assert (d.action, d.scopes) == ("ask", ("once",))
    for name in ("setup.exe", "run.ps1", "setup.exe.", "macro.xlsm"):
        args = {"path": str(tmp_path / name)}
        d = check(tools["open_path"], args, allowed=[tmp_path], mode="auto")
        assert (d.action, d.scopes) == ("ask", ("once",)), name
    deck = {"path": str(tmp_path / "rec_sys.pptx")}
    assert check(tools["open_path"], deck, allowed=[tmp_path], mode="auto").action == "allow"
    pay = Tool(
        spec=ToolSpec("pay", "", {}), risk="sensitive", run=lambda a: "", side_effects=("money",)
    )
    assert check(pay, {}, mode="auto").action == "ask"


def test_auto_never_lifts_a_deny(tools, check, tmp_path: Path) -> None:
    d = check(tools["write_file"], {"path": "/sys-protected/x", "content": ""}, mode="auto")
    assert d.action == "deny"
    d = check(tools["read_file"], {"path": str(Path.home() / ".ssh" / "id_rsa")}, mode="auto")
    assert d.action == "deny"


def _sender(name: str = "page__type", *, to: str | None = "site:google.com", **kw) -> Tool:
    """A tool that types text somewhere that can send it (a web page, a chat app)."""
    spec = ToolSpec(name, "", {"type": "object", "properties": {}})
    return Tool(
        spec=spec, risk="sensitive", run=lambda a: "", sends=lambda a: True,
        sends_to=lambda a: to, typed=lambda a: a.get("text"), **kw,
    )  # fmt: skip


def test_deleting_asks_in_auto_mode(tools, check, tmp_path: Path) -> None:
    target = {"path": str(tmp_path / "ok" / "a.txt")}
    d = check(tools["delete_file"], target, allowed=[tmp_path / "ok"], mode="auto")
    assert (d.action, d.scopes) == ("ask", ("once",))
    assert "deleting" in d.reason


def test_after_outside_text_memory_changes_and_always_ask_tools_still_ask(check, tools) -> None:
    assert check(tools["remember"], {"text": "x"}, mode="auto", tainted=True).action == "ask"


def test_writing_outside_allowed_folders_after_outside_text_no_longer_asks_in_auto(
    tools, check, tmp_path: Path
) -> None:
    away = {"path": str(tmp_path / "elsewhere" / "a.txt"), "content": "x"}
    d = check(
        tools["write_file"], away, allowed=[tmp_path / "ok"], mode="auto", tainted=True,
        user_words="write a.txt in elsewhere",
    )  # fmt: skip
    assert d.action == "allow"


def test_after_outside_text_sending_without_the_users_data_runs(tools, check) -> None:
    d = check(tools["fetch_url"], {"url": "https://example.org/?q=x"}, mode="auto", tainted=True)
    assert d.action == "allow"
    assert check(_sender(), {"text": "hello"}, mode="auto", tainted=True).action == "allow"


def test_after_outside_text_and_private_data_sending_asks_once_or_for_the_site(check) -> None:
    d = check(_sender(), {"text": "notes"}, mode="auto", tainted=True, private=True)
    assert d.action == "ask" and d.scopes == ("once", "task")
    assert d.grant == "site:google.com" and "your own data" in d.reason


def test_a_site_grant_covers_the_rest_of_the_task(check) -> None:
    grants = Grants(task={"site:google.com"})
    d = check(_sender(), {"text": "x"}, grants=grants, mode="auto", tainted=True, private=True)
    assert d.action == "allow"
    other = _sender(to="site:example.org")
    assert check(other, {"text": "x"}, grants=grants, tainted=True, private=True).action == "ask"


def test_an_app_grant_keeps_its_typing_key(check) -> None:
    d = check(_sender(to="slack"), {"text": "x"}, mode="auto", tainted=True, private=True)
    assert d.grant == "typing:slack"


def test_an_about_you_value_in_the_arguments_asks_without_a_private_read(check) -> None:
    args = {"text": "I live in alexandria"}
    values = ("Alexandria", "Zed")
    d = check(_sender(), args, mode="auto", tainted=True, profile_values=values)
    assert d.action == "ask"
    assert (
        check(_sender(), {"text": "hi"}, mode="auto", tainted=True, profile_values=values).action
        == "allow"
    )


def test_the_users_own_words_never_ask(check) -> None:
    words = "Reply to Sam: see you at 6"
    d = check(
        _sender(), {"text": "see you at 6"}, mode="auto", tainted=True, private=True,
        user_words=words,
    )  # fmt: skip
    assert d.action == "allow"
    d = check(
        _sender(), {"text": "see you at 6 and here are my notes"}, mode="auto", tainted=True,
        private=True, user_words=words,
    )  # fmt: skip
    assert d.action == "ask"


def test_the_users_own_words_dont_cover_other_text_in_the_call(check) -> None:
    words = "Reply to Sam: see you at 6"
    args = {"text": "see you at 6", "subject": "my notes: bank is at 12 Main St"}
    d = check(_sender(), args, mode="auto", tainted=True, private=True, user_words=words)
    assert d.action == "ask"


def test_the_users_own_words_dont_cover_nested_text(check) -> None:
    words = "Reply to Sam: see you at 6"
    args = {"text": "see you at 6", "steps": [{"tool": "type_text", "text": "my notes"}]}
    d = check(_sender(), args, mode="auto", tainted=True, private=True, user_words=words)
    assert d.action == "ask"
    ok = {"text": "see you at 6", "n": 4, "submit": True}
    d = check(_sender(), ok, mode="auto", tainted=True, private=True, user_words=words)
    assert d.action == "allow"


def test_an_upload_always_asks_after_outside_text(check) -> None:
    up = _sender("page__upload", to=None, uploads=lambda a: True)
    d = check(up, {"path": "C:/x.txt"}, mode="auto", tainted=True)
    assert (d.action, d.scopes) == ("ask", ("once",))
    assert check(up, {"path": "C:/x.txt"}, mode="auto").action == "allow"


def test_manual_mode_uses_the_narrowed_sending_rule_too(tools, check) -> None:
    always = Grants(always={"web_search"})
    assert check(tools["web_search"], {"query": "x"}, grants=always, tainted=True).action == "allow"
    d = check(tools["web_search"], {"query": "x"}, grants=always, tainted=True, private=True)
    assert d.action == "ask"


def test_starting_an_app_after_the_user_named_a_browser_is_steered_to_open_url(
    tools, check
) -> None:
    """Asked to play a song on YouTube Music in Brave, Qwen 3.5 2B started a YouTube Music
    app (routing check, 2026-12-05). The model is told once to open the site in Brave."""
    words = {"user_words": "play bohemian rhapsody on youtube music in brave"}
    d = check(tools["launch_app"], {"name": "YouTube Music"}, **words)
    assert d.clarify and "open_url" in d.clarify and "'Brave'" in d.clarify
    assert d.clarify_key == "launch:youtube music"
    # Starting the browser itself, or an app with no browser named, is not steered.
    assert check(tools["launch_app"], {"name": "Brave"}, **words).clarify is None
    spotify = check(tools["launch_app"], {"name": "Spotify"}, user_words="open spotify")
    assert spotify.clarify is None


def test_starting_an_app_when_the_user_asked_for_a_website_is_steered_to_open_url(
    tools, check
) -> None:
    """Any site, not one example: a web address or the word "website" means open_url, even
    with no browser named (2026-12-05)."""
    for words, app in (
        ("open github.com and show my repos", "GitHub Desktop"),
        ("go to the netflix website", "Netflix"),
        ("check my orders on the amazon site", "Amazon"),
        ("open https://web.whatsapp.com", "WhatsApp"),
    ):
        d = check(tools["launch_app"], {"name": app}, user_words=words)
        assert d.clarify and "open_url" in d.clarify, words
        assert "Brave" not in d.clarify
    # Starting a browser for a site is fine: its result names open_url.
    assert (
        check(tools["launch_app"], {"name": "Brave"}, user_words="open github.com").clarify is None
    )
    # Apps the user asked for by name are not steered.
    for words in ("open word and write a letter", "start the calculator", "open settings"):
        assert (
            check(tools["launch_app"], {"name": words.split()[1]}, user_words=words).clarify is None
        )


def test_an_app_the_user_did_not_name_becomes_a_question(tools, check) -> None:
    """ "play some music" started Spotify, picked by the model (reported 2026-12-06): an app the
    user did not name asks them which one first. Once: the same call again goes ahead."""
    launch = tools["launch_app"]
    for words, app in (("play some music", "Spotify"), ("take a note", "Notepad")):
        d = check(launch, {"name": app}, user_words=words)
        assert d.clarify and "did not name" in d.clarify and "Ask" in d.clarify, words
        assert d.clarify_key == f"launch:{app.lower()}"
    # Named in their words, in any case or as part of a longer name: no question.
    for words, app in (
        ("play some music on Spotify", "Spotify"),
        ("open word", "Microsoft Word"),
        ("start the calculator", "Calculator"),
        ("open notepad.exe", "notepad.exe"),
    ):
        assert check(launch, {"name": app}, user_words=words).clarify is None, words


def test_starting_an_app_asks_why_in_plain_words(tools, check) -> None:
    """The card said only "Sensitive action." (2026-12-06)."""
    assert check(tools["launch_app"], {"name": "Spotify"}, user_words="open spotify").reason == (
        "it starts a program on this computer"
    )


def test_a_search_or_fetch_can_be_allowed_for_its_site_for_the_task(tools, check) -> None:
    """Each new query used to ask again with only "Allow once" (reported 2026-12-05): the web
    tools now name the site they send to, so one "this task" grant covers the rest."""
    both = {"mode": "auto", "tainted": True, "private": True}
    search, fetch = tools["web_search"], tools["fetch_url"]
    d = check(search, {"query": "iPhone 17 Pro Max Egypt price 2026"}, **both)
    assert (d.action, d.scopes, d.grant) == ("ask", ("once", "task"), "site:duckduckgo.com")
    grants = Grants(task={"site:duckduckgo.com"})
    assert check(search, {"query": "another query"}, grants=grants, **both).action == "allow"
    d = check(fetch, {"url": "https://shop.example.org/p?id=1"}, grants=grants, **both)
    assert (d.action, d.grant) == ("ask", "site:shop.example.org")


def test_a_new_file_the_user_did_not_name_asks_first(tools, check, tmp_path: Path) -> None:
    """SPA made a .txt file with a name and a folder it chose itself (reported 2026-12-05).
    A new file or folder asks unless the user gave its name and its folder."""
    desk = tmp_path / "Desktop"
    desk.mkdir()
    write = tools["write_file"]
    args = {"path": str(desk / "shopping_list.txt"), "content": "milk"}
    vague = "make a txt file with my shopping list"
    for mode in ("auto", "manual"):
        d = check(write, args, allowed=[str(tmp_path)], mode=mode, user_words=vague)
        assert (d.action, d.scopes) == ("ask", ("once",))
        assert "shopping_list.txt" in d.reason and "Desktop" in d.reason
    named = "save my list as shopping_list.txt on the desktop"
    assert check(write, args, mode="auto", user_words=named).action == "allow"
    spaced = "call it Shopping List.txt and put it on my Desktop"
    assert check(write, args, mode="auto", user_words=spaced).action == "allow"
    # The name alone leaves the folder to SPA, and the reverse.
    assert check(write, args, mode="auto", user_words="call it shopping_list.txt").action == "ask"
    assert check(write, args, mode="auto", user_words="put a list on my desktop").action == "ask"
    folder = {"path": str(desk / "Trips")}
    assert check(
        tools["create_folder"], folder, mode="auto", user_words="make a folder"
    ).action == ("ask")
    # Changing a file that is there already is not naming a new one.
    (desk / "shopping_list.txt").write_text("eggs")
    assert check(
        tools["append_to_file"], {"path": args["path"], "text": "x"}, mode="auto"
    ).action == ("allow")


def test_writing_where_files_run_by_themselves_always_asks(tools, check, tmp_path: Path) -> None:
    startup = tmp_path / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/run.bat"
    for target in (
        startup,
        tmp_path / "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1",
        tmp_path / ".bashrc",
        tmp_path / "repo/.git/hooks/pre-commit",
        tmp_path / ".config/autostart/x.desktop",
    ):
        for mode in ("manual", "auto"):
            d = check(
                tools["write_file"], {"path": str(target), "content": "x"},
                allowed=[tmp_path], mode=mode,
            )  # fmt: skip
            assert (d.action, d.scopes) == ("ask", ("once",)), (target, mode)
    move = {"source": str(tmp_path / "a.bat"), "destination": str(startup)}
    assert check(tools["move_file"], move, allowed=[tmp_path], mode="auto").action == "ask"


def test_auto_runs_unknown_mcp_tools_only_from_trusted_servers(check) -> None:
    assert check(_external(), {}, mode="auto").action == "ask"
    d = check(_external(), {}, mode="auto", trusted_sources=frozenset({"notes"}))
    assert d.action == "allow"
    assert check(_external("reversible"), {}, mode="auto").action == "allow"


def test_spa_data_folder_is_protected_from_every_writing_tool(
    tools, tmp_path: Path, monkeypatch
) -> None:
    data = tmp_path / "spa-data"
    monkeypatch.setenv("SPA_DATA_DIR", str(data))
    forbidden = off_limits_folders()
    assert data in forbidden
    inside = str(data / "config.json")
    writers = [t for t in tools.values() if t.writes({k: inside for k in _props(t)})]
    assert {"write_file", "delete_file", "move_file", "copy_file", "zip_files", "unzip"} <= {
        t.name for t in writers
    }
    for t in writers:
        args = {k: inside for k in _props(t)}
        for mode in ("manual", "auto"):
            d = decide(
                t, args, allowed_folders=[str(data)], overrides={}, grants=Grants(),
                forbidden=forbidden, mode=mode,
            )  # fmt: skip
            assert d.action == "deny", (t.name, mode)


def _props(t: Tool) -> list[str]:
    props = t.spec.input_schema.get("properties", {})
    return [k for k, v in props.items() if v.get("type") == "string"]


def test_spa_own_data_cannot_be_read_by_any_tool(tools, tmp_path: Path, check) -> None:
    """Settings (MCP keys), chats and memory never reach the model, in either mode."""
    own = tmp_path / "SPA"
    (own / "config.json").parent.mkdir()
    (own / "config.json").write_text("{}")
    for mode in ("manual", "auto"):
        d = check(tools["read_file"], {"path": str(own / "config.json")}, mode=mode, own_data=own)
        assert d.action == "deny" and "SPA's own" in d.reason


def test_always_allow_counts_only_where_it_may_be_offered(tools, check) -> None:
    from spa_core.policy import Grants
    from spa_core.tools.base import Tool
    from spa_model import ToolSpec

    spec = ToolSpec("computer__click", "Click.", {"type": "object", "properties": {}})
    click = Tool(spec=spec, risk="sensitive", run=lambda a: "", side_effects=("computer",))
    hand_edited = Grants(always={"computer__click", "web_search"})
    assert check(click, {}, grants=hand_edited).action == "ask"
    assert check(tools["web_search"], {"query": "x"}, grants=hand_edited).action == "allow"
    assert check(click, {}, grants=Grants(task={"computer__click"})).action == "allow"


def test_after_outside_text_sending_data_off_the_computer_asks(tools, check) -> None:
    """A page could hide an instruction to put the user's data it saw into a web address.
    This asks once the chat read both outside text and the user's own data (ADR-0041)."""
    fetch, search = tools["fetch_url"], tools["web_search"]
    both = {"tainted": True, "private": True}
    assert check(fetch, {"url": "https://example.org"}, mode="auto").action == "allow"
    d = check(fetch, {"url": "https://example.org/?q=secret"}, mode="auto", **both)
    assert d.action == "ask" and "your own data" in d.reason
    # Manual mode too, even with "always" granted for the tool.
    always = Grants(always={"web_search"})
    assert check(search, {"query": "x"}, grants=always).action == "allow"
    assert check(search, {"query": "x"}, grants=always, **both).action == "ask"
    # An MCP server's tools send their arguments to it: trusted or not, they ask then too.
    trusted = frozenset({"notes"})
    from dataclasses import replace

    ext = replace(_external(risk="reversible"), data_egress="arguments go to the server")
    assert check(ext, {}, mode="auto", trusted_sources=trusted).action == "allow"
    assert check(ext, {}, mode="auto", trusted_sources=trusted, **both).action == "ask"
    # Things that stay on the computer are unaffected.
    assert check(tools["get_time"], {}, mode="auto", **both).action == "allow"
