"""What counts as an address SPA has seen, across a task and a reopened chat (ADR-0055)."""

from __future__ import annotations

from spa_core.agent.context import EARLIER
from spa_core.agent.state import SessionState
from spa_core.policy.addresses import in_text
from spa_core.tools.base import object_schema, tool
from spa_model import Message, ModelResponse, ToolCall

SENT: list[str] = []
SEND = tool(
    "send", "Send a message.", object_schema(["to"], to={"type": "string"}),
    risk="sensitive", run=lambda a: SENT.append(a["to"]) or f"Sent to {a['to']}.",
    side_effects=("network",), data_egress="the message is sent to its recipients",
)  # fmt: skip
CONTACTS = tool(
    "contacts", "Look up a contact.", object_schema([], name={"type": "string"}),
    risk="read_only", run=lambda a: f"{a.get('name', '')}: priya@example.com",
)  # fmt: skip


def _send(to: str) -> ModelResponse:
    return ModelResponse.of_call("send", {"to": to})


def _start(harness, script, text: str):
    SENT.clear()
    h = harness(script, extra=[SEND, CONTACTS])
    h.settings.approval_mode = "auto"
    h.agent.submit(text)
    return h


def test_an_address_a_tool_returned_is_sent_without_a_card(harness) -> None:
    script = [
        ModelResponse.of_call("contacts", {"name": "Priya"}),
        _send("priya@example.com"),
        ModelResponse.of_text("Sent."),
    ]
    h = _start(harness, script, "tell Priya I'm late")
    h.wait_for("task.completed", timeout=15)
    assert SENT == ["priya@example.com"] and "approval.requested" not in h.methods()


def test_an_address_in_saved_info_is_sent_without_a_card(harness) -> None:
    SENT.clear()
    script = [_send("priya@example.com"), ModelResponse.of_text("Sent.")]
    h = harness(script, extra=[SEND])
    h.settings.approval_mode = "auto"
    h.memory.remember("Priya's address is priya@example.com")
    h.memory.set_default("email", app="Mail")
    h.agent.submit("tell Priya I'm late")
    h.wait_for("task.completed", timeout=15)
    assert SENT == ["priya@example.com"] and "approval.requested" not in h.methods()


def test_an_invented_address_is_not_sent_until_the_user_agrees(harness) -> None:
    results: list[str] = []

    def script(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool":
            results.append(messages[-1].content)
        if len(results) < 3:  # told to look it up, then insists, then sends again
            return _send("sam@example.com")
        return ModelResponse.of_text("Sent.")

    h = _start(harness, script, "tell Sam I'm late")
    asked = h.wait_for("approval.requested", timeout=15)
    assert SENT == [] and "sam@example.com" in asked["reason"]
    assert "Never guess" in results[0]
    h.agent.respond(asked["approval_id"], "approve")
    h.wait_for("task.completed", timeout=15)
    # Once the user agreed, the address counts as seen: no second card.
    assert SENT[0] == "sam@example.com"
    assert h.methods().count("approval.requested") == 1


def test_a_result_that_repeats_the_input_does_not_make_it_seen(harness) -> None:
    results: list[str] = []

    def script(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool":
            results.append(messages[-1].content)
        if not results:
            return ModelResponse.of_call("contacts", {"name": "sam@example.com"})
        if len(results) == 1:
            return _send("sam@example.com")
        return ModelResponse.of_text("I need Sam's address.")

    h = _start(harness, script, "tell Sam I'm late")
    h.wait_for("task.completed", timeout=15)
    assert SENT == [] and "Never guess" in results[1]


def test_an_invented_address_written_down_and_read_back_is_still_unseen(harness) -> None:
    saved: list[str] = []
    note = tool(
        "note", "Save a note.", object_schema([], text={"type": "string"}),
        risk="reversible", run=lambda a: saved.append(a["text"]) or "Saved.",
    )  # fmt: skip
    read = tool("read_note", "Read the note.", object_schema([]), risk="read_only",
                run=lambda a: saved[-1])  # fmt: skip
    results: list[str] = []
    steps = [
        ModelResponse.of_call("note", {"text": "To: sam@example.com"}),
        ModelResponse.of_call("read_note", {}),
        _send("sam@example.com"),
        ModelResponse.of_text("I need Sam's address."),
    ]

    def script(messages, tools) -> ModelResponse:
        if messages[-1].role == "tool":
            results.append(messages[-1].content)
        return steps[len(results)]

    SENT.clear()
    h = harness(script, extra=[SEND, note, read])
    h.settings.approval_mode = "auto"
    h.agent.submit("note it and send it to Sam")
    h.wait_for("task.completed", timeout=15)
    assert SENT == [] and "Never guess" in results[2]


def test_a_reopened_chat_remembers_what_was_really_seen() -> None:
    session = SessionState()
    session.load_history(
        [
            # The lines of folded steps quote calls, so they are not the user's words.
            Message("user", f"mail bob@example.com about it{EARLIER}\nsend(folded@example.com)"),
            Message(
                "assistant",
                "",
                tool_calls=(ToolCall("find", {"q": "made@example.com"}, id="c1"),),
            ),
            Message("tool", "No made@example.com. Found ann@example.com.", tool_call_id="c1"),
            Message("assistant", "I could also write to ghost@example.com."),
        ]
    )
    assert session.addresses == in_text("bob@example.com ann@example.com")
    session.load_history([])
    assert session.addresses == set()
