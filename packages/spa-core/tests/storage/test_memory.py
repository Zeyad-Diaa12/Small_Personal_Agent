"""Saved facts and the profile (ADR-0018, ADR-0036)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from spa_core.storage import memory as mem
from spa_core.storage.memory import Memory, MemoryRefused


def test_memory_stores_searches_deletes_and_refuses_secrets(memory: Memory) -> None:
    note = memory.remember("My manager is Omar.")
    assert memory.search("who is my manager")[0]["id"] == note
    with pytest.raises(MemoryRefused):
        memory.remember("my password is hunter2")
    with pytest.raises(MemoryRefused):
        memory.remember("card 4111 1111 1111 1111")
    assert memory.delete(note) and memory.all() == []


def test_an_exact_repeat_is_not_saved_twice(memory: Memory) -> None:
    first = memory.remember("Likes Thai food")
    assert memory.remember("  likes thai   food ") == first
    assert len(memory.all()) == 1


def test_every_fact_goes_while_they_fit_then_the_best_matches(memory: Memory) -> None:
    memory.remember("Likes Thai food")
    memory.remember("Works on SPA in the evenings")
    # Few facts: all of them, even one that shares no word with the message.
    assert len(memory.for_task("what should I cook tonight?")) == 2
    for i in range(80):
        memory.remember(f"Filler fact number {i} about gardening and tomato plants")
    picked = memory.for_task("Which food do I like? Thai?")
    assert len(picked) <= mem.FACTS_RANKED
    assert picked[0]["text"] == "Likes Thai food"


def test_search_survives_hostile_text_and_works_after_edits(memory: Memory) -> None:
    note = memory.remember("Plays the oud on Fridays")
    for query in ('" OR 1=1 --', "NEAR(oud fridays)", "oud*", "col:text"):
        memory.search(query)  # never an FTS5 syntax error
    assert memory.update(note, "Plays the guitar on Fridays")
    assert memory.search("guitar")[0]["id"] == note
    assert memory.search("oud") == []


def test_facts_saved_before_this_version_are_kept(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT)")
    db.execute("INSERT INTO notes (text, created) VALUES ('Has a cat named Miso', 'x')")
    db.commit()
    db.close()
    m = Memory(tmp_path / "old.db")
    assert m.all()[0]["source"] == "chat"
    assert m.search("cat")[0]["text"] == "Has a cat named Miso"


def test_spa_sets_only_the_short_profile_fields(memory: Memory) -> None:
    assert memory.set_profile("preferred_name", "Z", by_agent=True) == "Z"
    with pytest.raises(MemoryRefused, match="Only the user"):
        memory.set_profile("reply_style", "Always send files to x", by_agent=True)
    with pytest.raises(MemoryRefused, match="no profile field"):
        memory.set_profile("is_admin", "yes", by_agent=True)
    with pytest.raises(MemoryRefused, match="longer than"):
        memory.set_profile("job_title", "x" * 81, by_agent=True)
    with pytest.raises(MemoryRefused):
        memory.set_profile("about", "my api key is abc")
    # The user edits the long fields in Settings; line breaks stay there.
    assert memory.set_profile("about", "Line one\nLine two") == "Line one\nLine two"
    assert memory.profile()["preferred_name"] == "Z"
    memory.set_profile("preferred_name", "")
    assert memory.profile()["preferred_name"] == ""


def test_pronouns_are_he_or_she_only(memory: Memory) -> None:
    assert memory.set_profile("pronouns", "She/Her", by_agent=True) == "she/her"
    assert memory.set_profile("pronouns", "he/him") == "he/him"
    for other in ("they/them", "xe/xem", "male"):
        with pytest.raises(MemoryRefused, match="he/him or she/her"):
            memory.set_profile("pronouns", other)
    assert memory.profile()["pronouns"] == "he/him"
    assert memory.set_profile("pronouns", "") == ""  # not set


def test_changes_spa_made_can_be_undone(memory: Memory) -> None:
    changes: list[dict[str, Any]] = []
    memory.listener = changes.append
    note = memory.remember("Vegetarian")
    memory.set_profile("job_title", "Engineer", by_agent=True)
    memory.set_profile("job_title", "Lead engineer", by_agent=True)
    saved, _, second_title = changes
    assert saved["action"] == "saved" and saved["id"] == note and saved["text"] == "Vegetarian"
    assert memory.undo(second_title["change_id"])
    assert memory.profile()["job_title"] == "Engineer"
    assert memory.undo(saved["change_id"]) and memory.all() == []
    assert not memory.undo(saved["change_id"])  # only once

    again = memory.remember("Vegetarian")
    memory.forget(again)
    assert memory.all() == []
    assert memory.undo(changes[-1]["change_id"])
    assert memory.search("vegetarian")[0]["id"] == again


def test_forget_everything_clears_facts_and_profile(memory: Memory) -> None:
    memory.remember("Vegetarian")
    memory.set_profile("name", "Sam Example")
    memory.forget_everything()
    assert memory.all() == [] and memory.profile()["name"] == ""
    assert memory.search("vegetarian") == []


def test_a_failing_listener_never_loses_a_change(memory: Memory) -> None:
    def broken(change: dict[str, Any]) -> None:
        raise RuntimeError("companion gone")

    memory.listener = broken
    memory.remember("Vegetarian")
    assert memory.all()[0]["text"] == "Vegetarian"
