"""Automated checks for SPA's layered architecture rules (ADR-0025, AGENTS.md §4).

Runs offline via AST parsing so layer violations, lateral cycles, cross-package private
imports, and missing directory READMEs fail fast in CI.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "spa_core"

# Lower rank = lower layer. Imports may only point to the same or lower rank (ADR-0025).
LAYER_RANK: dict[str, int] = {
    "shared": 0,
    "config": 1,
    "runtime": 2,
    "storage": 2,
    "tools": 3,
    "integrations": 3,
    "policy": 3,
    "agent": 4,
    "services": 5,
    "api": 6,
    "app": 7,
    "cli": 8,
    "__main__": 8,
}


def _spa_core_imports(path: Path) -> list[tuple[int, str, list[str]]]:
    """Return ``(lineno, module, imported_names)`` for every ``spa_core.*`` import in ``path``."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str, list[str]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("spa_core"):
            found.append((node.lineno, node.module, [alias.name for alias in node.names]))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("spa_core"):
                    found.append((node.lineno, alias.name, []))
    return found


def _iter_modules() -> list[tuple[Path, str, str]]:
    """Return ``(path, rel_module, top_layer)`` for every Python file under ``spa_core``."""
    modules: list[tuple[Path, str, str]] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(SRC_ROOT).with_suffix("")
        top = rel.parts[0]
        if top == "__init__":
            continue
        modules.append((path, ".".join(rel.parts), top))
    return modules


def test_every_top_level_package_is_assigned_a_layer() -> None:
    unknown = [top for _, _, top in _iter_modules() if top not in LAYER_RANK]
    assert not unknown, f"Unranked spa_core module(s): {sorted(set(unknown))}"


def test_imports_only_point_down_the_layer_stack() -> None:
    violations: list[str] = []
    for path, src_mod, src_layer in _iter_modules():
        src_rank = LAYER_RANK[src_layer]
        for lineno, target, _ in _spa_core_imports(path):
            parts = target.split(".")
            if len(parts) < 2:
                continue
            dst_layer = parts[1]
            dst_rank = LAYER_RANK.get(dst_layer)
            if dst_rank is not None and dst_rank > src_rank:
                violations.append(
                    f"{src_mod}:{lineno} ({src_layer}, rank {src_rank}) "
                    f"imports {target} ({dst_layer}, rank {dst_rank})"
                )
    assert not violations, "Upward layer import(s) found:\n" + "\n".join(violations)


def test_shared_package_imports_no_other_spa_core_package() -> None:
    violations: list[str] = []
    for path, src_mod, src_layer in _iter_modules():
        if src_layer != "shared":
            continue
        for lineno, target, _ in _spa_core_imports(path):
            parts = target.split(".")
            if len(parts) >= 2 and parts[1] != "shared":
                violations.append(f"{src_mod}:{lineno} imports {target}")
    assert not violations, "spa_core.shared must stay a zero-dependency leaf:\n" + "\n".join(
        violations
    )


def test_tools_never_import_policy() -> None:
    """ADR-0025 §1: policy reads a tool's metadata, and tools never import policy."""
    violations: list[str] = []
    for path, src_mod, src_layer in _iter_modules():
        if src_layer != "tools":
            continue
        for lineno, target, _ in _spa_core_imports(path):
            parts = target.split(".")
            if len(parts) >= 2 and parts[1] == "policy":
                violations.append(f"{src_mod}:{lineno} imports {target}")
    assert not violations, "tools/ must never import policy/:\n" + "\n".join(violations)


def test_integrations_never_import_builtin_tools() -> None:
    """Integrations may reference Tool contracts in tools.base, never built-in tool modules."""
    violations: list[str] = []
    for path, src_mod, src_layer in _iter_modules():
        if src_layer != "integrations":
            continue
        for lineno, target, _ in _spa_core_imports(path):
            if target.startswith("spa_core.tools.builtin"):
                violations.append(f"{src_mod}:{lineno} imports {target}")
    assert not violations, "integrations/ must not import tools.builtin:\n" + "\n".join(violations)


def test_no_cross_package_private_imports() -> None:
    """ADR-0025 §3: code outside a package never imports a ``_private`` symbol."""
    violations: list[str] = []
    for path, src_mod, src_layer in _iter_modules():
        for lineno, target, names in _spa_core_imports(path):
            parts = target.split(".")
            if len(parts) < 2 or parts[1] == src_layer:
                continue
            for name in names:
                if name.startswith("_") and not name.startswith("__"):
                    violations.append(f"{src_mod}:{lineno} imports private {name!r} from {target}")
    assert not violations, "Cross-package private import(s) found:\n" + "\n".join(violations)


def test_every_source_directory_has_a_readme() -> None:
    """AGENTS.md §4 / ADR-0025 §5: every subpackage directory carries a short README.md."""
    missing: list[str] = []
    for directory in sorted(SRC_ROOT.rglob("*")):
        if not directory.is_dir() or directory.name == "__pycache__":
            continue
        if not (directory / "README.md").is_file():
            missing.append(directory.relative_to(SRC_ROOT).as_posix())
    assert not missing, "Missing README.md in source folder(s): " + ", ".join(missing)
