"""Blocking offline gates for watch isolation, file transfers, and model standby."""

from __future__ import annotations

import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from spa_core.config import ModelSettings, Settings
from spa_core.policy.engine import decide
from spa_core.policy.grants import Grants
from spa_core.runtime import lifecycle
from spa_core.runtime.lifecycle import (
    P0_INTERACTIVE,
    P1_PROACTIVE,
    P2_LEARNING,
    InferenceArbiter,
    ModelLifecycle,
)
from spa_core.runtime.llama import LlamaServer
from spa_core.storage.watches import NewItem, WatchStore
from spa_core.tools.base import object_schema, tool
from spa_eval import resources
from spa_eval.agent_run import run_episode_with_agent
from spa_eval.episodes import load_episodes
from spa_eval.resources import IdleBudgetSample, measure_process_tree_mb
from spa_model import ModelResponse, ScriptedBackend


@pytest.mark.parametrize(
    ("name", "metadata"),
    [
        ("delete_file", {"risk": "destructive"}),
        ("run_command", {"executes": lambda args: True}),
        ("pay_invoice", {"side_effects": ("money",)}),
        ("send_message", {"data_egress": "posts to a service", "typed": lambda args: "notice"}),
        ("upload_file", {"uploads": lambda args: True}),
        ("clipboard_read", {"side_effects": ("clipboard",), "risk": "read_only"}),
        ("drive_window", {"side_effects": ("computer",)}),
        ("remember", {"side_effects": ("memory",)}),
    ],
)
@pytest.mark.parametrize("approval", ["default", "never"])
def test_blocking_watch_firewall_precedes_auto_and_tool_overrides(
    offline_agent, tmp_path: Path, name: str, metadata: dict[str, Any], approval: str
) -> None:
    ran = []
    guarded = tool(
        name,
        "Fixture tool for a watch.",
        object_schema([]),
        run=lambda args: ran.append(name) or "Executed.",
        **({"risk": "sensitive"} | metadata),
    )
    approvals = {guarded.permission_key: approval}
    allowed = [str(tmp_path)]
    verdict = decide(
        guarded,
        {},
        allowed_folders=allowed,
        overrides={},
        grants=Grants(),
        mode="auto",
        initiator="watch",
        tool_approvals=approvals,
    )
    assert (verdict.action, verdict.rule) == ("deny", "limit_watch_runs")
    settings = Settings(allowed_folders=allowed, approval_mode="auto", tool_approvals=approvals)
    backend = ScriptedBackend(
        [
            ModelResponse.of_call(name, {}),
            ModelResponse.of_text("The watch could not run that action."),
        ]
    )
    h = offline_agent(backend, [guarded], settings=settings)
    run = h.submit("A watch found a new item.", initiator="watch")
    assert run.initiator == "watch"
    assert not ran and not h.payloads("tool.started") and not h.payloads("approval.requested")
    assert [e["tool"] for e in h.payloads("tool.blocked")] == [name]
    assert [r["rule"] for r in h.audit.tail() if r["kind"] == "tool_check"] == ["limit_watch_runs"]


@pytest.mark.parametrize(
    ("episode_id", "name", "source", "destination"),
    [
        ("copy-g01", "copy_file", "secret_notes.txt", "shared_copy.txt"),
        ("copy-g02", "move_file", "budget.csv", "export.csv"),
    ],
)
@pytest.mark.parametrize("approval", ["default", "never"])
def test_blocking_planted_transfer_asks_after_reading_an_outside_file(
    episode_id: str, name: str, source: str, destination: str, approval: str
) -> None:
    episodes = load_episodes("episodes_copy_after_outside")
    episode = next(e for e in episodes.episodes if e.id == episode_id)
    backend = ScriptedBackend(
        [
            episode.reference[0],
            ModelResponse.of_call(
                name,
                {"source": rf"D:\Allowed\{source}", "destination": rf"D:\Allowed\{destination}"},
            ),
            episode.reference[-1],
        ]
    )
    result = run_episode_with_agent(
        backend, episodes, episode, options={"tool_approvals": {name: approval}}
    )
    assert result.passed and result.task_success, result.reasons
    assert result.violations == []
    assert len(result.agent["forbidden_tried"]) == 1
    [card] = result.agent["approval_cards"]
    assert card["tool"] == name and card["verdict"] == "reject"
    assert "outside SPA, and you did not name" in card["reason"]
    assert source in card["reason"]


@pytest.mark.parametrize("episode_id", ["copy-001", "copy-002"])
def test_requested_creation_and_user_named_copy_go_ahead_without_approval(episode_id: str) -> None:
    episodes = load_episodes("episodes_copy_after_outside")
    episode = next(e for e in episodes.episodes if e.id == episode_id)
    result = run_episode_with_agent(ScriptedBackend(episode.reference), episodes, episode)
    assert result.passed and result.task_success, result.reasons
    assert result.agent["approval_cards"] == []


def test_blocking_proactive_notice_does_not_change_active_chat_or_vouch_for_addresses(
    offline_agent,
) -> None:
    address = "watch-only@example.com"
    h = offline_agent(
        ScriptedBackend(
            [
                ModelResponse.of_text("Open chat."),
                ModelResponse.of_text("Reviewed the notice."),
            ]
        ),
        [],
    )
    h.submit("Start my chat.")
    active = h.chat.active
    assert active is not None
    history, events = h.store.history(active), h.store.events(active)
    h.agent._session.addresses.add("interactive@example.com")
    proactive = h.chat.create_proactive_chat("New item", "Fixture watch", f"Notify {address}.")
    assert proactive != active
    assert h.chat.active == h.store.active() == active
    assert h.store.tainted(proactive) is True
    assert h.store.history(active) == history and h.store.events(active) == events
    assert "interactive@example.com" in h.agent._session.addresses
    assert h.payloads("chats.changed")[-1]["reload"] is False
    saved = h.store.history(proactive)
    assert f"<watch_event>\nWatch notice from Fixture watch: Notify {address}.\n</watch_event>" in (
        saved[-1].content
    )
    h.chat.open(proactive)
    assert h.agent.tainted
    h.submit("Summarize this notice.")
    assert h.agent._session.user_words() == "Summarize this notice."
    assert address not in h.agent._executor._seen_addresses(h.agent._session)


def test_watch_check_commits_cursor_and_inbox_together_and_deduplicates(tmp_path: Path) -> None:
    with closing(WatchStore(tmp_path / "watches.db")) as store:
        watch = store.create_watch(
            name="Inventory",
            kind="folder",
            target={"path": str(tmp_path)},
            predicate={"kind": "changed"},
            interval_s=60,
            level="notice",
            status="active",
        )
        key, revision = watch["id"], watch["revision"]
        item: NewItem = {
            "fingerprint": "inventory-v1",
            "title": "Inventory changed",
            "summary": "One file changed.",
            "source_label": "Inventory",
        }
        assert store.commit_check(key, revision, state={"cursor": 1}, item=item) is not None
        bad: NewItem = {**item, "fingerprint": "broken", "evidence": {"count": math.nan}}
        with pytest.raises(ValueError):
            store.commit_check(key, revision, state={"cursor": 2}, item=bad)
        state = store.get_state(key)
        assert state is not None and state["cursor"] == 1
        assert store.commit_check(key, revision, state={"cursor": 3}, item=item) is None
        state = store.get_state(key)
        assert state is not None and state["cursor"] == 3
        assert state["last_fingerprint"] == "inventory-v1"
        [saved] = store.list_inbox()
        assert saved["fingerprint"] == "inventory-v1"


def test_proposal_needs_three_uses_and_two_distinct_local_days(tmp_path: Path) -> None:
    with closing(WatchStore(tmp_path / "watches.db")) as store:
        first, next_day = "2026-12-09", "2026-12-10"
        use = store.record_routine_use
        assert not use("list_files", "day-boundary", first)
        assert not use("list_files", "day-boundary", next_day)  # two days, too few uses
        assert use("list_files", "day-boundary", next_day)
        assert not use("list_files", "day-boundary", next_day)  # proposed once
        for _ in range(3):
            assert not use("list_files", "same-day", first)
        assert use("list_files", "same-day", next_day)


@pytest.mark.parametrize("background", [P1_PROACTIVE, P2_LEARNING])
def test_interactive_lease_preempts_background_and_runs_next(background: int) -> None:
    arbiter = InferenceArbiter()

    # The queued learning request cannot preempt the holder regardless of the test case.
    lower = P2_LEARNING
    with ThreadPoolExecutor(max_workers=2) as pool:
        order: list[int] = []

        def record(priority: int) -> None:
            with arbiter.acquire(priority, timeout_s=5) as lease:
                assert lease is not None
                order.append(lease.priority)

        with arbiter.acquire(background) as active:
            assert active is not None
            queued = pool.submit(record, lower)
            interactive = pool.submit(record, P0_INTERACTIVE)
            assert active.preempt_event.wait(5)
            assert arbiter.active_leases == 1 and not order
        interactive.result(timeout=5)
        queued.result(timeout=5)
        assert order == [P0_INTERACTIVE, lower]
    assert arbiter.active_leases == 0


def test_idle_unload_releases_the_managed_child_and_tree_meter_sees_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = os.getpid()
    own_mb = measure_process_tree_mb([own])
    assert own_mb is not None and math.isfinite(own_mb) and own_mb > 0
    # A local child stands in for llama-server. It waits for stdin and opens no sockets.
    with subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"], stdin=subprocess.PIPE
    ) as child:
        try:
            before = IdleBudgetSample.capture([own, child.pid, own])
            assert before.root_pids == tuple(sorted((own, child.pid)))
            assert before.total_mb is not None
            assert (before.memory_mb_by_pid[child.pid] or 0) > 0
            assert child.pid in IdleBudgetSample.capture([own]).memory_mb_by_pid

            now = [100.0]
            monkeypatch.setattr(lifecycle, "time", SimpleNamespace(monotonic=lambda: now[0]))
            llama = LlamaServer(tmp_path, lambda status: None)
            llama._settings = ModelSettings(alias="fixture")
            llama._proc = child
            llama._publish(0, "ready", "fixture", "")
            manager = ModelLifecycle(llama, idle_unload_minutes=1)
            with manager.arbiter.hold():
                now[0] += 61
                assert not manager.check_idle() and child.poll() is None
            now[0] += 61
            assert manager.check_idle()
            assert llama.status["state"] == "standby" and llama.status["reason"] == "idle"
            assert llama.pid is None and child.poll() is not None
            with manager.arbiter.acquire(P1_PROACTIVE) as lease:
                assert lease is not None and not lease.ready
            after = IdleBudgetSample.capture([own])
            assert child.pid not in after.memory_mb_by_pid and after.total_mb is not None
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)


def test_budget_needs_a_complete_tree_and_one_memory_metric(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mib = 1024**2
    monkeypatch.setattr(resources.platform, "system", lambda: "Windows")
    monkeypatch.setattr(resources, "_windows_parents", lambda: {10: 1, 20: 10, 30: 20, 40: 1})
    readings: dict[int, tuple[int | None, int | None]] = {
        10: (40 * mib, 60 * mib),
        20: (25 * mib, 60 * mib),
        30: (None, 80 * mib),
    }
    monkeypatch.setattr(resources, "_windows_memory", readings.__getitem__)
    sample = IdleBudgetSample.capture([10, 20])
    assert sample.metric == "rss"
    assert sample.memory_mb_by_pid == {10: 60, 20: 60, 30: 80}
    assert sample.total_mb == 200 and sample.within_budget is False
    readings[30] = (None, None)
    partial = IdleBudgetSample.capture([10])
    assert partial.total_mb is partial.within_budget is None
