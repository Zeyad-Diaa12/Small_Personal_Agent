"""One task that fills in the user's details (ADR-0077): the companion's card gets the values,
and nothing else that SPA keeps, sends or logs does."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent import controller
from spa_core.agent.chats import ChatSession
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.storage import ChatStore
from spa_core.storage.web_profile import Cipher, WebProfileStore
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin.browser.profile import NAME, Plan, profile_tool
from spa_model import ModelResponse, ScriptedBackend, ToolCall

VALUES = {
    "full_name": "Zebedee Quillfeather",
    "email": "zeb.quill@example.org",
    "phone": "+1 202 555 0143",
}
ANSWER = "Extra-petite-tall"
SECRET = (*VALUES.values(), ANSWER, "Zebedee", "Quillfeather", "2025550143")
COMMON = {"untrusted": True, "group": "browser", "companion_state": "browsing"}


def say(text: str, *calls: ToolCall) -> ModelResponse:
    return ModelResponse(text, calls)


def call(name: str, call_id: str = "1", /, **arguments: Any) -> ToolCall:
    return ToolCall(name, arguments, call_id)


def _page(url: str, *names: str) -> PageView:
    fields = [
        Element(n, "textbox", name, "", "", "", token=f"e:{n}", input_type="text")
        for n, name in enumerate(names, 1)
    ]
    return PageView("e", url, "Join", fields, "")


class Desk:
    """An agent with a real chat store behind it and scripted replies."""

    def __init__(self, harness: Any, tmp_path: Path) -> None:
        self.h = harness([])
        self.agent, self.settings = self.h.agent, self.h.settings
        self.settings.allowed_folders = []
        self.path = tmp_path / "chats.db"
        self.chats = ChatSession(
            ChatStore(self.path),
            emit=lambda method, params: None,
            load_history=self.agent.load_history,
            busy=lambda: self.agent.busy,
        )
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.on: dict[str, Callable[[dict[str, Any]], object]] = {}
        self.runs: list[Any] = []
        self.requests: list[Any] = []
        self.actions: list[tuple[str, str]] = []
        self.agent._emit = self._event
        self.agent._on_history = self.chats.save_history
        self.agent._keep_action = self._keep
        self.agent._on_task_finished = self.runs.append

    def _keep(self, task: str, action: Any) -> None:
        self.actions.append((action.tool, action.target))
        self.chats.keep_action(task, action)

    def _event(self, method: str, params: dict[str, Any]) -> None:
        self.events.append((method, params))
        self.chats.record(method, params)
        if act := self.on.get(method):
            act(params)

    def replies(self, *replies: Any) -> None:
        left = list(replies)

        def answer(messages: Any, tools: Any) -> Any:
            self.requests.append((list(messages), [t.description for t in tools]))
            reply = left.pop(0)
            return reply() if callable(reply) else reply

        model = ScriptedBackend(answer)
        self.agent._backend = lambda: model

    def run(self, text: str) -> None:
        self.agent.submit(text)
        self.agent._thread.join(8)
        assert not self.agent._thread.is_alive(), "the task did not end"


class Site:
    """The profile, a page that was read, and what was typed into it."""

    def __init__(self, desk: Desk, tmp_path: Path) -> None:
        self.desk = desk
        self.store = WebProfileStore(
            tmp_path / "web_profile.bin",
            Cipher(lambda d: bytes(b ^ 7 for b in d), lambda d: bytes(b ^ 7 for b in d)),
        )
        self.store.save(VALUES, {"Shirt size": ANSWER})
        self.page = _page("https://example.org/join", "Name", "Email", "Phone")
        self.filled: list[Plan] = []
        self.fails = ""
        self.cards: list[dict[str, Any]] = []
        self.answer: Any = "approve"
        desk.agent._tools = lambda: profile_tool(self.store, lambda: self.page, self._fill, COMMON)
        desk.on["approval.requested"] = self._card

    def _fill(self, plan: Plan) -> str:
        self.filled.append(plan)
        if self.fails:
            raise ToolFailed(self.fails)
        return "Filled in: " + ", ".join(s.detail for s in plan.fill)

    def _card(self, card: dict[str, Any]) -> None:
        self.cards.append(json.loads(json.dumps(card)))
        if self.answer == "stop":
            self.desk.agent.cancel()
        elif callable(self.answer):
            self.answer(card)
        else:
            self.desk.agent.respond(card["approval_id"], self.answer, card["scopes"][0])


@pytest.fixture
def site(harness: Any, tmp_path: Path) -> Site:
    return Site(Desk(harness, tmp_path), tmp_path)


def everything_kept(site: Site, tmp_path: Path, logs: str) -> dict[str, str]:
    """All SPA wrote or sent anywhere in this test, but not the open card itself."""
    out = {str(p.relative_to(tmp_path)): p.read_bytes().decode("utf-8", "replace")
           for p in tmp_path.rglob("*") if p.is_file()}  # fmt: skip
    out["events"] = repr([(m, p) for m, p in site.desk.events if m != "approval.requested"])
    out["messages"] = repr(site.desk.requests)
    out["runs"] = repr([vars(r) for r in site.desk.runs])
    out["snapshot"] = repr(site.desk.agent.snapshot())
    out["logging"] = logs
    return out


@pytest.mark.parametrize("how", ["approve", "reject", "stop", "fails"])
def test_only_the_card_gets_the_values(site: Site, tmp_path: Path, caplog: Any, how: str) -> None:
    caplog.set_level(logging.DEBUG)
    desk = site.desk
    desk.settings.approval_mode = "auto"
    if how == "fails":
        site.fails = "Error: the page did not take it."
    else:
        site.answer = how
    desk.replies(say("", call(NAME)), say("", call(NAME, "2", only=["Shirt size"])), say("Done."))
    site.page = _page("https://example.org/join", "Name", "Email", "Phone", "Shirt size")
    desk.run("Join the club for me")

    shown = {v["detail"]: v["value"] for v in site.cards[0]["values"]}
    assert shown == VALUES, "the user sees every value"
    if how in ("approve", "fails"):
        assert site.cards[1]["values"][0]["value"] == ANSWER and len(site.filled) == 2
    else:
        assert not site.filled
    kept = everything_kept(site, tmp_path, caplog.text)
    assert {"chats.db", "events", "messages"} <= set(kept)
    assert "m.db" in kept and any(k.endswith("audit.jsonl") for k in kept)
    found = [(where, value) for where, text in kept.items() for value in SECRET if value in text]
    assert not found
    for card in site.cards:  # nor in the parts of the card that are bound, logged or kept
        assert not any(v in repr({**card, "values": None}) for v in SECRET)


def test_the_log_has_the_address_and_the_names_but_no_text_of_the_page(site: Site) -> None:
    site.page = _page("https://example.org/join", "Your e-mail (optional)")
    site.desk.replies(say("", call(NAME)), say("Done."))
    site.desk.run("Join")
    [entry] = [e for e in site.desk.h.audit.tail() if e["kind"] == "approval"]
    assert entry["arguments"] == {
        "address": "https://example.org:443", "details": ["email"], "fields": 1,
    }  # fmt: skip
    assert "optional" not in repr(site.desk.h.audit.tail())
    assert (NAME, "example.org") in site.desk.actions


def test_one_question_for_a_form_of_two_pages(site: Site) -> None:
    def next_page(only: str) -> Any:
        def reply() -> Any:
            site.page = _page("https://example.org/join/2", "Email", "Phone")
            return say("", call(NAME, "2", only=[only]))

        return reply

    site.desk.replies(
        say("", call(NAME, only=["email"])), next_page("email"), next_page("phone"), say("Ok")
    )
    site.desk.run("Join")
    assert [[v["detail"] for v in card["values"]] for card in site.cards] == [["email"], ["phone"]]
    assert [[s.detail for s in plan.fill] for plan in site.filled] == [
        ["email"],
        ["email"],
        ["phone"],
    ]


def test_another_port_is_another_question(site: Site) -> None:
    def moved() -> Any:
        site.page = _page("https://example.org:8443/join", "Email")
        return say("", call(NAME, "2", only=["email"]))

    site.desk.replies(say("", call(NAME, only=["email"])), moved, say("Ok"))
    site.desk.run("Join")
    assert [card["arguments"]["address"] for card in site.cards] == [
        "https://example.org:443",
        "https://example.org:8443",
    ]


def test_the_yes_ends_with_the_task_and_never_covers_the_tool(site: Site) -> None:
    site.desk.settings.tool_approvals = {NAME: "never"}
    site.desk.settings.always_allow = [NAME]
    for _ in range(2):
        site.desk.replies(say("", call(NAME)), say("Done."))
        site.desk.run("Join")
    assert len(site.cards) == 2
    grants = site.desk.runs[0].grants
    assert len(grants) == 3 and all(
        g.startswith("profile:https://example.org:443|") for g in grants
    )


def test_a_profile_edited_before_the_card_opens_is_not_shown(site: Site, monkeypatch: Any) -> None:
    show = controller._values_to_show

    def edited(*args: Any) -> Any:
        site.store.save({**VALUES, "city": "Oslo"}, {})
        return show(*args)

    monkeypatch.setattr(controller, "_values_to_show", edited)
    site.desk.replies(say("", call(NAME)), say("Done."))
    site.desk.run("Join")
    assert not site.cards and not site.filled
    assert "changed their profile" in repr(site.desk.requests[-1])


def test_an_answered_card_forgets_the_values(site: Site) -> None:
    pending: list[Any] = []
    broker = site.desk.agent._approvals
    keep = broker.open

    def noting(*args: Any, **kw: Any) -> Any:
        pending.append(keep(*args, **kw))
        return pending[-1]

    broker.open = noting  # type: ignore[method-assign]
    site.desk.replies(say("", call(NAME)), say("Done."))
    site.desk.run("Join")
    assert pending[0].values == () and not any(v in repr(pending[0]) for v in SECRET)


def test_an_open_card_is_shown_again_to_a_companion_that_reconnects(site: Site) -> None:
    seen: list[Any] = []

    def look(card: dict[str, Any]) -> None:
        import threading

        def later() -> None:
            seen.extend(site.desk.agent.snapshot()["pending_approvals"])
            site.desk.agent.respond(card["approval_id"], "reject")

        threading.Timer(0.1, later).start()

    site.answer = look
    site.desk.replies(say("", call(NAME)), say("Done."))
    site.desk.run("Join")
    assert [v["value"] for v in seen[0]["values"]] == list(VALUES.values())


ECHO = (
    "<!doctype html><title>Join</title><form action='/next'>"
    "<label>Name <input id=a name=who></label><label>Email <input id=b name=mail></label>"
    "<label>Phone <input id=c name=tel type=tel></label><p id=said></p><button>Go</button></form>"
    "<script>addEventListener('input', () => { const all = a.value + ' ' + b.value + ' ' + c.value;"
    "said.textContent = all; document.title = all; history.replaceState(0, '', '?w=' + all); });"
    "</script>"
)
BACK = (
    "<!doctype html><title>Next</title><p id=p></p><label>City <input id=x></label>"
    "<button onclick=\"alert('Bye ' + p.textContent)\">Leave</button><script>"
    "p.textContent = document.title = decodeURIComponent(location.search)</script>"
)


@pytest.mark.browser
def test_a_whole_task_in_a_real_browser_keeps_no_value(
    site: Site, tmp_path: Path, tmp_path_factory: Any, caplog: Any
) -> None:
    """Open, fill in, send, and everything that can go wrong on the way: what the pages say back
    is in nothing SPA keeps, sends to the model or logs."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from spa_core.integrations.browser.session import BrowserSession
    from spa_core.integrations.browser.veil import Veil
    from spa_core.tools.builtin.browser import browser_tools_now

    class Pages(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            data = (BACK if self.path.startswith("/next") else ECHO).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            return

    caplog.set_level(logging.DEBUG)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/join"
    # The browser's own files are not SPA's: a form's address is in its history (ADR-0040).
    session = BrowserSession(tmp_path_factory.mktemp("own") / "profile", headless=True)
    audit = site.desk.h.audit
    tools = browser_tools_now(
        session, list, list, site.store, veil=Veil(site.store.get),
        on_fill=lambda entry: audit.write("profile_filled", **entry),
        on_download=lambda entry: audit.write("browser_download", **entry),
    )  # fmt: skip
    site.desk.agent._tools = tools

    def last_number(label: str) -> int:
        import re

        text = repr(site.desk.requests[-1][0])
        return int(re.findall(rf'\[(\d+)\] \w+ "{label}"', text)[-1])

    site.desk.replies(
        say("", call("browser_open", "1", url=url)),
        say("", call(NAME, "2")),
        say("", call("browser_type", "3", n=99, text="x")),
        say("", call("browser_fill", "4", fields={"Name": "Sam", "Nothing": "x"})),
        say("", call(NAME, "5", only=["full_name"])),
        lambda: say("", call("browser_click", "6", n=last_number("Go"))),
        lambda: say("", call("browser_click", "7", n=last_number("Leave"))),
        say("", call("browser_tabs", "8", action="list")),
        say("Done."),
    )
    try:
        site.desk.agent.submit("Join the club for me")
        site.desk.agent._thread.join(60)
        assert not site.desk.agent._thread.is_alive()
        there = session.call(lambda ctx: session.page().evaluate("p.textContent"))
    finally:
        session.close()
        server.shutdown()
        server.server_close()
    assert VALUES["email"] in there and VALUES["full_name"].split()[0] in there
    said = repr(site.desk.requests[-1])
    assert "(your email)" in said and "(your full name)" in said and "Bye" in said
    filled = [e for e in audit.tail() if e["kind"] == "profile_filled"]
    assert [e["filled"] for e in filled] == [3, 1] and filled[0]["end"] == "done"
    kept = everything_kept(site, tmp_path, caplog.text)
    found = [(where, value) for where, text in kept.items() for value in SECRET if value in text]
    assert not found
