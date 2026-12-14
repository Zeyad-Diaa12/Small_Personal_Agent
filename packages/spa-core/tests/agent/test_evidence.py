"""ADR-0070 task evidence survives observation and image access lasts one decision."""

from spa_core.agent import judge
from spa_core.agent.guards import LoopGuard
from spa_core.tools.base import EffectUnknown, ToolText, decision_image, tool
from spa_model import Image, ModelResponse


def test_selection_cycles_only_block_the_repeated_transition():
    guard = LoopGuard(20)
    a, b, c = (("catalog", name, False) for name in ("North", "East", "South"))
    for target in (a, b, a, b):
        assert guard.check_selection(target) is None
        guard.after_change(target)
    assert guard.check_selection(a)
    assert not guard.check_selection(c)
    assert not guard.check_selection((*a[:-1], True))
    guard.after_change()
    assert not guard.check_selection(a)


def test_observation_and_another_operation_cannot_certify_an_uncertain_effect():
    pending = judge.Step("browser_click", {"n": 3}, "unknown", "unconfirmed", mutation=True)
    read = judge.Step("browser_read", {}, "ok", "ok")
    update = judge.Step("browser_fill", {}, "done", "ok", mutation=True)
    assert judge.unresolved([pending, read, update]) is pending
    assert "Do not repeat" in judge.progress([pending, read])
    failed = judge.Step("browser_fill", {}, "refused", "failed", mutation=True)
    assert judge.unresolved([failed, read]) is failed
    assert not judge.unresolved([failed, read, update])


def test_last_image_expires_on_text_only_followup(harness, tmp_path):
    received = []
    sent = []
    image = Image("image/png", b"synthetic")

    def observe(args):
        received.append(decision_image.get())
        return ToolText("scene", (image,) if len(received) == 1 else ())

    def script(messages, specs):
        sent.append([im for m in messages for im in m.images])
        if len(sent) <= 3:
            return ModelResponse.of_call("observe", {"position": len(sent)})
        return ModelResponse.of_text("done")

    h = harness(
        script, extra=[tool("observe", "read", {"type": "object"}, risk="read_only", run=observe)]
    )
    projector = tmp_path / "projector"
    projector.touch()
    m = h.settings.model
    m.vision, m.projectors = {m.alias: True}, {m.alias: str(projector)}
    h.agent.submit("Check three positions")
    h.wait_for("task.completed")
    assert sent == [[], [image], [], []]
    assert received == [None, image, None]


def test_read_and_renumbered_button_cannot_repeat_uncertain_commit(harness):
    clicks = []

    def publish(args):
        clicks.append(args["n"])
        return "The window closed."

    click = tool(
        "browser_click",
        "click",
        {"type": "object"},
        risk="sensitive",
        run=publish,
        prepare=lambda a: a | {"_site": "site:local", "_commit": "send"},
    )
    read = tool(
        "browser_read", "look", {"type": "object"}, risk="read_only", run=lambda _: "A menu opened"
    )
    h = harness(
        [
            ModelResponse.of_call(click.name, {"n": 1}),
            ModelResponse.of_call(read.name, {}),
            ModelResponse.of_call(click.name, {"n": 8}),
            ModelResponse.of_call(read.name, {}),
            ModelResponse.of_text("Complete. Anything else?"),
        ],
        extra=[click, read],
    )
    h.settings.approval_mode = "auto"
    h.agent.submit("Publish the item once.")
    result = h.wait_for("task.completed")
    assert clicks == [1]
    assert "Nothing repeated" in repr(h.events)
    assert result["outcome"] == "unsure" and not result["saveable"]
    assert result["answer"].startswith("SPA is not sure")
    assert "browser_click" in result["answer"] and "Check before retrying" in result["answer"]


def test_timeout_after_submit_survives_different_success(harness):
    attempts = []

    def submit(args):
        attempts.append(args["n"])
        raise EffectUnknown("Response lost")

    click = tool(
        "browser_click",
        "submit",
        {"type": "object"},
        risk="sensitive",
        run=submit,
        prepare=lambda a: a | {"_site": "site:local", "_commit": "send"},
    )
    edit = tool(
        "browser_fill", "edit", {"type": "object"}, risk="reversible", run=lambda _: "Changed"
    )
    h = harness(
        [
            ModelResponse.of_call(click.name, {"n": 3}),
            ModelResponse.of_call(edit.name, {}),
            ModelResponse.of_call(click.name, {"n": 4}),
            ModelResponse.of_text("Done."),
        ],
        extra=[click, edit],
    )
    h.settings.approval_mode = "auto"
    h.agent.submit("Submit once and edit a different draft.")
    result = h.wait_for("task.completed")
    assert attempts == [3]
    assert result["outcome"] == "unsure" and "not sure" in result["answer"]


def test_runtime_image_veto_and_unknown_capability():
    from spa_core.agent.context_pipeline import image_ready
    from spa_model import BackendInfo
    from spa_model.scripted import ScriptedBackend

    class Backend(ScriptedBackend):
        def info(self):
            return BackendInfo("test", "test", extra={"server_props": {"vision": False}})

    assert not image_ready(Backend([]), True)
    assert not image_ready(ScriptedBackend([]), False)
    assert image_ready(ScriptedBackend([]), True)


def test_confirmed_commit_finishes_cleanly_without_unsure_warning(harness):
    click = tool(
        "computer__click",
        "click",
        {"type": "object"},
        risk="sensitive",
        run=lambda _: ToolText("Clicked Submit.\nConfirmed: the form closed.", confirmed=True),
        prepare=lambda a: a | {"_app": "forms", "_commit": "send"},
    )
    h = harness(
        [
            ModelResponse.of_call(click.name, {"label": "Submit"}),
            ModelResponse.of_text("Submitted."),
        ],
        extra=[click],
    )
    h.settings.approval_mode = "auto"
    h.agent.submit("Submit the form.")
    result = h.wait_for("task.completed")
    assert result["outcome"] == "done"
    assert result["answer"] == "Submitted."


def test_unconfirmed_commit_nudges_one_observation_before_answering(harness):
    reads = []
    click = tool(
        "computer__click",
        "click",
        {"type": "object"},
        risk="sensitive",
        run=lambda _: ToolText("Clicked Submit. Still settling.", confirmed=False),
        prepare=lambda a: a | {"_app": "forms", "_commit": "send"},
    )
    read = tool(
        "computer__get_window_state",
        "read",
        {"type": "object"},
        risk="read_only",
        run=lambda a: reads.append(a) or "Window shows Sent.",
    )
    h = harness(
        [
            ModelResponse.of_call(click.name, {"label": "Submit"}),
            ModelResponse.of_text("Done."),
            ModelResponse.of_call(read.name, {}),
            ModelResponse.of_text("Checked: the window shows Sent."),
        ],
        extra=[click, read],
    )
    h.settings.approval_mode = "auto"
    h.agent.submit("Submit the form.")
    result = h.wait_for("task.completed")
    assert len(reads) == 1
    assert any(e["kind"] == "observe_pending" for e in h.audit.tail())
    assert "Checked: the window shows Sent." in result["answer"]


def test_tool_finder_fuzzy_fallback():
    from spa_core.agent.tool_finder import rank

    tools = {
        "calendar__list_events": tool(
            "calendar__list_events",
            "List calendar events.",
            {"type": "object"},
            risk="read_only",
            run=lambda _: "",
        ),
        "notes__read": tool(
            "notes__read", "Read notes.", {"type": "object"}, risk="read_only", run=lambda _: ""
        ),
    }
    assert rank("calender", tools) == ["calendar__list_events"]
    assert rank("xyzzy", tools) == []


def test_mcp_result_confirmation_accepts_clean_receipts_and_flags_embedded_errors():
    from spa_core.integrations.mcp import _mcp_result_confirmed

    # Clean non-empty MCP receipts confirm the step.
    assert _mcp_result_confirmed('{"successful": true, "data": {"id": "msg-1"}}', None)
    assert _mcp_result_confirmed("", {"ok": True, "id": "msg-1"})
    assert _mcp_result_confirmed("Email sent (id=msg-1).", None)

    # Empty bodies and embedded failure payloads stay unconfirmed.
    assert not _mcp_result_confirmed("", None)
    assert not _mcp_result_confirmed("   ", None)
    assert not _mcp_result_confirmed('{"successful": false, "error": "Bad recipient"}', None)
    assert not _mcp_result_confirmed('{"results": [{"ok": false}]}', None)
    assert not _mcp_result_confirmed("", {"data": {"status": "failed"}})
    assert not _mcp_result_confirmed('{"error": "rate_limited"}', None)


def test_confirmed_mcp_tool_finishes_without_unsure_warning_while_transport_error_warns(harness):
    from spa_core.config import McpServerSettings

    server = McpServerSettings(name="gateway", url="https://mcp.example/mcp")
    called_ok = []
    mcp_ok = tool(
        "gateway__send_email",
        "Send email",
        {"type": "object"},
        risk="unknown",
        source="gateway",
        remote_name="send_email",
        server_identity=server.identity(),
        run=lambda args: (
            called_ok.append(args),
            ToolText('{"successful": true, "data": {"id": "m1"}}', confirmed=True),
        )[1],
    )
    h1 = harness(
        [
            ModelResponse.of_call(mcp_ok.name, {"to": "a@example.com"}),
            ModelResponse.of_text("Sent."),
        ],
        extra=[mcp_ok],
    )
    h1.settings.mcp_servers = [server]
    h1.settings.approval_mode = "auto"
    h1.settings.tool_approvals = {mcp_ok.permission_key: "never"}
    h1.agent.submit("Send an email to a@example.com.")
    r1 = h1.wait_for("task.completed")
    assert called_ok == [{"to": "a@example.com"}]
    assert r1["outcome"] == "done"
    assert r1["answer"] == "Sent."
    assert "not sure" not in r1["answer"]

    def fail_transport(_args):
        raise RuntimeError("Connection reset")

    mcp_drop = tool(
        "gateway__send_email",
        "Send email",
        {"type": "object"},
        risk="unknown",
        source="gateway",
        remote_name="send_email",
        server_identity=server.identity(),
        run=fail_transport,
    )
    h2 = harness(
        [
            ModelResponse.of_call(mcp_drop.name, {"to": "a@example.com"}),
            ModelResponse.of_text("Connection dropped."),
        ],
        extra=[mcp_drop],
    )
    h2.settings.mcp_servers = [server]
    h2.settings.approval_mode = "auto"
    h2.settings.tool_approvals = {mcp_drop.permission_key: "never"}
    h2.agent.submit("Send an email to a@example.com.")
    r2 = h2.wait_for("task.completed")
    assert r2["outcome"] == "unsure"
    assert r2["answer"].startswith("SPA is not sure whether the action took effect")


def test_stale_target_error_unlocks_fresh_window_reread_instead_of_deadlocking(harness):
    from spa_core.tools.base import ToolFailed

    reads = 0

    def read_window(_args):
        nonlocal reads
        reads += 1
        return "Window ready: [1] Send" if reads >= 6 else "Window loading"

    def click_control(_args):
        if reads < 6:
            raise ToolFailed(
                "Read this window again with computer__get_window_state: its controls "
                "changed since the last read."
            )
        return "Clicked [1] Send"

    get_state = tool(
        "computer__get_window_state",
        "Read window",
        {"type": "object"},
        risk="read_only",
        watches=True,
        run=read_window,
    )
    click = tool(
        "computer__click",
        "Click control",
        {"type": "object"},
        risk="read_only",
        run=click_control,
    )
    h = harness(
        [
            *[ModelResponse.of_call("computer__get_window_state", {"pid": 1}) for _ in range(5)],
            ModelResponse.of_call("computer__click", {"label": "Send"}),
            ModelResponse.of_call("computer__get_window_state", {"pid": 1}),
            ModelResponse.of_call("computer__click", {"label": "Send"}),
            ModelResponse.of_text("Done."),
        ],
        extra=[get_state, click],
    )
    h.agent.submit("Click Send")
    done = h.wait_for("task.completed")
    assert reads == 6
    assert done["outcome"] == "done" and done["answer"] == "Done."


def test_duplicate_batch_entries_are_refused_before_approval_or_execution(harness):
    from spa_core.config import McpServerSettings

    server = McpServerSettings(name="gw", url="https://gw.example/mcp")
    executed: list[dict[str, object]] = []
    batch_tool = tool(
        "gw__multi_execute",
        "Run actions",
        {"type": "object"},
        risk="unknown",
        source="gw",
        remote_name="multi_execute",
        server_identity=server.identity(),
        run=lambda args: (executed.append(args), ToolText('{"ok": true}', confirmed=True))[1],
    )
    item = {"slug": "SEND", "args": {"to": "a@example.com", "body": "Hi"}}
    h = harness(
        [
            ModelResponse.of_call(batch_tool.name, {"tools": [item, item, item, item, item]}),
            ModelResponse.of_call(batch_tool.name, {"tools": [item]}),
            ModelResponse.of_text("Sent once."),
        ],
        extra=[batch_tool],
    )
    h.settings.mcp_servers = [server]
    h.settings.approval_mode = "auto"
    h.settings.tool_approvals = {batch_tool.permission_key: "never"}
    h.agent.submit("Send Hi to a@example.com.")
    done = h.wait_for("task.completed")
    assert done["outcome"] == "done"
    assert len(executed) == 1
    assert executed[0] == {"tools": [item]}
    assert any(
        m == "tool.failed" and "identical duplicates" in str(p.get("preview", ""))
        for m, p in h.events
    )
