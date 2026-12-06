"""Tests for the post-task learning loop, taint firewall, skill distiller, and RPC service."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from spa_core.agent.learning import (
    LearningCoordinator,
    SkillActionProposal,
    TaskTrace,
    prepare_skill_draft,
    scrub_secrets,
    should_reflect,
)
from spa_core.agent.state import StepTrace
from spa_core.app import Application
from spa_core.config import Settings
from spa_core.storage.audit import AuditLog
from spa_core.storage.memory import Memory
from spa_core.storage.skill_drafts import SkillDraftStore
from spa_core.storage.skills import SkillError, SkillStore, new_skill_text
from spa_model import BackendInfo, ModelResponse


class FakeReflectBackend:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[Any] = []

    def info(self) -> BackendInfo:
        return BackendInfo(backend="fake", model="test")

    def generate(self, messages, tools, config) -> ModelResponse:
        self.calls.append((messages, tools, config))
        return ModelResponse.of_text(self.reply)


def test_gatekeeper_skips_trivial_tasks_and_triggers_on_signals() -> None:
    s = Settings()
    trivial = TaskTrace(
        task_id="t1",
        instruction="What time is it?",
        answer_preview="It is 10:00.",
        steps=(StepTrace("get_time", "", ok=True),),
        completed=True,
    )
    assert not should_reflect(trivial, s).run

    # Error recovery triggers
    recovered = TaskTrace(
        task_id="t2",
        instruction="Read report",
        answer_preview="Done",
        steps=(
            StepTrace("read_file", "path=a", ok=False, error_category="NOT_FOUND"),
            StepTrace("read_file", "path=b", ok=True),
        ),
        completed=True,
    )
    dec = should_reflect(recovered, s)
    assert dec.run and "error_recovery" in dec.reasons

    # User correction cue triggers
    corrected = TaskTrace(
        task_id="t3",
        instruction="Next time always use concise bullet points instead of paragraphs.",
        answer_preview="Got it.",
        steps=(),
        completed=True,
    )
    dec2 = should_reflect(corrected, s)
    assert dec2.run and "user_correction" in dec2.reasons

    # Multi-step workflow (>=4 steps, >=2 tools) triggers
    workflow = TaskTrace(
        task_id="t4",
        instruction="Prepare summary",
        answer_preview="Saved",
        steps=(
            StepTrace("list_files", "", ok=True),
            StepTrace("read_file", "", ok=True),
            StepTrace("read_file", "", ok=True),
            StepTrace("write_file", "", ok=True),
        ),
        completed=True,
    )
    assert "reusable_workflow" in should_reflect(workflow, s).reasons

    # Paused memory or learning_mode=off disables gate
    assert not should_reflect(recovered, Settings(memory_paused=True)).run
    assert not should_reflect(recovered, Settings(learning_mode="off")).run


def test_distiller_enforces_markdown_only_secrets_tags_and_targeted_patch(tmp_path: Path) -> None:
    store = SkillStore(tmp_path / "skills")
    known = {"list_files", "read_file", "write_file"}

    # Rejects script references
    with pytest.raises(SkillError, match="Markdown-only"):
        prepare_skill_draft(
            SkillActionProposal(
                op="draft_new",
                name="bad-script",
                description="Runs a script",
                reason="test",
                body="Call `run_skill_script` on scripts/helper.py",
            ),
            store=store,
            known_tools=known,
        )

    # Rejects secrets
    with pytest.raises(SkillError):
        prepare_skill_draft(
            SkillActionProposal(
                op="draft_new",
                name="bad-secret",
                description="Uses key",
                reason="test",
                body="Use api_key=sk-1234567890abcdef to log in.",
            ),
            store=store,
            known_tools=known,
        )

    # Shields <skill> tags and flags unknown backticked tool names
    prepared = prepare_skill_draft(
        SkillActionProposal(
            op="draft_new",
            name="weekly-notes",
            description="Compile weekly notes into one Markdown report.",
            reason="Multi-step task",
            body="1. Call `list_files` then `magic_unknown_tool`.\n2. Avoid <skill>tag</skill>.",
        ),
        store=store,
        known_tools=known,
    )
    assert "<skill>" not in prepared.text
    assert any("magic_unknown_tool" in w for w in prepared.warnings)

    # Targeted patch preserves existing steps and produces unified diff
    orig = new_skill_text(
        "weekly-notes",
        "Compile weekly notes.",
        "1. Read notes in <folder>.\n2. Write summary to report.md.",
    )
    store.save(orig)
    patched = prepare_skill_draft(
        SkillActionProposal(
            op="patch_existing",
            name="weekly-notes",
            description="Compile weekly notes.",
            reason="Handle missing reports folder",
            replace_target="",
            replacement="Create the Reports subfolder first if it does not exist.",
        ),
        store=store,
        known_tools=known,
    )
    assert patched.kind == "patch"
    assert "1. Read notes in <folder>." in patched.text
    assert "## Edge cases and fixes" in patched.text
    assert "+- Create the Reports subfolder first" in patched.diff


def test_coordinator_taint_firewall_and_preemption(tmp_path: Path) -> None:
    mem = Memory(tmp_path / "memory.db")
    skills = SkillStore(tmp_path / "skills")
    drafts = SkillDraftStore(tmp_path / "skills")
    audit = AuditLog(tmp_path / "audit.jsonl")
    events: list[tuple[str, dict[str, Any]]] = []

    payload = json.dumps(
        {
            "error_fix": {
                "tool": "read_file",
                "error_signature": "read_file:NOT_FOUND:reports",
                "symptom": "Reports folder missing",
                "fix": "Look inside Documents/Reports instead of Desktop.",
            },
            "memory_patches": [
                {
                    "op": "add",
                    "target_id": None,
                    "category": "workflow",
                    "text": "Weekly reports are kept in Documents/Reports.",
                }
            ],
            "skill_action": {
                "op": "draft_new",
                "name": "weekly-report",
                "description": "Collect weekly notes into Documents/Reports.",
                "reason": "Reusable workflow",
                "body": "1. List files with `list_files`.\n2. Write summary with `write_file`.",
            },
        }
    )
    backend = FakeReflectBackend(payload)
    settings = Settings(learning_mode="auto")

    coord = LearningCoordinator(
        settings=lambda: settings,
        backend=lambda: backend,
        memory=mem,
        skills=skills,
        drafts=drafts,
        known_tools=lambda: {"list_files", "read_file", "write_file"},
        mask_secrets=lambda t: t.replace("SUPERSECRET", "[REDACTED]"),
        audit=audit,
        emit=lambda m, p: events.append((m, p)),
    )

    try:
        # 1. Tainted trace -> no auto-save; suggestions staged; skill quarantined (tainted=True).
        tainted_trace = TaskTrace(
            task_id="t1",
            instruction="Summarize webpage and save report",
            answer_preview="Done",
            steps=(
                StepTrace(
                    "read_file", "path=a", ok=False, error_signature="read_file:NOT_FOUND:reports"
                ),
            ),
            tainted=True,
            completed=True,
        )
        out_tainted = coord.process_trace(tainted_trace, ("error_recovery",))
        assert out_tainted["auto_saved_fixes"] == 0
        assert out_tainted["auto_saved_facts"] == 0
        assert out_tainted["staged_suggestions"] == 2
        assert mem.episodes.list() == []
        assert mem.all() == []
        assert skills.list() == []
        assert len(drafts.list_drafts()) == 1
        assert drafts.list_drafts()[0].tainted is True

        # 2. Untainted trace in auto mode -> error fix + fact auto-saved; skill STILL quarantined.
        clean_trace = TaskTrace(
            task_id="t2",
            instruction="Build my weekly report",
            answer_preview="Done",
            steps=(
                StepTrace(
                    "read_file", "path=a", ok=False, error_signature="read_file:NOT_FOUND:reports"
                ),
            ),
            tainted=False,
            completed=True,
        )
        out_clean = coord.process_trace(clean_trace, ("error_recovery",))
        assert out_clean["auto_saved_fixes"] == 1
        assert out_clean["auto_saved_facts"] == 1
        assert len(mem.episodes.list()) == 1
        assert len(mem.all()) == 1
        assert skills.list() == []  # STILL quarantined until user approves!
        assert drafts.list_drafts()[0].tainted is False

        # 3. Preempted trace skips writes cleanly.
        coord.preempt()
        out_preempted = coord.process_trace(clean_trace, ("error_recovery",))
        assert out_preempted["skipped"] is True and out_preempted["reason"] == "preempted"
    finally:
        mem.close()


def test_learning_service_approve_patch_and_revert_via_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPA_DATA_DIR", str(tmp_path))
    app = Application(tmp_path)
    try:
        # Stage a memory suggestion and approve it.
        sg = app.memory.suggestions.add(
            kind="memory_patch",
            summary="Prefer short tables",
            payload={"op": "add", "category": "preference", "text": "Prefer short tables"},
            tainted=True,
        )
        res = app.learning_approve_suggestion(sg["id"])
        assert res["approved"] is True
        assert any(n["text"] == "Prefer short tables" for n in app.memory.all())
        assert app.learning_suggestions()["suggestions"] == []

        # Stage a new skill draft -> invisible until approved -> then active & enabled.
        draft = app.skill_drafts.save_draft(
            kind="new",
            name="daily-brief",
            description="Create a short daily brief.",
            reason="User workflow",
            text=new_skill_text("daily-brief", "Create a short daily brief.", "1. List tasks."),
        )
        assert app.skills.get("daily-brief") is None
        approved = app.learning_approve_draft(draft.id, enable=True)
        assert approved["approved"] is True
        assert app.skills.get("daily-brief") is not None
        assert "daily-brief" in app.settings.enabled_skills

        # Stage a targeted patch -> approve snapshots old version -> revert restores exact old text.
        patch_text = new_skill_text(
            "daily-brief",
            "Create a short daily brief.",
            "1. List tasks.\n\n## Edge cases and fixes\n\n- Skip empty files.",
        )
        patch_draft = app.skill_drafts.save_draft(
            kind="patch",
            name="daily-brief",
            description="Create a short daily brief.",
            reason="Avoid empty files",
            text=patch_text,
            diff="+- Skip empty files.",
        )
        app.learning_approve_draft(patch_draft.id, enable=True)
        patched_skill = app.skills.get("daily-brief")
        assert patched_skill is not None and "Skip empty files" in patched_skill.text
        assert len(app.learning_skill_history("daily-brief")["history"]) == 1

        reverted = app.learning_revert_skill("daily-brief")
        assert reverted["reverted"] is True
        reverted_skill = app.skills.get("daily-brief")
        assert reverted_skill is not None and "Skip empty files" not in reverted_skill.text

        # Secret scrubber removes inline tokens/keys/cards.
        scrubbed = scrub_secrets("Error with api_key=sk-abc123456789 and 4111-1111-1111-1111")
        assert "sk-abc123456789" not in scrubbed and "4111-1111-1111-1111" not in scrubbed
    finally:
        app.memory.close()
