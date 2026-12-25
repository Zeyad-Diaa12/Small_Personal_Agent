"""The preview uninstaller only removes selected SPA-owned local data."""

import re
from pathlib import Path

import pytest
from spa_core.storage.preview_cleanup import (
    CATEGORIES,
    lock_core,
    managed_files,
    remove_preview_data,
)

REPO = Path(__file__).resolve().parents[4]


def _put(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("test", encoding="utf-8")
    return path


def test_selected_categories_leave_other_data(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    model = _put(core / "models" / "starter.gguf")
    partial = _put(core / "models" / ".partial")
    chat = _put(core / "chats.db")
    wal = _put(core / "chats.db-wal")
    setting = _put(core / "config.json")
    skill = _put(core / "skills" / "writing" / "SKILL.md")
    profile = _put(local / "dev.spa.companion" / "Cache" / "entry")
    external = _put(tmp_path / "my models" / "custom.gguf")

    remove_preview_data(local, roaming, {"models"})
    assert not model.exists() and not partial.exists()
    assert all(p.exists() for p in (chat, wal, setting, skill, profile, external))
    remove_preview_data(local, roaming, {"history", "preferences"})
    assert not core.exists() and not profile.exists() and external.is_file()


def test_every_log_file_goes_with_the_history(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    names = (
        "audit.jsonl",
        "audit.1.jsonl",
        "audit.2.jsonl",
        "audit.3.jsonl",
        "audit.jsonl.tmp",
        "audit.1.jsonl.new",
        "llama-server.log",
        "llama-server-gpu.log",
        "llama-server-crash.log",
    )
    logs = [_put(core / name) for name in names]
    remove_preview_data(local, roaming, {"history"})
    assert not any(p.exists() for p in logs)


def test_browser_sign_ins_and_speed_test_results_are_removed(tmp_path: Path) -> None:
    """SPA's browser profile holds the user's sign-ins and cookies (ADR-0040); it goes with
    the settings and keys. The speed test's results go with the models (2026-12-05)."""
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    cookies = _put(core / "browser" / "Default" / "Cookies")
    # Each browser the user may choose has its own profile (ADR-0042).
    others = [
        _put(core / name / "Default" / "Cookies") for name in ("browser-chrome", "browser-brave")
    ]
    speed = _put(core / "performance.json")
    speed_log = _put(core / "speed-test.log")
    remove_preview_data(local, roaming, {"models"})
    assert not speed.exists() and not speed_log.exists() and cookies.exists()
    remove_preview_data(local, roaming, {"preferences"})
    assert not cookies.exists() and not any(p.exists() for p in others)
    remove_preview_data(local, roaming, set(CATEGORIES))
    assert not core.exists()


def test_the_agent_profile_goes_with_the_preferences(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    kept = [_put(local / "SPA" / name) for name in ("web_profile.bin", "web_profile.tmp")]
    remove_preview_data(local, roaming, {"models", "history"})
    assert all(p.exists() for p in kept)
    remove_preview_data(local, roaming, {"preferences"})
    assert not any(p.exists() for p in kept)


def test_automations_and_learned_steps_go_with_the_history(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    names = ("watches.db", "watches.db-wal", "watches.db-shm", "reflexes.json", ".reflexes-a1.tmp")
    history = [_put(core / name) for name in names]
    shortcuts = _put(core / "shortcuts.json")
    remove_preview_data(local, roaming, {"models", "preferences"})
    assert all(p.exists() for p in history) and not shortcuts.exists()
    remove_preview_data(local, roaming, {"history"})
    assert not core.exists()


def test_a_save_that_was_cut_off_leaves_nothing(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    for name in ("connection.tmp", "secrets.tmp", "performance.tmp", "shortcuts.json.tmp",
                 "tmpab12cd34.tmp"):  # fmt: skip
        _put(core / name)
    remove_preview_data(local, roaming, set(CATEGORIES))
    assert not core.exists()


def test_everything_a_real_core_writes_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list of files is kept by hand, so the stores themselves say when one is missing."""
    from spa_core.app import Application

    local, roaming = tmp_path / "local", tmp_path / "roaming"
    core = local / "SPA"
    core.mkdir(parents=True)
    monkeypatch.setenv("SPA_DATA_DIR", str(core))
    app = Application(core)
    app.reflexes._save()
    app.memory.close()
    app.chats.close()
    app.watch_store.close()
    assert {"config.json", "chats.db", "memory.db", "watches.db", "reflexes.json"} <= {
        p.name for p in core.iterdir()
    }
    remove_preview_data(local, roaming, set(CATEGORIES))
    assert not core.exists()


def test_every_file_named_in_the_code_belongs_to_a_choice(tmp_path: Path) -> None:
    """A new store or shell file that nobody added to the uninstaller fails here."""
    python = (REPO / "packages/spa-core/src/spa_core").rglob("*.py")
    shell = (REPO / "companion/src-tauri/src").glob("*.rs")
    named = {
        name
        for file in python
        for name in re.findall(
            r'(?:\bfolder|data_dir\(\)|_log_dir) / "([\w.-]+)"', file.read_text(encoding="utf-8")
        )
    } | {
        name
        for file in shell
        for name in re.findall(r'data_dir\(\)\s*\.join\("([\w.-]+)"\)', file.read_text("utf-8"))
    }
    assert {"watches.db", "shortcuts.json", "runtime"} <= named
    known = {path.name for path in managed_files(tmp_path, set(CATEGORIES))}
    # Not in SPA's data folder: files of one skill, of a model's folder, and the lock itself.
    elsewhere = {"SKILL.md", ".importing", "core.lock"}
    assert named - known - elsewhere == set()


def test_remove_all_preserves_unknown_files_and_other_apps(tmp_path: Path) -> None:
    local, roaming = tmp_path / "local", tmp_path / "roaming"
    user_file = _put(local / "SPA" / "my-document.txt")
    other = _put(local / "other-app" / "data.txt")
    setting = _put(local / "SPA" / "config.invalid-ab12cd34.json")
    preferences = _put(roaming / "dev.spa.companion" / "prefs")
    remove_preview_data(local, roaming, set(CATEGORIES))
    assert user_file.is_file() and other.is_file()
    assert not setting.exists() and not preferences.exists()


def test_skip_linked_model_root(tmp_path: Path) -> None:
    local = tmp_path / "local"
    folder = local / "SPA"
    file = _put(tmp_path / "external" / "keep.gguf")
    folder.mkdir(parents=True)
    try:
        (folder / "models").symlink_to(file.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Symbolic links require permissions on this Windows account")
    with pytest.raises(OSError, match="redirected"):
        remove_preview_data(local, tmp_path / "roaming", {"models"})
    assert file.is_file()


def test_active_core_blocks_purge(tmp_path: Path) -> None:
    local = tmp_path / "local"
    target = _put(local / "SPA" / "config.json")
    with lock_core(target.parent), pytest.raises(OSError, match="Close all SPA"):
        remove_preview_data(local, tmp_path / "roaming", {"preferences"})
    assert target.is_file()
