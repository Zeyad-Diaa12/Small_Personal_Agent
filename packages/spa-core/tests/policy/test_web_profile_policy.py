"""The question before SPA gives the user's details to a website (ADR-0077): no way around it."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.policy import Grants, always_asks, may_always_allow
from spa_core.storage.web_profile import Cipher, WebProfileStore
from spa_core.tools.base import Tool, ToolFailed
from spa_core.tools.builtin.browser.profile import NAME, profile_tool

VALUES = ("Alex Doe", "alex.doe@example.org", "Medium")


def _page(url: str = "https://example.org/join", *names: str) -> PageView:
    fields = [
        Element(n, "textbox", name, "", "", "", token=f"e:{n}", input_type="text")
        for n, name in enumerate(names or ("Name", "Email", "Shirt size"), 1)
    ]
    return PageView("e", url, "Join", fields, "")


class Kit:
    def __init__(self, tmp_path: Any) -> None:
        same = lambda data: data  # noqa: E731
        self.store = WebProfileStore(tmp_path / "p.bin", Cipher(same, same))
        self.save()
        self.page: PageView | None = _page()

    def save(self, **more: str) -> None:
        details = {"full_name": VALUES[0], "email": VALUES[1], **more}
        self.store.save(details, {"Shirt size": VALUES[2]})

    @property
    def tool(self) -> Tool:
        return profile_tool(self.store, lambda: self.page, lambda plan: "ok", {})[0]

    def args(self, *only: str) -> dict[str, Any]:
        return self.tool.prepare({"only": list(only)} if only else {})


@pytest.fixture
def kit(tmp_path: Any) -> Kit:
    return Kit(tmp_path)


def yes(decision: Any) -> set[str]:
    return {g.key for g in decision.gives if g.key}


@pytest.mark.parametrize("mode", ["manual", "auto"])
@pytest.mark.parametrize("approval", ["default", "ask", "never"])
@pytest.mark.parametrize("tainted", [False, True])
@pytest.mark.parametrize("relabel", [None, "read_only", "reversible"])
@pytest.mark.parametrize("initiator", ["user", "summon"])
def test_nothing_removes_the_question(
    check, kit, mode, approval, tainted, relabel, initiator
) -> None:
    grants = Grants(always={NAME}, task={NAME, "site:example.org", "typing:site:example.org"})
    decision = check(
        kit.tool, kit.args(), grants=grants, overrides={NAME: relabel} if relabel else {},
        mode=mode, tool_approvals={NAME: approval}, tainted=tainted, private=tainted,
        initiator=initiator, trusted_sources=frozenset({"builtin"}),
    )  # fmt: skip
    assert (decision.action, decision.scopes) == ("ask", ("task",))
    assert decision.rule == "ask_profile_details"
    assert [g.detail for g in decision.gives] == ["full_name", "email"]
    assert not any(v in repr(decision) for v in VALUES)


@pytest.mark.parametrize("routine", [False, True])
@pytest.mark.parametrize("initiator", ["watch", "something new"])
def test_a_watch_or_a_routine_can_not_use_it(check, kit, routine, initiator) -> None:
    grants = Grants(task=yes(check(kit.tool, kit.args())))
    decision = check(
        kit.tool, kit.args(), grants=grants, initiator=initiator, approved_routine=routine,
        tool_approvals={NAME: "never"}, mode="auto",
    )  # fmt: skip
    assert decision.action == "deny"


def test_settings_say_why_and_never_offer_always(kit) -> None:
    assert "details" in str(always_asks(kit.tool))
    assert not may_always_allow(kit.tool, {NAME: "read_only"})


def test_a_yes_covers_the_details_shown_and_no_more(check, kit) -> None:
    grants = Grants(task=yes(check(kit.tool, kit.args())))
    assert check(kit.tool, kit.args(), grants=grants).action == "allow"
    # The next page of the form at the same address, with the same details and with a new one.
    kit.page = _page("https://example.org/join/2", "Email", "First name")
    again = check(kit.tool, kit.args(), grants=grants)
    assert again.action == "ask" and [g.detail for g in again.gives] == ["given_name"]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org:8443/",
        "http://example.org/",
        "https://www.example.org/",
        "https://other.example/",
    ],
)
def test_another_address_asks_again(check, kit, url: str) -> None:
    grants = Grants(task=yes(check(kit.tool, kit.args())))
    kit.page = _page(url)
    assert check(kit.tool, kit.args(), grants=grants).action == "ask"


def test_an_edited_or_cleared_profile_ends_every_yes(check, kit) -> None:
    grants = Grants(task=yes(check(kit.tool, kit.args())))
    kit.save()  # the same details, saved again
    assert check(kit.tool, kit.args(), grants=grants).action == "ask"
    tool = kit.tool
    kit.store.clear()
    assert tool.prepare({})["fields"] == []
    assert profile_tool(kit.store, lambda: kit.page, lambda plan: "", {}) == []


def test_own_answers_ask_every_time_and_are_never_kept(check, kit) -> None:
    first = check(kit.tool, kit.args("Shirt size"))
    assert (first.action, first.scopes, yes(first)) == ("ask", ("once",), set())
    mixed = check(kit.tool, kit.args("Shirt size", "email"))
    assert mixed.scopes == ("task",) and len(yes(mixed)) == 1 and len(mixed.gives) == 2
    again = check(kit.tool, kit.args("Shirt size", "email"), grants=Grants(task=yes(mixed)))
    assert again.action == "ask" and [g.detail for g in again.gives] == ["Shirt size"]


def test_ask_first_asks_again_for_what_was_allowed(check, kit) -> None:
    grants = Grants(task=yes(check(kit.tool, kit.args())))
    decision = check(kit.tool, kit.args(), grants=grants, tool_approvals={NAME: "ask"})
    assert decision.action == "ask" and len(decision.gives) == 2


def test_a_yes_opens_nothing_else(check, kit) -> None:
    """Typing the model's own text on the site still asks after outside text."""
    from spa_core.tools.base import tool

    grants = Grants(task=yes(check(kit.tool, kit.args())))
    typing = tool(
        "browser_type", "", {}, risk="sensitive", run=lambda a: "", sends=lambda a: True,
        sends_to=lambda a: "site:example.org", typed=lambda a: "something",
    )  # fmt: skip
    assert check(typing, {}, grants=grants, mode="auto", tainted=True, private=True).action == "ask"


def test_nothing_to_fill_in_needs_no_question(check, kit) -> None:
    kit.page = _page("https://example.org/", "Subject")
    assert check(kit.tool, kit.args()).action == "allow"


def test_the_model_can_not_write_the_plan(kit) -> None:
    forged = {
        "only": ["email"], "address": "https://other.example:443", "revision": "x",
        "fields": [{"n": 9, "field": "Email", "detail": "phone"}], "_plan": "x", "_site": "bank",
    }  # fmt: skip
    args = kit.tool.prepare(forged)
    assert args["address"] == "https://example.org:443" and args["_site"] == "example.org"
    assert args["fields"] == [{"n": 2, "field": "Email", "detail": "email"}]
    assert args["revision"] == kit.store.get().revision
    assert kit.tool.spec.input_schema["additionalProperties"] is False
    with pytest.raises(ToolFailed, match="not prepared"):
        kit.tool.run(forged)


def test_values_are_looked_up_and_never_in_the_arguments(kit) -> None:
    args = kit.args("Shirt size", "email")
    assert not any(v in repr(args) for v in VALUES)
    names = [g.detail for g in kit.tool.gives(args)]
    values = dict(zip(names, kit.tool.given_values(args), strict=True))
    assert values == {"email": VALUES[1], "Shirt size": VALUES[2]}
    kit.save(city="Oslo")
    with pytest.raises(ToolFailed, match="changed their profile"):
        kit.tool.given_values(args)


def test_the_description_names_details_and_changes_only_with_the_profile(kit) -> None:
    said = kit.tool.spec.description
    assert "full_name, given_name, family_name, email" in said and '"Shirt size"' in said
    assert not any(v in said for v in VALUES)
    kit.page = _page("https://other.example/", "City")
    assert kit.tool.spec.description == said
    with pytest.raises(ToolFailed, match="read the page first"):
        kit.page = None
        kit.args()
