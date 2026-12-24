"""Quarantined skill drafts (``skills/_drafts/``) and patch rollback history (``skills/_history/``).

Because ``SkillStore.list()`` and ``SkillStore.get()`` only accept slugs matching
``[a-z0-9]+(?:-[a-z0-9]+)*``, folders starting with ``_`` can never become active skills or
enter ``SkillBook.catalog()`` until the user explicitly promotes a draft (ADR-0048).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from spa_core.shared.clock import utc_now
from spa_core.storage.skills import NAME, SkillError

MAX_PENDING_DRAFTS = 5
DRAFT_TTL_DAYS = 14
MAX_HISTORY_PER_SKILL = 10


@dataclass
class SkillDraft:
    id: str
    kind: str  # "new" or "patch"
    name: str
    description: str
    reason: str
    text: str  # full proposed SKILL.md
    diff: str = ""  # unified diff for kind == "patch"
    tainted: bool = False
    warnings: list[str] | None = None
    created: str = ""
    source_task_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["warnings"] = list(self.warnings or [])
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkillDraft:
        return cls(
            id=str(data.get("id", "")),
            kind=str(data.get("kind", "new")),
            name=str(data.get("name", "")),
            description=str(data.get("description", "")),
            reason=str(data.get("reason", "")),
            text=str(data.get("text", "")),
            diff=str(data.get("diff", "")),
            tainted=bool(data.get("tainted", False)),
            warnings=[str(w) for w in (data.get("warnings") or [])],
            created=str(data.get("created", "")),
            source_task_id=str(data.get("source_task_id", "")),
        )


class SkillDraftStore:
    """Manages quarantined drafts in ``skills/_drafts/`` and snapshots in ``skills/_history/``."""

    def __init__(self, skills_folder: Path) -> None:
        self._root = skills_folder
        self._drafts = skills_folder / "_drafts"
        self._history = skills_folder / "_history"

    # ---- drafts -----------------------------------------------------------------------------
    def save_draft(
        self,
        *,
        kind: str,
        name: str,
        description: str,
        reason: str,
        text: str,
        diff: str = "",
        tainted: bool = False,
        warnings: list[str] | None = None,
        source_task_id: str = "",
    ) -> SkillDraft:
        if not NAME.fullmatch(name or ""):
            raise SkillError(f"Invalid draft skill name: {name!r}")
        self._prune_expired()
        self._drafts.mkdir(parents=True, exist_ok=True)
        # Replace an existing draft targeting the same skill name to avoid duplicates.
        for existing in self.list_drafts():
            if existing.name == name:
                self.delete_draft(existing.id)
        draft = SkillDraft(
            id=uuid.uuid4().hex[:12],
            kind="patch" if kind == "patch" else "new",
            name=name,
            description=description,
            reason=reason[:300],
            text=text.replace("\r\n", "\n"),
            diff=diff.replace("\r\n", "\n"),
            tainted=tainted,
            warnings=list(warnings or []),
            created=utc_now(),
            source_task_id=source_task_id,
        )
        path = self._drafts / f"{draft.id}.json"
        path.write_text(json.dumps(draft.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        self._enforce_cap()
        return draft

    def list_drafts(self) -> list[SkillDraft]:
        self._prune_expired()
        if not self._drafts.is_dir():
            return []
        out: list[SkillDraft] = []
        for path in sorted(self._drafts.glob("*.json")):
            draft = self._read_draft(path)
            if draft is not None:
                out.append(draft)
        return sorted(out, key=lambda d: d.created, reverse=True)

    def get_draft(self, draft_id: str) -> SkillDraft | None:
        if not draft_id or not draft_id.isalnum():
            return None
        path = self._drafts / f"{draft_id}.json"
        return self._read_draft(path) if path.is_file() else None

    def delete_draft(self, draft_id: str) -> bool:
        if not draft_id or not draft_id.isalnum():
            return False
        path = self._drafts / f"{draft_id}.json"
        if not path.is_file():
            return False
        path.unlink(missing_ok=True)
        return True

    # ---- patch rollback history -------------------------------------------------------------
    def snapshot(self, skill_name: str, previous_text: str) -> str:
        """Store a snapshot of ``SKILL.md`` before applying a patch; returns version id."""
        if not NAME.fullmatch(skill_name or ""):
            raise SkillError(f"Invalid skill name: {skill_name!r}")
        folder = self._history / skill_name
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        version = f"{stamp}-{uuid.uuid4().hex[:6]}"
        (folder / f"{version}.md").write_bytes(previous_text.replace("\r\n", "\n").encode("utf-8"))
        # Keep only the newest MAX_HISTORY_PER_SKILL snapshots.
        snaps = sorted(folder.glob("*.md"), reverse=True)
        for old in snaps[MAX_HISTORY_PER_SKILL:]:
            old.unlink(missing_ok=True)
        return version

    def list_history(self, skill_name: str) -> list[dict[str, str]]:
        if not NAME.fullmatch(skill_name or ""):
            return []
        folder = self._history / skill_name
        if not folder.is_dir():
            return []
        return [
            {"version": p.stem, "skill": skill_name}
            for p in sorted(folder.glob("*.md"), reverse=True)
        ]

    def history_counts(self) -> dict[str, int]:
        """Kept versions per skill, so a page listing every skill asks only once."""
        if not self._history.is_dir():
            return {}
        counts = {f.name: len(self.list_history(f.name)) for f in sorted(self._history.iterdir())}
        return {name: count for name, count in counts.items() if count}

    def read_history(self, skill_name: str, version: str | None = None) -> tuple[str, str] | None:
        """Return ``(version, text)`` for the requested or newest snapshot of ``skill_name``."""
        if not NAME.fullmatch(skill_name or ""):
            return None
        folder = self._history / skill_name
        if not folder.is_dir():
            return None
        if version:
            if not all(c.isalnum() or c == "-" for c in version):
                return None
            target = folder / f"{version}.md"
            if not target.is_file():
                return None
            return version, target.read_text(encoding="utf-8", errors="replace")
        snaps = sorted(folder.glob("*.md"), reverse=True)
        if not snaps:
            return None
        return snaps[0].stem, snaps[0].read_text(encoding="utf-8", errors="replace")

    # ---- internals --------------------------------------------------------------------------
    def _read_draft(self, path: Path) -> SkillDraft | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not data.get("id") or not data.get("name"):
            return None
        return SkillDraft.from_dict(data)

    def _prune_expired(self) -> None:
        if not self._drafts.is_dir():
            return
        cutoff = datetime.now(UTC) - timedelta(days=DRAFT_TTL_DAYS)
        for path in list(self._drafts.glob("*.json")):
            draft = self._read_draft(path)
            if draft is None or not draft.created:
                continue
            try:
                ts = datetime.fromisoformat(draft.created.replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts < cutoff:
                path.unlink(missing_ok=True)

    def _enforce_cap(self) -> None:
        drafts = self.list_drafts()
        for extra in drafts[MAX_PENDING_DRAFTS:]:
            self.delete_draft(extra.id)
