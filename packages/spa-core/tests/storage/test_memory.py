"""Saved notes (ADR-0018)."""

from __future__ import annotations

import pytest
from spa_core.storage.memory import Memory, MemoryRefused


def test_memory_stores_searches_deletes_and_refuses_secrets(memory: Memory) -> None:
    note = memory.remember("My manager is Omar.")
    assert memory.search("who is my manager")[0]["id"] == note
    with pytest.raises(MemoryRefused):
        memory.remember("my password is hunter2")
    with pytest.raises(MemoryRefused):
        memory.remember("card 4111 1111 1111 1111")
    assert memory.delete(note) and memory.all() == []
