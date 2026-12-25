"""Local persistence for watch definitions, check progress, and the proactive inbox."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, Unpack

from spa_core.shared.clock import utc_now

WatchKind = Literal["time", "folder", "page", "mcp", "spa"]
WatchLevel = Literal["off", "notice", "suggest", "act"]
WatchStatus = Literal["active", "paused", "proposed"]
ItemStatus = Literal["unread", "read", "snoozed", "dismissed", "opened"]
MCP_EVIDENCE_RETENTION = timedelta(days=7)


class WatchPatch(TypedDict, total=False):
    name: str
    kind: WatchKind
    target: dict[str, Any]
    predicate: dict[str, Any]
    interval_s: int
    level: WatchLevel
    status: WatchStatus
    instruction: str


class WatchStatePatch(TypedDict, total=False):
    cursor: Any
    last_fingerprint: str | None
    last_checked_at: str | None
    next_check_at: str | None
    last_matched_at: str | None
    last_notified_at: str | None
    consecutive_matches: int
    consecutive_dismissals: int
    paused_reason: str | None
    error_count: int


class NewItem(TypedDict):
    fingerprint: str
    title: str
    summary: str
    source_label: str
    urgency: NotRequired[str]
    evidence: NotRequired[dict[str, Any]]
    suggested_action: NotRequired[str]
    pending_interrupt: NotRequired[bool]
    held_quiet: NotRequired[bool]
    wait_reason: NotRequired[str]


class WatchConflict(ValueError):
    """A change was made against an older copy of the watch than the one stored now."""

    def __init__(self, message: str, current: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.current = current


class McpReadGrant(TypedDict):
    server_identity: str
    tool_name: str
    schema_hash: str
    args_hash: str
    arguments: dict[str, Any]
    destination: str
    credential_generation: str
    scope_hash: str


class AskLaterDraft(TypedDict):
    source_version: NotRequired[str | None]
    tool_name: str
    arguments: dict[str, Any]
    preview: str
    risk: str
    reason: str


_SCHEMA = """
    PRAGMA busy_timeout = 5000;
    PRAGMA journal_mode = WAL;
    PRAGMA synchronous = NORMAL;
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS watches (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('time','folder','page','mcp','spa')),
        target_json TEXT NOT NULL,
        predicate_json TEXT NOT NULL,
        interval_s INTEGER NOT NULL CHECK (interval_s > 0),
        level TEXT NOT NULL CHECK (level IN ('off','notice','suggest','act')),
        status TEXT NOT NULL CHECK (status IN ('active','paused','proposed')),
        instruction TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS scheduled_analysis (
        watch_id TEXT PRIMARY KEY REFERENCES watches(id) ON DELETE CASCADE,
        spec_json TEXT NOT NULL,
        approved_scope TEXT,
        last_started TEXT
    );
    CREATE TABLE IF NOT EXISTS analysis_runs (
        item_id TEXT PRIMARY KEY REFERENCES proactive_items(id) ON DELETE CASCADE,
        status TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS watch_reviews (
        watch_id TEXT PRIMARY KEY REFERENCES watches(id) ON DELETE CASCADE,
        chat_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        replaces TEXT,
        original_hash TEXT
    );
    CREATE TABLE IF NOT EXISTS watch_state (
        watch_id TEXT PRIMARY KEY REFERENCES watches(id) ON DELETE CASCADE,
        cursor_json TEXT NOT NULL DEFAULT 'null',
        last_fingerprint TEXT,
        last_checked_at TEXT,
        next_check_at TEXT,
        last_matched_at TEXT,
        last_notified_at TEXT,
        consecutive_matches INTEGER NOT NULL DEFAULT 0,
        consecutive_dismissals INTEGER NOT NULL DEFAULT 0,
        paused_reason TEXT,
        error_count INTEGER NOT NULL DEFAULT 0,
        opens INTEGER NOT NULL DEFAULT 0,
        dismissals INTEGER NOT NULL DEFAULT 0,
        snoozes INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS proactive_items (
        id TEXT PRIMARY KEY,
        watch_id TEXT NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
        watch_revision INTEGER NOT NULL,
        fingerprint TEXT NOT NULL,
        urgency TEXT NOT NULL,
        title TEXT NOT NULL,
        summary TEXT NOT NULL,
        evidence_json TEXT NOT NULL,
        source_label TEXT NOT NULL,
        suggested_action TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'unread'
            CHECK (status IN ('unread','read','snoozed','dismissed','opened')),
        snooze_until TEXT,
        chat_id TEXT,
        created_at TEXT NOT NULL,
        pending_interrupt INTEGER NOT NULL DEFAULT 0,
        held_quiet INTEGER NOT NULL DEFAULT 0,
        UNIQUE (watch_id, watch_revision, fingerprint)
    );
    CREATE INDEX IF NOT EXISTS proactive_by_status ON proactive_items (status, created_at);
    CREATE TABLE IF NOT EXISTS ask_later_items (
        id TEXT PRIMARY KEY,
        item_id TEXT REFERENCES proactive_items(id) ON DELETE CASCADE,
        watch_id TEXT NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
        watch_revision INTEGER NOT NULL,
        routine_hash TEXT NOT NULL,
        tool_name TEXT NOT NULL,
        arguments_json TEXT NOT NULL,
        preview TEXT NOT NULL,
        risk TEXT NOT NULL,
        reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        resolved_at TEXT
    );
    CREATE INDEX IF NOT EXISTS ask_later_pending ON ask_later_items (item_id, expires_at)
        WHERE status = 'pending';
    CREATE TABLE IF NOT EXISTS mcp_read_grants (
        id TEXT PRIMARY KEY,
        watch_id TEXT REFERENCES watches(id) ON DELETE SET NULL,
        server_identity TEXT NOT NULL,
        tool_name TEXT NOT NULL,
        schema_hash TEXT NOT NULL,
        args_hash TEXT NOT NULL,
        arguments_json TEXT NOT NULL,
        destination TEXT NOT NULL,
        credential_generation TEXT,
        scope_hash TEXT,
        created_at TEXT NOT NULL,
        revoked_at TEXT
    );
    CREATE INDEX IF NOT EXISTS active_mcp_read_grants
        ON mcp_read_grants (server_identity, tool_name, schema_hash, args_hash)
        WHERE revoked_at IS NULL;
    CREATE TRIGGER IF NOT EXISTS revoke_deleted_mcp_watch_grant
        BEFORE DELETE ON watches BEGIN
        UPDATE mcp_read_grants SET revoked_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE watch_id = OLD.id AND revoked_at IS NULL;
    END;
    CREATE TABLE IF NOT EXISTS watch_act_approvals (
        watch_id TEXT NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
        approved INTEGER NOT NULL,
        revision INTEGER NOT NULL,
        dry_run_hash TEXT NOT NULL,
        routine_hash TEXT NOT NULL,
        policy_hash TEXT,
        PRIMARY KEY (watch_id, approved)
    );
    CREATE TABLE IF NOT EXISTS watch_act_triggers (
        watch_id TEXT NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
        fingerprint TEXT NOT NULL,
        item_id TEXT NOT NULL REFERENCES proactive_items(id) ON DELETE CASCADE,
        evidence_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        PRIMARY KEY (watch_id, fingerprint)
    );
    CREATE TABLE IF NOT EXISTS routine_counts (
        tool_name TEXT NOT NULL,
        normalized_target TEXT NOT NULL,
        day_str TEXT NOT NULL,
        count INTEGER NOT NULL,
        proposed_at TEXT,
        PRIMARY KEY (tool_name, normalized_target, day_str)
    );
    CREATE TABLE IF NOT EXISTS interrupt_charges (
        item_id TEXT PRIMARY KEY,
        day_str TEXT NOT NULL
    );
"""

# ``version`` changes with every definition or status change a person can see, a rename included,
# whichever method writes it. ``revision`` changes only with what the watch does or may do.
_VERSION_TRIGGER = """
    CREATE TRIGGER IF NOT EXISTS watch_version
        AFTER UPDATE OF name, target_json, revision ON watches
        WHEN OLD.name IS NOT NEW.name OR OLD.target_json IS NOT NEW.target_json
            OR OLD.revision IS NOT NEW.revision
        BEGIN UPDATE watches SET version = version + 1 WHERE id = NEW.id; END
"""

# An occurrence may still ring: its watch is active and unchanged, and not held, unless it is a
# one-time reminder whose only ring this is.
_RINGABLE = """
    EXISTS (SELECT 1 FROM watches w JOIN watch_state s ON s.watch_id = w.id
    WHERE w.id = proactive_items.watch_id AND w.revision = proactive_items.watch_revision
    AND w.status = 'active' AND w.level <> 'off'
    AND (s.paused_reason IS NULL OR s.paused_reason = 'completed'))
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def canonical_hash(*parts: Any) -> str:
    return hashlib.sha256(_json(parts).encode("utf-8")).hexdigest()


_WATCH_SELECT = """
    SELECT w.*, a.revision AS approved_revision, a.dry_run_hash AS approved_dry_run_hash,
           a.routine_hash AS approved_routine_hash, a.policy_hash AS approved_policy_hash
    FROM watches w LEFT JOIN watch_act_approvals a ON a.watch_id = w.id AND a.approved = 1
"""

_ASK_LATER_WATCH = """
    SELECT q.*, w.revision AS current_revision, w.predicate_json AS current_predicate
    FROM ask_later_items q JOIN watches w ON w.id = q.watch_id
    JOIN proactive_items i ON i.id = q.item_id
    JOIN watch_state s ON s.watch_id = w.id
    WHERE q.id = ? AND q.status = ? AND q.expires_at > ?
    AND w.status = 'active' AND s.paused_reason IS NULL AND i.status <> 'dismissed'
    AND i.watch_revision = w.revision
"""


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        key.removesuffix("_json"): json.loads(value) if key.endswith("_json") else value
        for key, value in dict(row).items()
    }


def _timestamp(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Watch timestamps need a timezone.")
    return stamp.astimezone(UTC).isoformat(timespec="seconds")


class WatchStore:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            for table, names in (
                ("watch_state", ("opens", "dismissals", "snoozes")),
                ("proactive_items", ("pending_interrupt", "held_quiet")),
            ):
                existing = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
                for name in names:
                    if name not in existing:
                        self._db.execute(
                            f"ALTER TABLE {table} ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0"
                        )
            for table, name, kind in (
                ("watches", "version", "INTEGER NOT NULL DEFAULT 1"),
                ("proactive_items", "offered_at", "TEXT"),
                ("proactive_items", "presented_at", "TEXT"),
                ("proactive_items", "wait_reason", "TEXT"),
            ):
                existing = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
                if name not in existing:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            self._db.execute(_VERSION_TRIGGER)
            columns = self._db.execute("PRAGMA table_info(watch_act_approvals)")
            queue_columns = self._db.execute("PRAGMA table_info(ask_later_items)")
            if not any(column["name"] == "source_version" for column in queue_columns):
                self._db.execute("ALTER TABLE ask_later_items ADD COLUMN source_version TEXT")
            if not any(column["name"] == "policy_hash" for column in columns):
                self._db.execute("ALTER TABLE watch_act_approvals ADD COLUMN policy_hash TEXT")
            grant_columns = {
                row["name"] for row in self._db.execute("PRAGMA table_info(mcp_read_grants)")
            }
            for column in ("credential_generation", "scope_hash"):
                if column not in grant_columns:
                    self._db.execute(f"ALTER TABLE mcp_read_grants ADD COLUMN {column} TEXT")
            self._db.execute(
                "UPDATE mcp_read_grants SET revoked_at = ? WHERE revoked_at IS NULL"
                " AND (watch_id IS NULL OR credential_generation IS NULL OR scope_hash IS NULL)",
                (utc_now(),),
            )
            self._expire_mcp_evidence()
            # A process restart cannot prove how far an external file action got.
            # Keep its claim terminal and its existing journal available for inspection.
            self._db.execute(
                "UPDATE proactive_items SET summary=? WHERE id IN"
                " (SELECT item_id FROM watch_act_triggers WHERE status='claimed')",
                ("Routine interrupted. Check files and the task history before retrying.",),
            )
            self._db.execute(
                "UPDATE watch_act_triggers SET status='interrupted' WHERE status='claimed'"
            )
            self._db.execute(
                "UPDATE proactive_items SET summary=?,"
                " evidence_json=json_remove(evidence_json, '$.analysis_pending')"
                " WHERE summary='Scheduled task pending.'"
                " AND json_extract(evidence_json, '$.scheduled_analysis') = 1",
                ("Local task interrupted. Check for an existing report before retrying.",),
            )
            self._db.execute("UPDATE analysis_runs SET status='done' WHERE status='claimed'")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create_watch(
        self, *, name: str, kind: WatchKind, target: dict[str, Any], predicate: dict[str, Any],
        interval_s: int, level: WatchLevel = "off", status: WatchStatus = "proposed",
        instruction: str = "",
        review: tuple[str, str, str | None, str | None] | None = None,
        analysis: dict[str, Any] | None = None,
        read_grant: tuple[str, McpReadGrant] | None = None,
        state: WatchStatePatch | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """``state`` starts the watch's schedule in the same transaction."""
        watch_id, now = uuid.uuid4().hex, utc_now()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO watches (id, name, kind, target_json, predicate_json, interval_s,"
                " level, status, instruction, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    watch_id,
                    name,
                    kind,
                    _json(target),
                    _json(predicate),
                    interval_s,
                    level,
                    status,
                    instruction,
                    now,
                    now,
                ),
            )
            self._db.execute("INSERT INTO watch_state (watch_id) VALUES (?)", (watch_id,))
            self._update_state(watch_id, state or {})
            if review:
                if analysis:
                    self._db.execute(
                        "INSERT INTO scheduled_analysis(watch_id,spec_json) VALUES (?,?)",
                        (watch_id, _json(analysis)),
                    )
                self._db.execute(
                    "INSERT INTO watch_reviews VALUES (?, ?, ?, ?, ?)", (watch_id, *review)
                )
            if read_grant is not None:
                self._insert_read_grant(*read_grant, watch_id=watch_id)
            return self._watch(watch_id)

    def activate_mcp_watch(
        self,
        watch_id: str,
        review_token: str,
        level: WatchLevel,
        grant_id: str,
        grant: McpReadGrant,
    ) -> dict[str, Any] | None:
        """Activate exactly the reviewed proposal and its private read grant together."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                watch = self._watch(watch_id)
            except KeyError:
                return None
            if (
                watch["status"] != "proposed"
                or watch["kind"] != "mcp"
                or canonical_hash(watch) != review_token
            ):
                return None
            self._db.execute(
                "UPDATE watches SET status = 'active', level = ?, revision = revision + 1,"
                " updated_at = ? WHERE id = ?",
                (level, utc_now(), watch_id),
            )
            self._db.execute(
                "UPDATE watch_state SET next_check_at = NULL, paused_reason = NULL"
                " WHERE watch_id = ?",
                (watch_id,),
            )
            self._insert_read_grant(grant_id, grant, watch_id)
            return self._watch(watch_id)

    def _insert_read_grant(
        self, grant_id: str, grant: McpReadGrant, watch_id: str
    ) -> dict[str, Any]:
        row = self._db.execute(
            "INSERT INTO mcp_read_grants (id, watch_id, server_identity, tool_name,"
            " schema_hash, args_hash, arguments_json, destination, credential_generation,"
            " scope_hash, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
            (grant_id, watch_id, grant["server_identity"], grant["tool_name"],
             grant["schema_hash"], grant["args_hash"], _json(grant["arguments"]),
             grant["destination"], grant["credential_generation"], grant["scope_hash"], utc_now()),
        ).fetchone()  # fmt: skip
        return _row(row)

    def list_read_grants(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM mcp_read_grants WHERE revoked_at IS NULL ORDER BY created_at, rowid"
            ).fetchall()
        return [_row(row) for row in rows]

    def find_read_grant(self, watch_id: str, grant: McpReadGrant) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM mcp_read_grants WHERE revoked_at IS NULL AND watch_id = ?"
                " AND server_identity = ? AND tool_name = ? AND schema_hash = ? AND args_hash = ?"
                " AND credential_generation = ? AND scope_hash = ? ORDER BY rowid LIMIT 1",
                (
                    watch_id, grant["server_identity"], grant["tool_name"], grant["schema_hash"],
                    grant["args_hash"], grant["credential_generation"], grant["scope_hash"],
                ),
            ).fetchone()  # fmt: skip
        return _row(row) if row is not None else None

    def revoke_read_grant(self, grant_id: str, watches: dict[str, int]) -> list[str] | None:
        with self._lock, self._db:
            revoked = self._db.execute(
                "UPDATE mcp_read_grants SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (utc_now(), grant_id),
            ).rowcount
            if not revoked:
                return None
            return [
                watch_id for watch_id, revision in watches.items()
                if self._db.execute(
                    "UPDATE watch_state SET paused_reason = 'grant_revoked' WHERE watch_id = ?"
                    " AND EXISTS (SELECT 1 FROM watches WHERE id = ? AND revision = ?)",
                    (watch_id, watch_id, revision),
                ).rowcount
            ]  # fmt: skip

    def analysis(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT spec_json,approved_scope FROM scheduled_analysis WHERE watch_id=?",
                (watch_id,),
            ).fetchone()
            return _row(row) if row else None

    def activate_analysis(
        self, watch_id: str, token: str, scope: str, *,
        target: dict[str, Any] | None = None, state: WatchStatePatch | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """``target`` and ``state`` start its schedule at this approval."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            current = self._watch(watch_id)
            if current["status"] != "proposed" or canonical_hash(current) != token:
                raise ValueError("This task changed. Review it again.")
            self._db.execute(
                "UPDATE scheduled_analysis SET approved_scope=? WHERE watch_id=?", (scope, watch_id)
            )
            self._db.execute(
                "UPDATE watches SET status='active',updated_at=?,revision=revision+1,"
                "target_json=? WHERE id=?",
                (utc_now(), _json(current["target"] if target is None else target), watch_id),
            )
            self._update_state(watch_id, state or {})
            return self._watch(watch_id)

    def claim_analysis(self, item_id: str, now: datetime) -> bool:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT t.watch_id,t.last_started FROM scheduled_analysis t "
                "JOIN watches w ON w.id=t.watch_id JOIN proactive_items i ON w.id=i.watch_id "
                "WHERE i.id=? AND i.watch_revision=w.revision AND w.status='active' "
                "AND i.status='unread' AND t.approved_scope IS NOT NULL "
                "AND json_extract(i.evidence_json, '$.analysis_pending')=1",
                (item_id,),
            ).fetchone()
            if (
                not row
                or not self._db.execute(
                    "INSERT OR IGNORE INTO analysis_runs VALUES (?, 'claimed')", (item_id,)
                ).rowcount
            ):
                return False
            if (
                row["last_started"]
                and (now - datetime.fromisoformat(row["last_started"])).total_seconds() < 3600
            ):
                self._db.execute(
                    "UPDATE proactive_items SET summary='Skipped · hourly limit',"
                    " evidence_json=json_remove(evidence_json, '$.analysis_pending') WHERE id=?",
                    (item_id,),
                )
                self._db.execute(
                    "UPDATE analysis_runs SET status='done' WHERE item_id=?", (item_id,)
                )
                return False
            self._db.execute(
                "UPDATE scheduled_analysis SET last_started=? WHERE watch_id=?",
                (now.isoformat(), row["watch_id"]),
            )
            return True

    def finish_analysis(
        self, item_id: str, summary: str, *, chat_id: str | None = None, undo_key: str | None = None
    ) -> bool:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if not self._db.execute(
                "UPDATE analysis_runs SET status='done' WHERE item_id=? AND status='claimed'",
                (item_id,),
            ).rowcount:
                return False
            published = self._db.execute(
                "UPDATE proactive_items SET summary=?, chat_id=COALESCE(?,chat_id),"
                " evidence_json=json_set(json_remove(evidence_json, '$.analysis_pending'),"
                " '$.undo_key', ?) WHERE id=? AND status='unread' "
                "AND EXISTS (SELECT 1 FROM watches w WHERE w.id=proactive_items.watch_id "
                "AND w.status='active' AND w.revision=proactive_items.watch_revision)",
                (summary, chat_id, undo_key, item_id),
            )
            if published.rowcount:
                return True
            self._db.execute(
                "UPDATE proactive_items SET summary='Task cancelled before completion.',"
                " evidence_json=json_remove(evidence_json, '$.analysis_pending')"
                " WHERE id=? AND json_extract(evidence_json, '$.analysis_pending')=1",
                (item_id,),
            )
            return False

    def review(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM watch_reviews WHERE watch_id = ?", (watch_id,)
            ).fetchone()
            return dict(row) if row else None

    def discard_proposal(self, watch_id: str, token: str) -> None:
        """Decline cannot delete a watch already activated in another window."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                watch = self._watch(watch_id)
            except KeyError:
                raise ValueError("This proposal has already been resolved.") from None
            if watch["status"] != "proposed" or canonical_hash(watch) != token:
                raise ValueError("That proposal changed. Review it again.")
            self._db.execute("DELETE FROM watches WHERE id = ?", (watch_id,))

    def _watch(self, watch_id: str) -> dict[str, Any]:
        row = self._db.execute(_WATCH_SELECT + " WHERE w.id = ?", (watch_id,)).fetchone()
        if row is None:
            raise KeyError(watch_id)
        return _row(row)

    def get_watch(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            try:
                return self._watch(watch_id)
            except KeyError:
                return None

    def list_watches(self, status: WatchStatus | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                _WATCH_SELECT
                + " WHERE (? IS NULL OR w.status = ?) ORDER BY w.created_at DESC, w.rowid DESC",
                (status, status),
            ).fetchall()
        return [_row(row) for row in rows]

    def update_watch(
        self,
        watch_id: str,
        *,
        expected_revision: int | None = None,
        expected_version: int | None = None,
        approve: bool = False,
        state: WatchStatePatch | None = None,
        on_reset: WatchStatePatch | None = None,
        save_routine: bool = False,
        consume_review: tuple[str, str] | None = None,
        analysis_scope: str | None = None,
        new_read_grant: tuple[str, McpReadGrant] | None = None,
        **changes: Unpack[WatchPatch],
    ) -> dict[str, Any] | None:
        """Update a definition. Return None if it disappeared or is no longer the expected one.

        Only ``approve`` moves a proposal out of ``proposed``. ``state`` is written in the same
        transaction, and ``on_reset`` only when the edit restarts the check. A time watch restarts
        only for a new schedule: its label and urgency leave the next ring alone.
        """
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            current = self._db.execute(_WATCH_SELECT + " WHERE w.id = ?", (watch_id,)).fetchone()
            if (
                current is None
                or (expected_revision is not None and current["revision"] != expected_revision)
                or (expected_version is not None and current["version"] != expected_version)
                or (approve and current["status"] != "proposed")
            ):
                return None
            watch = _row(current)
            if (
                not approve
                and "status" in changes
                and ((watch["status"] == "proposed") != (changes["status"] == "proposed"))
            ):
                raise ValueError("Approve or discard the proposed watch first.")
            if consume_review:
                proposal_id, token = consume_review
                link = self._db.execute(
                    "SELECT original_hash FROM watch_reviews WHERE watch_id = ? AND replaces = ?",
                    (proposal_id, watch_id),
                ).fetchone()
                if not link:
                    raise ValueError("This proposal has already been resolved.")
                proposal = self._watch(proposal_id)
                if (
                    link[0] != canonical_hash(self._watch(watch_id))
                    or proposal["status"] != "proposed"
                    or canonical_hash(proposal) != token
                ):
                    raise ValueError("This automation changed. Request a fresh edit.")
                self._db.execute("DELETE FROM watches WHERE id = ?", (proposal_id,))
            fields = {
                key: changes.get(key)
                for key in WatchPatch.__annotations__
                if key in changes and watch[key] != changes.get(key)
            }
            redefined = fields.keys() & {"kind", "target", "predicate"}
            if watch["kind"] == "time" and "kind" not in fields:
                old, new = watch["target"], changes.get("target", watch["target"])
                rescheduled = {**old, "label": None} != {**new, "label": None}
                redefined &= {"predicate", *(("target",) if rescheduled else ())}
                reset = not save_routine and rescheduled
            else:
                reset = not save_routine and bool(redefined)
            revised = (
                save_routine
                or bool(redefined)
                or bool(fields.keys() & {"level", "instruction", "interval_s", "status"})
            )
            # Pausing invalidates outstanding work. Carry only an already approved
            # routine across a status change, never a staged rehearsal or a scope edit.
            keep_act = (
                not save_routine
                and watch["level"] == "act"
                and fields.keys() <= {"status", "name"}
                and "status" in fields
                and watch["status"] in {"active", "paused"}
                and fields["status"] in {"active", "paused"}
                and watch["approved_revision"] == watch["revision"]
            )
            if revised and not keep_act and fields.get("level", watch["level"]) == "act":
                fields["level"] = "suggest"
            json_fields = {"target", "predicate"}
            assignments: list[str] = []
            values: list[Any] = []
            for key, value in fields.items():
                column = f"{key}_json" if key in json_fields else key
                assignments.append(f"{column} = ?")
                values.append(_json(value) if key in json_fields else value)
            if new_read_grant:
                self._db.execute(
                    "UPDATE mcp_read_grants SET revoked_at=? WHERE watch_id=?"
                    " AND revoked_at IS NULL",
                    (utc_now(), watch_id),
                )
                self._insert_read_grant(*new_read_grant, watch_id=watch_id)
                self._db.execute(
                    "UPDATE watch_state SET paused_reason=NULL, next_check_at=NULL"
                    " WHERE watch_id=? AND paused_reason='grant_revoked'",
                    (watch_id,),
                )
            if not assignments and not revised:
                self._update_state(watch_id, state or {})
                return self._watch(watch_id)
            if revised:
                assignments.append("revision = revision + 1")
                # Delivery may still be queued when the definition changes. A claimed
                # worker owns its own completion, but no worker will finish these rows.
                self._db.execute(
                    "UPDATE proactive_items SET summary='Task cancelled before starting.',"
                    " evidence_json=json_remove(evidence_json, '$.analysis_pending')"
                    " WHERE watch_id=? AND json_extract(evidence_json, '$.analysis_pending')=1"
                    " AND NOT EXISTS (SELECT 1 FROM analysis_runs"
                    " WHERE item_id=proactive_items.id)",
                    (watch_id,),
                )
                if keep_act:
                    self._db.execute(
                        "UPDATE watch_act_approvals SET revision = revision + 1"
                        " WHERE watch_id = ? AND approved = 1 AND revision = ?",
                        (watch_id, watch["revision"]),
                    )
                    self._db.execute(
                        "DELETE FROM watch_act_approvals WHERE watch_id = ? AND approved = 0",
                        (watch_id,),
                    )
                else:
                    self._db.execute(
                        "DELETE FROM watch_act_approvals WHERE watch_id = ?", (watch_id,)
                    )
                self._db.execute(
                    "DELETE FROM watch_act_triggers WHERE watch_id = ? AND status = 'pending'",
                    (watch_id,),
                )
            query = ", ".join([*assignments, "updated_at = ?"])
            self._db.execute(
                f"UPDATE watches SET {query} WHERE id = ?",  # noqa: S608 - fixed column names
                (*values, utc_now(), watch_id),
            )
            if reset:
                self._db.execute(
                    "UPDATE watch_state SET cursor_json = 'null', last_fingerprint = NULL,"
                    " last_checked_at = NULL, next_check_at = NULL, last_matched_at = NULL,"
                    " last_notified_at = NULL, consecutive_matches = 0, consecutive_dismissals = 0,"
                    " paused_reason = NULL, error_count = 0 WHERE watch_id = ?", (watch_id,),
                )  # fmt: skip
            elif fields.keys() & {"interval_s", "status"}:
                # A hold stays: only a resume that checked its cause clears it, through ``state``.
                self._db.execute(
                    "UPDATE watch_state SET next_check_at = NULL WHERE watch_id = ?", (watch_id,)
                )
            if analysis_scope is not None:
                self._db.execute(
                    "UPDATE scheduled_analysis SET approved_scope=? WHERE watch_id=?",
                    (analysis_scope, watch_id),
                )
            if reset:
                self._update_state(watch_id, on_reset or {})
            self._update_state(watch_id, state or {})
            return self._watch(watch_id)

    def save_rehearsal(
        self, watch_id: str, revision: int, dry_run_hash: str, policy_hash: str | None = None
    ) -> bool:
        """Stage the displayed rehearsal for this exact watch definition."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT predicate_json FROM watches WHERE id = ? AND revision = ?",
                (watch_id, revision),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "INSERT OR REPLACE INTO watch_act_approvals VALUES (?, 0, ?, ?, ?, ?)",
                (
                    watch_id,
                    revision,
                    dry_run_hash,
                    canonical_hash(json.loads(row["predicate_json"]).get("routine")),
                    policy_hash,
                ),
            )
            return True

    def approve_act(
        self, watch_id: str, *, revision: int | None = None, dry_run_hash: str | None = None
    ) -> dict[str, Any] | None:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT w.revision, w.predicate_json, a.dry_run_hash, a.routine_hash, a.policy_hash"
                " FROM watches w JOIN watch_act_approvals a ON a.watch_id = w.id"
                " JOIN watch_state s ON s.watch_id = w.id"
                " WHERE w.id = ? AND w.revision = a.revision AND a.approved = 0"
                " AND w.status = 'active' AND s.paused_reason IS NULL",
                (watch_id,),
            ).fetchone()
            if row is None or (
                (revision is not None and revision != row["revision"])
                or (dry_run_hash is not None and dry_run_hash != row["dry_run_hash"])
                or canonical_hash(json.loads(row["predicate_json"]).get("routine"))
                != row["routine_hash"]
            ):
                return None
            self._db.execute(
                "UPDATE watches SET level = 'act', revision = revision + 1,"
                " updated_at = ? WHERE id = ?",
                (utc_now(), watch_id),
            )
            self._db.execute("DELETE FROM watch_act_approvals WHERE watch_id = ?", (watch_id,))
            self._db.execute(
                "INSERT INTO watch_act_approvals VALUES (?, 1, ?, ?, ?, ?)",
                (
                    watch_id,
                    row["revision"] + 1,
                    row["dry_run_hash"],
                    row["routine_hash"],
                    row["policy_hash"],
                ),
            )
            self._db.execute(
                "DELETE FROM watch_act_triggers WHERE watch_id = ? AND status = 'pending'",
                (watch_id,),
            )
            self._update_state(watch_id, {"next_check_at": None})
            return self._watch(watch_id)

    def delete_watch(
        self,
        watch_id: str,
        *,
        expected_version: int | None = None,
        expected_revision: int | None = None,
    ) -> bool:
        """Delete a watch. Raises ``WatchConflict`` when it is not the one the user was shown."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current = self._watch(watch_id)
            except KeyError:
                return False
            if (expected_version is not None and current["version"] != expected_version) or (
                expected_revision is not None and current["revision"] != expected_revision
            ):
                raise WatchConflict("The watch changed since it was shown.", current)
            return self._db.execute("DELETE FROM watches WHERE id = ?", (watch_id,)).rowcount > 0

    def capacity(self) -> tuple[int, int]:
        """How many watches are in use, and how many one-time reminders are finished."""
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(s.paused_reason = 'completed'), 0) AS done"
                " FROM watches w JOIN watch_state s ON s.watch_id = w.id"
            ).fetchone()
        return row["total"] - row["done"], row["done"]

    def get_state(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM watch_state WHERE watch_id = ?", (watch_id,)
            ).fetchone()
        return _row(row) if row is not None else None

    def _update_state(self, watch_id: str, state: WatchStatePatch) -> bool:
        assignments: list[str] = []
        values: list[Any] = []
        for key in WatchStatePatch.__annotations__:
            if key not in state:
                continue
            value = state.get(key)
            column = key
            if key == "cursor":
                column, value = "cursor_json", _json(value)
            elif key.endswith("_at") and value is not None:
                value = _timestamp(value)
            assignments.append(f"{column} = ?")
            values.append(value)
        if not assignments:
            return True
        query = ", ".join(assignments)
        return (
            self._db.execute(
                f"UPDATE watch_state SET {query} WHERE watch_id = ?",  # noqa: S608 - fixed columns
                (*values, watch_id),
            ).rowcount
            > 0
        )

    def update_state(
        self,
        watch_id: str,
        *,
        expected_revision: int | None = None,
        require_active: bool = False,
        **state: Unpack[WatchStatePatch],
    ) -> bool:
        with self._lock, self._db:
            if expected_revision is not None or require_active:
                row = self._db.execute(
                    "SELECT 1 FROM watches JOIN watch_state s ON s.watch_id = watches.id"
                    " WHERE id = ? AND (? IS NULL OR revision = ?)"
                    " AND (NOT ? OR (status = 'active' AND s.paused_reason IS NULL))",
                    (watch_id, expected_revision, expected_revision, require_active),
                ).fetchone()
                if row is None:
                    return False
            return self._update_state(watch_id, state)

    def commit_check(
        self,
        watch_id: str,
        revision: int,
        *,
        state: WatchStatePatch,
        item: NewItem | None = None,
        act_triggers: list[tuple[str, dict[str, Any]]] | None = None,
        once: bool = False,
    ) -> dict[str, Any] | None:
        """Atomically persist progress, the notice and its pending Act triggers. ``once`` keeps
        a notice about something watches share to one for all of them."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            watch = self._db.execute(
                "SELECT 1 FROM watches w JOIN watch_state s ON s.watch_id = w.id"
                " WHERE w.id = ? AND revision = ? AND status = 'active' AND level <> 'off'"
                " AND paused_reason IS NULL",
                (watch_id, revision),
            ).fetchone()
            if watch is None:
                return None
            if item is not None and "last_fingerprint" not in state:
                state = {**state, "last_fingerprint": item["fingerprint"]}
            self._update_state(watch_id, state)
            if item is None:
                return None
            if (
                state.get("paused_reason") == "completed"
                and self._db.execute(
                    "SELECT 1 FROM proactive_items WHERE watch_id = ? AND fingerprint = ?",
                    (watch_id, item["fingerprint"]),
                ).fetchone()
            ):
                return None  # this one-shot already fired before its definition was edited
            if (
                once
                and self._db.execute(
                    "SELECT 1 FROM proactive_items WHERE fingerprint = ?", (item["fingerprint"],)
                ).fetchone()
            ):
                return None  # another watch said it
            row = self._insert_item(watch_id, revision, item)
            if row is not None and act_triggers:
                self._db.executemany(
                    "INSERT INTO watch_act_triggers (watch_id, fingerprint, item_id, evidence_json)"
                    " VALUES (?, ?, ?, ?) ON CONFLICT(watch_id, fingerprint) DO NOTHING",
                    [(watch_id, fp, row["id"], _json(evidence)) for fp, evidence in act_triggers],
                )
            return _row(row) if row is not None else None

    def _insert_item(
        self, watch_id: str, revision: int, item: NewItem, chat_id: str | None = None
    ) -> sqlite3.Row | None:
        return self._db.execute(
            "INSERT INTO proactive_items (id, watch_id, watch_revision, fingerprint, urgency,"
            " title, summary, evidence_json, source_label, suggested_action, created_at, chat_id,"
            " pending_interrupt, held_quiet, wait_reason)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(watch_id, watch_revision, fingerprint) DO NOTHING RETURNING *",
            (
                uuid.uuid4().hex,
                watch_id,
                revision,
                item["fingerprint"],
                item.get("urgency", "normal"),
                item["title"],
                item["summary"],
                _json(item.get("evidence", {})),
                item["source_label"],
                item.get("suggested_action", ""),
                utc_now(),
                chat_id,
                item.get("pending_interrupt", False),
                item.get("held_quiet", False),
                item.get("wait_reason") or None,
            ),
        ).fetchone()

    def update_summary(self, item_id: str, summary: str) -> bool:
        with self._lock, self._db:
            return bool(self._db.execute(
                "UPDATE proactive_items SET summary = ? WHERE id = ?", (summary, item_id)
            ).rowcount)  # fmt: skip

    def pending_interrupts(self, offered_before: str | None = None) -> list[dict[str, Any]]:
        """Notices still waiting to be shown, oldest first. One whose watch was paused, changed or
        removed since stays in the inbox without ringing. ``offered_before`` leaves out those
        handed to the companion at or after that time, whose confirmation may still come."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM proactive_items WHERE pending_interrupt = 1 AND status = 'unread'"  # noqa: S608
                " AND (offered_at IS NULL OR ? IS NULL OR offered_at < ?) AND "
                + _RINGABLE + " ORDER BY created_at, rowid",
                (offered_before, offered_before),
            ).fetchall()  # fmt: skip
        return [_row(row) for row in rows]

    def take_pending_interrupt(self, item_id: str) -> bool:
        with self._lock, self._db:
            return bool(self._db.execute(
                "UPDATE proactive_items SET pending_interrupt = 0, held_quiet = 0 WHERE id = ?"  # noqa: S608
                " AND pending_interrupt = 1 AND status = 'unread' AND " + _RINGABLE, (item_id,),
            ).rowcount)  # fmt: skip

    def offer_interrupt(self, item_id: str, now: str, offered_before: str) -> bool:
        """Hand a notice to the companion. It stays pending until ``present_items``, and only one
        caller can hand it over at a time."""
        with self._lock, self._db:
            return bool(self._db.execute(
                "UPDATE proactive_items SET pending_interrupt = 1, held_quiet = 0, offered_at = ?"  # noqa: S608
                " WHERE id = ? AND status = 'unread' AND presented_at IS NULL"
                " AND (offered_at IS NULL OR offered_at < ?) AND " + _RINGABLE,
                (now, item_id, offered_before),
            ).rowcount)  # fmt: skip

    def forget_offers(self) -> None:
        """A companion that just connected has shown nothing: hand every open notice over again."""
        with self._lock, self._db:
            self._db.execute(
                "UPDATE proactive_items SET offered_at = NULL WHERE pending_interrupt = 1"
            )

    def offers_open(self) -> int:
        """Ordinary notices handed over and not confirmed yet: they count against the budget."""
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM proactive_items"  # noqa: S608
                " WHERE pending_interrupt = 1 AND offered_at IS NOT NULL AND status = 'unread'"
                " AND watch_id IN (SELECT id FROM watches WHERE kind <> 'time') AND " + _RINGABLE
            ).fetchone()
        return int(row[0])

    def present_items(self, item_ids: list[str], now: str) -> list[dict[str, Any]]:
        """Record that the user was shown these notices. Returns the ones confirmed just now."""
        with self._lock, self._db:
            return [
                _row(row)
                for item_id in item_ids
                for row in self._db.execute(
                    "UPDATE proactive_items SET presented_at = ?, pending_interrupt = 0,"  # noqa: S608
                    " held_quiet = 0 WHERE id = ? AND presented_at IS NULL"
                    " AND status = 'unread' AND pending_interrupt = 1 AND offered_at IS NOT NULL"
                    " AND " + _RINGABLE + " RETURNING *",
                    (now, item_id),
                )
            ]

    def drop_pending(self, item_ids: list[str] | None = None) -> None:
        """Let notices wait in the inbox for good: these, or every one (None)."""
        with self._lock, self._db:
            if item_ids is None:
                self._db.execute("UPDATE proactive_items SET pending_interrupt = 0")
            else:
                self._db.executemany(
                    "UPDATE proactive_items SET pending_interrupt = 0 WHERE id = ?",
                    [(item_id,) for item_id in item_ids],
                )

    def charge_interrupt(self, item_id: str, day: str) -> bool:
        """Count one shown notice against its day's budget, once."""
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM interrupt_charges WHERE day_str < date(?, '-7 days')", (day,)
            )
            return bool(self._db.execute(
                "INSERT INTO interrupt_charges (item_id, day_str) VALUES (?, ?)"
                " ON CONFLICT(item_id) DO NOTHING", (item_id, day),
            ).rowcount)  # fmt: skip

    def interrupts_on(self, day: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM interrupt_charges WHERE day_str = ?", (day,)
            ).fetchone()
        return int(row[0])

    def _wake_snoozes(self, now: str) -> int:
        """Return notices whose snooze ended to the inbox, waiting to ring again."""
        return self._db.execute(
            "UPDATE proactive_items SET status = 'unread', snooze_until = NULL,"
            " pending_interrupt = 1, offered_at = NULL, presented_at = NULL"
            " WHERE status = 'snoozed' AND snooze_until <= ?",
            (now,),
        ).rowcount

    def wake_snoozes(self, now: str) -> int:
        with self._lock, self._db:
            return self._wake_snoozes(_timestamp(now))

    def prune_items(self, before: str) -> int:
        """Forget notices the user finished with before a date. Reports with Undo, notices with an
        open question and those an approved routine ran for are kept."""
        with self._lock, self._db:
            return self._db.execute(
                "DELETE FROM proactive_items WHERE status IN ('read','opened','dismissed')"
                " AND created_at < ?"
                " AND json_extract(evidence_json, '$.undo_key') IS NULL"
                " AND id NOT IN (SELECT item_id FROM watch_act_triggers)"
                " AND id NOT IN (SELECT item_id FROM ask_later_items WHERE item_id IS NOT NULL)",
                (_timestamp(before),),
            ).rowcount

    def release_quiet_items(self) -> list[str]:
        with self._lock, self._db:
            return [row["id"] for row in self._db.execute(
                "UPDATE proactive_items SET held_quiet = 0 WHERE held_quiet = 1"
                " AND status = 'unread' RETURNING id"
            )]  # fmt: skip

    def pending_act(self, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT i.*, t.fingerprint AS act_fingerprint, t.evidence_json AS act_evidence_json"
                " FROM watch_act_triggers t JOIN proactive_items i ON i.id = t.item_id"
                " JOIN watches w ON w.id = t.watch_id JOIN watch_state s ON s.watch_id = w.id"
                " WHERE t.status = 'pending' AND i.watch_revision = w.revision"
                " AND w.status = 'active' AND w.level = 'act'"
                " AND (s.paused_reason IS NULL OR (s.paused_reason = 'completed'"
                " AND w.kind = 'time' AND json_extract(i.evidence_json, '$.one_shot') = 1))"
                " ORDER BY t.rowid LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row(row) for row in rows]

    def claim_act(self, watch_id: str, revision: int, fingerprint: str, item_id: str) -> bool:
        """Reserve the trigger before running tools so it cannot replay on restart."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            current = self._db.execute(
                "SELECT 1 FROM watches w JOIN watch_state s ON s.watch_id = w.id"
                " JOIN watch_act_approvals a ON a.watch_id = w.id AND a.approved = 1"
                " JOIN proactive_items i ON i.watch_id = w.id"
                " WHERE w.id = ? AND w.revision = ? AND a.revision = w.revision"
                " AND w.status = 'active' AND w.level = 'act'"
                " AND (s.paused_reason IS NULL OR (s.paused_reason = 'completed'"
                " AND w.kind = 'time' AND json_extract(i.evidence_json, '$.one_shot') = 1))"
                " AND i.id = ? AND i.watch_revision = w.revision",
                (watch_id, revision, item_id),
            ).fetchone()
            if current is None:
                return False
            self._db.execute(
                "INSERT INTO watch_act_triggers (watch_id, fingerprint, item_id, evidence_json)"
                " VALUES (?, ?, ?, '{}') ON CONFLICT(watch_id, fingerprint) DO NOTHING",
                (watch_id, fingerprint, item_id),
            )
            return (
                self._db.execute(
                    "UPDATE watch_act_triggers SET status = 'claimed' WHERE watch_id = ?"
                    " AND fingerprint = ? AND item_id = ? AND status = 'pending'",
                    (watch_id, fingerprint, item_id),
                ).rowcount
                == 1
            )

    def finish_act(
        self, watch_id: str, fingerprint: str, item_id: str, *, deferred: bool = False
    ) -> None:
        with self._lock, self._db:
            if deferred:
                self._db.execute(
                    "UPDATE watch_act_triggers SET status = 'pending' WHERE watch_id = ?"
                    " AND fingerprint = ? AND item_id = ? AND status = 'claimed'",
                    (watch_id, fingerprint, item_id),
                )
            else:
                self._db.execute(
                    "UPDATE watch_act_triggers SET status = 'done', evidence_json = '{}'"
                    " WHERE watch_id = ? AND fingerprint = ? AND item_id = ?",
                    (watch_id, fingerprint, item_id),
                )

    def record_routine_result(
        self, watch_id: str, revision: int, chat_id: str, item: NewItem
    ) -> None:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            if self._db.execute("SELECT 1 FROM watches WHERE id = ?", (watch_id,)).fetchone():
                self._insert_item(watch_id, revision, item, chat_id)

    def queue_ask_later(
        self, watch: dict[str, Any], item_id: str, draft: AskLaterDraft, now: str, expires: str
    ) -> str | None:
        routine_hash = canonical_hash(watch["predicate"].get("routine"))
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT w.predicate_json FROM watches w JOIN proactive_items i ON i.watch_id = w.id"
                " WHERE i.id = ? AND w.id = ? AND w.revision = ? AND i.watch_revision = w.revision"
                " AND w.status = 'active' AND i.status <> 'dismissed'",
                (item_id, watch["id"], watch["revision"]),
            ).fetchone()
            if row is None or canonical_hash(json.loads(row["predicate_json"]).get("routine")) != (
                routine_hash
            ):
                return None
            frozen = _json(draft["arguments"])
            duplicate = self._db.execute(
                "SELECT 1 FROM ask_later_items WHERE item_id = ? AND tool_name = ?"
                " AND arguments_json = ?",
                (item_id, draft["tool_name"], frozen),
            ).fetchone()
            if duplicate:
                return None
            key = uuid.uuid4().hex
            self._db.execute(
                "INSERT INTO ask_later_items"
                " (id, item_id, watch_id, watch_revision, routine_hash, tool_name, arguments_json,"
                " preview, risk, reason, expires_at, created_at, source_version)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    item_id,
                    watch["id"],
                    watch["revision"],
                    routine_hash,
                    draft["tool_name"],
                    frozen,
                    draft["preview"],
                    draft["risk"],
                    draft["reason"],
                    expires,
                    now,
                    draft.get("source_version"),
                ),
            )
            return key

    def list_ask_later(self, now: str, item_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM ask_later_items WHERE status = 'pending' AND expires_at > ?"
                " AND (? IS NULL OR item_id = ?) ORDER BY created_at DESC, rowid DESC",
                (now, item_id, item_id),
            ).fetchall()
        return [_row(row) for row in rows if self.eligible_ask_later(row["id"], now)]

    def eligible_ask_later(
        self,
        key: str,
        now: str,
        *,
        state: Literal["pending", "running"] = "pending",
        claim: bool = False,
    ) -> dict[str, Any] | None:
        """Read or atomically claim an unexpired approval for the same watch definition."""
        with self._lock, self._db:
            if claim:
                self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(_ASK_LATER_WATCH, (key, state, now)).fetchone()
            if row is None or row["watch_revision"] != row["current_revision"]:
                return None
            current_routine = json.loads(row["current_predicate"]).get("routine")
            if row["routine_hash"] != canonical_hash(current_routine):
                return None
            if claim:
                self._db.execute(
                    "UPDATE ask_later_items SET status = 'running' WHERE id = ?", (key,)
                )
            return _row(row)

    def release_ask_later(self, key: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE ask_later_items SET status = 'pending' WHERE id = ? AND status = 'running'",
                (key,),
            )

    def resolve_ask_later(self, key: str, status: Literal["ran", "dismissed"], now: str) -> bool:
        previous = "running" if status == "ran" else "pending"
        with self._lock, self._db:
            return (
                self._db.execute(
                    "UPDATE ask_later_items SET status = ?, resolved_at = ?"
                    " WHERE id = ? AND status = ?",
                    (status, now, key, previous),
                ).rowcount
                == 1
            )

    def latest_evidence(self, watch_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT evidence_json FROM proactive_items WHERE watch_id = ?"
                " AND COALESCE(json_extract(evidence_json, '$.outcome'), '')"
                " NOT IN ('stopped midway', 'ask_later')"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (watch_id,),
            ).fetchone()
        return None if row is None else json.loads(row["evidence_json"])

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock, self._db:
            self._expire_mcp_evidence(item_id)
            row = self._db.execute(
                "SELECT * FROM proactive_items WHERE id = ?", (item_id,)
            ).fetchone()
        return _row(row) if row is not None else None

    def _expire_mcp_evidence(self, item_id: str | None = None) -> None:
        cutoff = (datetime.now(UTC) - MCP_EVIDENCE_RETENTION).isoformat(timespec="seconds")
        rows = self._db.execute(
            "SELECT id, evidence_json FROM proactive_items WHERE source_label LIKE 'MCP %'"
            " AND created_at <= ? AND (? IS NULL OR id = ?)"
            " AND COALESCE(json_extract(evidence_json, '$.expired'), 0) = 0",
            (cutoff, item_id, item_id),
        ).fetchall()
        for row in rows:
            evidence = json.loads(row["evidence_json"])
            for field in ("excerpt", "lines"):
                evidence.pop(field, None)
            for item in evidence.get("items", []):
                if isinstance(item, dict):
                    item.pop("text", None)
            evidence["expired"] = True
            self._db.execute(
                "UPDATE proactive_items SET summary = '', evidence_json = ? WHERE id = ?",
                (_json(evidence), row["id"]),
            )

    def list_inbox(
        self, *, status: ItemStatus | None = None, watch_id: str | None = None, limit: int = 50,
        now: str | None = None, before: str | None = None,
    ) -> list[dict[str, Any]]:  # fmt: skip
        """List inbox items, newest first, returning expired snoozes to unread status. ``before``
        is the id of the last item of the page already shown."""
        now = _timestamp(now) if now is not None else utc_now()
        with self._lock, self._db:
            self._wake_snoozes(now)
            rows = self._db.execute(
                "SELECT * FROM proactive_items WHERE (? IS NULL OR watch_id = ?) AND"
                " (status = ? OR (? IS NULL AND status IN ('unread','read','opened')))"
                " AND (? IS NULL OR (created_at, rowid) <"
                " (SELECT created_at, rowid FROM proactive_items WHERE id = ?))"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (watch_id, watch_id, status, status, before, before, max(0, limit)),
            ).fetchall()
        return [_row(row) for row in rows]

    def unread_count(self, now: str | None = None) -> int:
        """Unread inbox items, counting snoozes that have ended as unread again."""
        now = _timestamp(now) if now is not None else utc_now()
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM proactive_items WHERE status = 'unread'"
                " OR (status = 'snoozed' AND snooze_until <= ?)",
                (now,),
            ).fetchone()
        return int(row[0])

    def snooze(self, item_id: str, until: str) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "UPDATE proactive_items SET status = 'snoozed', snooze_until = ?,"
                " pending_interrupt = 0, held_quiet = 0 WHERE id = ?"
                " AND status IN ('unread','read','opened','snoozed') RETURNING watch_id",
                (_timestamp(until), item_id),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE watch_state SET snoozes = snoozes + 1 WHERE watch_id = ?",
                (row["watch_id"],),
            )
            return True

    def mark_read(self, item_id: str) -> bool:
        with self._lock, self._db:
            return (
                self._db.execute(
                    "UPDATE proactive_items SET status = 'read', pending_interrupt = 0,"
                    " held_quiet = 0 WHERE id = ? AND status = 'unread'",
                    (item_id,),
                ).rowcount
                > 0
            )

    def dismiss(self, item_id: str) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "UPDATE proactive_items SET status = 'dismissed', snooze_until = NULL,"
                " pending_interrupt = 0, held_quiet = 0 WHERE id = ?"
                " AND status <> 'dismissed' RETURNING watch_id",
                (item_id,),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE watch_state SET consecutive_dismissals = consecutive_dismissals + 1,"
                " dismissals = dismissals + 1"
                " WHERE watch_id = ?",
                (row["watch_id"],),
            )
            return True

    def mark_opened(
        self, item_id: str, chat_id: str, *, previous_chat_id: str | None = None
    ) -> bool:
        with self._lock, self._db:
            row = self._db.execute(
                "UPDATE proactive_items SET status = 'opened', chat_id = ?, snooze_until = NULL,"
                " pending_interrupt = 0, held_quiet = 0 WHERE id = ?"
                " AND (status IN ('unread','read','snoozed')"
                " OR (status = 'opened' AND chat_id = ?))"
                " RETURNING watch_id",
                (chat_id, item_id, previous_chat_id or chat_id),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE watch_state SET consecutive_dismissals = 0, opens = opens + 1"
                " WHERE watch_id = ?",
                (row["watch_id"],),
            )
            return True

    def record_routine_use(
        self, tool_name: str, normalized_target: str, day_str: str | None = None
    ) -> bool:
        """Return True once, at three uses across at least two different local dates."""
        day = date.fromisoformat(day_str) if day_str is not None else date.today()
        day_str = day.isoformat()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO routine_counts (tool_name, normalized_target, day_str, count)"
                " VALUES (?, ?, ?, 1) ON CONFLICT(tool_name, normalized_target, day_str)"
                " DO UPDATE SET count = count + 1",
                (tool_name, normalized_target, day_str),
            )
            count, days, proposed = self._db.execute(
                "SELECT SUM(count), COUNT(*), MAX(proposed_at) FROM routine_counts"
                " WHERE tool_name = ? AND normalized_target = ?",
                (tool_name, normalized_target),
            ).fetchone()
            if count < 3 or days < 2 or proposed is not None:
                return False
            self._db.execute(
                "UPDATE routine_counts SET proposed_at = ? WHERE tool_name = ?"
                " AND normalized_target = ? AND day_str = ?",
                (utc_now(), tool_name, normalized_target, day_str),
            )
            return True
