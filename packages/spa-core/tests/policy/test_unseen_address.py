"""Asking before sending to an address SPA has not seen (ADR-0055)."""

from __future__ import annotations

import pytest
from spa_core.policy import Grants
from spa_core.policy.addresses import in_text
from spa_core.tools.base import object_schema, tool

SEND = tool(
    "send", "Send a message.", object_schema([], to={"type": "string"}, body={"type": "string"}),
    risk="sensitive", run=lambda a: "sent", side_effects=("network",),
    data_egress="the message is sent to its recipients",
)  # fmt: skip


@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_an_address_from_nowhere_is_looked_up_first_then_asks(check, mode: str) -> None:
    d = check(SEND, {"to": "sam@example.com"}, mode=mode, user_words="email Sam that I'm late")
    assert (d.action, d.scopes) == ("ask", ("once",))
    assert "sam@example.com" in d.reason and "sam@example.com" in str(d.clarify)
    assert d.clarify_key and "sam@example.com" in d.clarify_key


def test_an_address_in_any_text_of_the_call_counts(check) -> None:
    args = {"to": "ann@example.com", "body": "Write to made@example.org instead."}
    d = check(SEND, args, mode="auto", user_words="email ann@example.com")
    assert d.action == "ask" and "made@example.org" in d.reason


@pytest.mark.parametrize(
    "known",
    [
        {"user_words": "Email Priya.Shah@Example.com that I'm late"},
        {"seen_addresses": frozenset(in_text("From: Priya <priya.shah@example.com>"))},
    ],
)
def test_an_address_the_user_typed_or_spa_read_is_sent(check, known) -> None:
    d = check(SEND, {"to": "Priya Shah <priya.shah@example.com>"}, mode="auto", **known)
    assert d.action == "allow"


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("text 010 1234 5678 that I'm late", "+20 10 1234 5678"),
        ("text +1 (555) 123-4567", "+15551234567"),
        ("ابعت رسالة إلى ٠١٠١٢٣٤٥٦٧٨", "01012345678"),
    ],
)
def test_a_phone_number_the_user_gave_is_sent_however_it_is_written(check, said, number) -> None:
    assert check(SEND, {"to": number}, mode="auto", user_words=said).action == "allow"


@pytest.mark.parametrize("number", ["+20 111 999 8888", "01119998888", "(555) 987-6543"])
def test_a_phone_number_from_nowhere_asks(check, number: str) -> None:
    d = check(SEND, {"to": number}, mode="auto", user_words="text Sam that I'm late")
    assert d.action == "ask" and number in d.reason


@pytest.mark.parametrize(
    "value",
    [
        "hello",
        "2026-12-07",
        "2026-12-07 14:30",
        "123456789012",  # an id, not written like a phone number
        "3.14159265358979",
        "call 0111 999 8888 tomorrow",  # only a whole value is read as a number
        "@sam",
        "https://cdn.example.com/pkg@1.2.3/x.js",
    ],
)
def test_other_text_is_not_taken_for_an_address(check, value: str) -> None:
    assert check(SEND, {"to": value}, mode="auto").action == "allow"


def test_a_call_that_sends_nothing_is_not_checked(check) -> None:
    local = tool(
        "note", "Write a note.", object_schema([], text={"type": "string"}),
        risk="reversible", run=lambda a: "ok",
    )  # fmt: skip
    assert check(local, {"text": "sam@example.com"}, mode="auto").action == "allow"


def test_a_number_that_differs_only_in_its_area_code_is_another_number(check) -> None:
    d = check(SEND, {"to": "+1 312-555-0142"}, mode="auto", user_words="text +1 202-555-0142")
    assert d.action == "ask"


def test_always_allow_does_not_cover_an_address_from_nowhere(check) -> None:
    d = check(SEND, {"to": "sam@example.com"}, mode="auto", grants=Grants(always={"send"}))
    assert d.action == "ask"


def test_a_tool_set_to_never_ask_is_not_checked(check) -> None:
    approvals = {SEND.permission_key: "never"}
    d = check(SEND, {"to": "sam@example.com"}, mode="auto", tool_approvals=approvals)
    assert d.action == "allow"
