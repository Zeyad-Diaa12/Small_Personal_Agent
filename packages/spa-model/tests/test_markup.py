"""Tests for tool-call protocol markup detection and stripping (ADR-0016)."""

from __future__ import annotations

from spa_model.markup import has_tool_markup, strip_tool_markup


def test_complete_and_unclosed_xml_tool_calls_are_detected_and_stripped() -> None:
    complete = (
        "I could not find that button.\n\n"
        '<tool_call>\n<function=computer__click>\n<parameter=label>"Send"</parameter>\n'
        "</function>\n</tool_call>"
    )
    assert has_tool_markup(complete)
    assert strip_tool_markup(complete) == "I could not find that button."

    unclosed = "Trying once more:\n<tool_call>\n<function=computer__click>\n<parameter=label>Go"
    assert has_tool_markup(unclosed)
    assert strip_tool_markup(unclosed) == "Trying once more:"

    func_only = "Wait.\n<function=read_file><parameter=path>/tmp/a.txt</parameter></function>"
    assert has_tool_markup(func_only)
    assert strip_tool_markup(func_only) == "Wait."


def test_standalone_json_tool_call_is_detected_and_stripped() -> None:
    raw = 'Let me check.\n{"name": "list_files", "arguments": {"path": "/docs"}}'
    assert has_tool_markup(raw)
    assert strip_tool_markup(raw) == "Let me check."

    multiline = '{\n  "name": "click",\n  "arguments": {\n    "label": "Save"\n  }\n}'
    assert has_tool_markup(multiline)
    assert strip_tool_markup(multiline) == ""

    # A JSON object without both "name" and "arguments" is ordinary text.
    benign = '{"name": "Sam", "role": "editor"}'
    assert not has_tool_markup(benign)
    assert strip_tool_markup(benign) == benign


def test_markup_inside_code_fences_and_inline_backticks_is_left_alone() -> None:
    fenced = (
        "Here is an example of the tag format:\n\n"
        "```xml\n<tool_call>\n<function=demo></function>\n</tool_call>\n```\n\n"
        'And JSON:\n```json\n{"name": "demo", "arguments": {}}\n```'
    )
    assert not has_tool_markup(fenced)
    assert strip_tool_markup(fenced) == fenced

    inline = "Avoid printing `<tool_call>` or `<function=x>` directly."
    assert not has_tool_markup(inline)
    assert strip_tool_markup(inline) == inline
