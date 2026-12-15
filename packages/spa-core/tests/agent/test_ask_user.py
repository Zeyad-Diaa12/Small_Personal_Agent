"""Asking the user, and one card for an app (ADR-0066)."""

from __future__ import annotations

from spa_core.tools.base import Tool, tool
from spa_core.tools.builtin import ask
from spa_model import Message, ModelResponse, ToolCall, ToolSpec

ANY = {"type": "object", "properties": {}}


def probe(ran: list[str], **kw) -> Tool:
    return tool("probe", "Probe.", ANY, risk=kw.pop("risk", "read_only"),
                run=lambda a: ran.append("ran") or "ok", **kw)  # fmt: skip


def test_question_preserves_multiline_preview_and_nested_list(harness) -> None:
    preview = "## Changes\n\n- First\n  - Details\n\nWhich part needs work?"
    h = harness([ModelResponse.of_call("ask_user", {"question": preview})])
    h.agent.submit("Show the preview and ask me for feedback")
    assert h.wait_for("task.completed")["answer"] == preview


def test_a_question_ends_the_task_and_the_answer_starts_the_next(harness) -> None:
    ran: list[str] = []
    question = {"question": "Which  app?", "choices": ["Notes", "Notes", "Journal", ""]}
    seen: list[list[Message]] = []
    replies = iter([
        ModelResponse(text="", tool_calls=(
            ToolCall("ask_user", question, "", "c1"), ToolCall("probe", {}, "", "c2"),
        )),
        ModelResponse.of_text("Saved in Notes."),
    ])  # fmt: skip

    def script(messages, tools):
        seen.append(list(messages))
        return next(replies)

    h = harness(script, extra=[probe(ran), *ask.ask_tools()])
    h.agent.submit("save this thought in Notes or Journal")
    done = h.wait_for("task.completed")
    assert done["answer"] == "Which app?" and done["choices"] == ["Notes", "Journal"]
    assert done["outcome"] == "asked" and done["saveable"] is False
    assert ran == []  # nothing after the question runs
    h.events.clear()
    h.agent.submit("Notes")
    assert h.wait_for("task.completed")["outcome"] == "done"
    asked = [m.content for m in seen[-1] if m.role == "assistant" and m.content]
    assert asked[-1] == "Which app?\n- Notes\n- Journal"


def test_invented_answers_are_removed_before_events_history_and_followup(harness) -> None:
    fake = "Imaginary Finch"
    question = "Who should receive it?"
    args = {"question": f"{question} {fake} or Other", "choices": [fake, "other"]}
    replies = iter(
        [
            ModelResponse(
                text=f"Maybe {fake}?",
                tool_calls=(ToolCall("ask_user", args, str(args), "one"),),
            ),
            ModelResponse.of_call("ask_user", args),
        ]
    )
    h = harness(lambda messages, tools: next(replies))
    for message in ["share my draft", "other"]:
        h.events.clear()
        h.agent.submit(message)
        done = h.wait_for("task.completed")
        assert done["answer"] == question and done["outcome"] == "asked"
        assert "choices" not in done
        assert fake not in repr(h.events)
        assert fake not in repr(h.agent._session.history)
        assert fake not in repr(h.audit.tail())


def test_answers_use_saved_values_and_only_the_users_words(harness) -> None:
    args = {
        "question": "Which one?",
        "choices": [
            "Invented",
            "Other",
            "ann",
            "river stone",
            "River Stone",
            "Logbook",
            "Pine",
            "Pineapple",
            "West Bay",
        ],
    }
    h = harness([ModelResponse.of_call("ask_user", args)])
    h.memory.remember("My colleague is River Stone.")
    h.memory.set_profile("about", "I work with the West Bay team.")
    h.memory.set_default("notes", app="Logbook")
    h.agent.submit("Add notes for Annette and Pine")
    done = h.wait_for("task.completed")
    assert done["choices_grounded"] is True
    assert done["choices"] == ["River Stone", "Logbook", "Pine", "West Bay"]


def test_no_name_from_an_earlier_assistant_reply_or_paused_facts(harness) -> None:
    replies = iter(
        [
            ModelResponse.of_text("Try Blue River."),
            ModelResponse.of_call(
                "ask_user",
                {
                    "question": "Which one?",
                    "choices": [
                        "Blue River",
                        "Hidden Name",
                        "Other",
                        "أخرى",
                    ],
                },
            ),
        ]
    )
    h = harness(lambda messages, tools: next(replies))
    h.memory.remember("Hidden Name")
    h.settings.memory_paused = True
    h.agent.submit("write a sample")
    h.wait_for("task.completed")
    h.events.clear()
    h.agent.submit("Which project?")
    done = h.wait_for("task.completed")
    assert done["outcome"] == "asked" and "choices" not in done


def test_rejected_values_in_the_question_and_partial_addresses_are_not_options() -> None:
    for question in ["Which folder (New Cabin or Valley)?", "Which folder: New Cabin or Valley?"]:
        args = {"question": question, "choices": ["New Cabin", "Valley", "Other (specify)"]}
        call = ask.grounded(
            ToolCall("ask_user", args, str(args), "a"),
            words=["valley@example.test", "Other (specify)"],
            values=[],
        )
        assert call.arguments == {"question": "Which folder?"}
        assert not call.raw_arguments


def test_a_search_query_and_window_title_do_not_count_as_app_names(monkeypatch) -> None:
    from spa_core.integrations import windows_apps
    from spa_core.tools.builtin import apps

    with apps.task_app_catalog():
        monkeypatch.setattr(apps, "_start_menu_apps", lambda: {})
        monkeypatch.setattr(
            windows_apps,
            "packaged_apps",
            lambda: [
                windows_apps.AppEntry(name="Notes", kind="packaged", target="notes"),
                windows_apps.AppEntry(name="Journal", kind="packaged", target="journal"),
            ],
        )
        apps._catalog()
        assert apps.listed_apps(
            "Apps matching 'Journal':\n- Notes (installed)\n- Journal (editor, running)"
        ) == ["Notes"]


def test_only_apps_listed_in_this_task_can_be_offered(harness, monkeypatch) -> None:
    from spa_core.integrations import windows_apps
    from spa_core.tools.builtin import apps

    def results(query: str, *, every: bool) -> list[str]:
        apps._catalog()
        return ["- Paper Mill (installed)"]

    monkeypatch.setattr(apps, "_apps_matching", results)
    monkeypatch.setattr(apps, "_start_menu_apps", lambda: {})
    monkeypatch.setattr(
        windows_apps,
        "packaged_apps",
        lambda: [
            windows_apps.AppEntry(name=name, kind="packaged", target=name)
            for name in ["Paper Mill", "Green Ink"]
        ],
    )
    args = {"question": "Which app?", "choices": ["Paper Mill", "Green Ink", "Invented"]}
    replies = iter(
        [
            ModelResponse.of_call("find_app", {"query": "Invented"}),
            ModelResponse.of_call("ask_user", args),
            ModelResponse.of_call("ask_user", args),
        ]
    )
    h = harness(lambda messages, tools: next(replies))
    h.agent.submit("Take a note")
    assert h.wait_for("task.completed")["choices"] == ["Paper Mill"]
    h.events.clear()
    h.agent.submit("Start a document")
    assert "choices" not in h.wait_for("task.completed")


def test_saying_it_should_ask_without_asking_is_pointed_to_ask_user(harness) -> None:
    ran: list[str] = []
    seen: list[str] = []

    def script(messages, tools):
        if messages[-1].role == "tool":
            seen.append(messages[-1].content)
        if len(seen) < 2:
            return ModelResponse(
                text="I need to ask the user which one." if not seen else "Going on.",
                tool_calls=(ToolCall("probe", {"n": len(seen)}),),
            )
        return ModelResponse.of_text("Done.")

    h = harness(script, extra=[probe(ran), *ask.ask_tools()])
    h.agent.submit("do it")
    h.wait_for("task.completed")
    assert ask.TO_ASK in seen[0] and ask.TO_ASK not in seen[1]


def test_insisting_after_being_told_to_ask_brings_a_card(harness) -> None:
    ran: list[str] = []
    opener = probe(
        ran, steer=lambda a, words, latest: ("Ask which one first.", "probe", "SPA picked it")
    )
    call = ModelResponse.of_call("probe", {})
    other = ModelResponse.of_call("probe", {"again": 1})
    replies = iter([call, other, ModelResponse.of_text("Done.")])
    h = harness(lambda messages, tools: next(replies), extra=[opener])
    h.settings.always_allow = ["probe"]
    h.agent.submit("do it")
    card = h.wait_for("approval.requested")
    assert card["reason"] == "SPA picked it" and card["scopes"] == ["once"] and ran == []
    h.agent.respond(card["approval_id"], "approve")
    h.wait_for("task.completed")
    assert ran == ["ran"]


def test_one_card_lets_spa_work_in_an_app_and_a_no_covers_it_too(harness) -> None:
    ran: list[str] = []

    def acting(name: str) -> Tool:
        return Tool(
            spec=ToolSpec(name, name, ANY), risk="sensitive", side_effects=("computer",),
            run=lambda a: ran.append(name) or "ok",
            prepare=lambda a: a | {"_app": "forms", "_app_name": "Forms Desktop"},
            app=lambda a: a.get("_app"),
        )  # fmt: skip

    def replies():
        return iter([
            ModelResponse.of_call("press", {}), ModelResponse.of_call("write", {}),
            ModelResponse.of_text("Done."),
        ])  # fmt: skip

    script = replies()
    h = harness(lambda messages, tools: next(script), extra=[acting("press"), acting("write")])
    h.agent.submit("fill it in")
    card = h.wait_for("approval.requested")
    assert card["for_app"] == "Forms Desktop" and card["app_session"] is True
    assert card["arguments"] == {}  # SPA's own notes are not shown
    h.agent.respond(card["approval_id"], "approve", "task")
    h.wait_for("task.completed")
    assert ran == ["press", "write"] and h.methods().count("approval.requested") == 1

    h.events.clear()
    script = replies()
    h.agent.submit("fill it in again")  # a new task asks again
    h.agent.respond(h.wait_for("approval.requested")["approval_id"], "reject")
    h.wait_for("task.completed")
    assert ran == ["press", "write"] and h.methods().count("approval.requested") == 1


def test_the_send_card_shows_what_is_filled_in(harness) -> None:
    press = Tool(
        spec=ToolSpec("press", "Press.", ANY), risk="sensitive", side_effects=("computer",),
        run=lambda a: "ok", app=lambda a: "forms", commits=lambda a: "send",
        prepare=lambda a: a | {"_fields": [("Owner", ""), ("Title", "Trip\nplan")]},
    )  # fmt: skip
    replies = iter([ModelResponse.of_call("press", {}), ModelResponse.of_text("Done.")])
    h = harness(lambda messages, tools: next(replies), extra=[press])
    h.agent.submit("send it")
    card = h.wait_for("approval.requested")
    assert card["scopes"] == ["once"]
    assert card["preview"]["lines"] == ["Owner: (empty)", "Title: Trip plan"]
    h.agent.respond(card["approval_id"], "reject")
    h.wait_for("task.completed")


def test_a_watch_run_cannot_ask_anyone(harness) -> None:
    offered: list[set[str]] = []

    def script(messages, tools):
        offered.append({t.name for t in tools})
        return ModelResponse.of_text("Done.")

    h = harness(script)
    h.agent.submit("look")
    h.wait_for("task.completed")
    h.events.clear()
    h.agent.submit("look", initiator="watch")
    h.wait_for("task.completed")
    assert "ask_user" in offered[0] and "ask_user" not in offered[1]


def test_an_empty_reply_is_asked_for_again_once(harness) -> None:
    seen: list[str] = []
    replies = iter(["", "Done.", "", ""])

    def script(messages, tools):
        seen.append(messages[-1].content)
        return ModelResponse.of_text(next(replies))

    h = harness(script)
    h.agent.submit("do it")
    assert h.wait_for("task.completed")["answer"] == "Done."
    assert "empty" in seen[1]
    assert not any("empty" in m.content for m in h.agent._session.history)
    h.agent.submit("again")
    assert "no answer" in h.wait_for("task.failed")["error"]
