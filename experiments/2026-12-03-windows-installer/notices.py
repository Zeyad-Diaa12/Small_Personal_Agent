"""Third-party notices for the SPA Preview installer (ADR-0002, ADR-0020).

Writes one text file naming every third-party component the installer ships, with its version,
its license and the license texts that come with it. Identical texts are printed once, with the
components that use them. Sources, all from what the build actually uses:

- **Python:** the frozen core's packages, found from ``spa-core``'s dependencies as installed in
  this environment (markers evaluated for this machine), plus Python itself and PyInstaller's
  bootloader.
- **JavaScript:** the packages Vite put into the web view, as listed by the companion's build
  (``SPA_NOTICES_PACKAGES``, see ``companion/vite.config.ts``).
- **Rust:** the companion's crates for the Windows target (``cargo metadata``), without
  build-time and development-only dependencies.
- **Other files:** llama.cpp, cua-driver (ADR-0039), Playwright's driver (Node.js and its
  JavaScript package, ADR-0040), the Microsoft C++ runtime, the WebView2 bootstrapper and NSIS.

Run from the repository root:
``uv run --locked --no-sync python experiments/2026-12-03-windows-installer/notices.py
--js-packages <file> --out <file>``
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from packaging.requirements import Requirement

LICENSE_FILES = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|COPYRIGHT)([-._].*)?$", re.IGNORECASE)
MAX_TEXT = 200_000  # one license file larger than this is a mistake, not a license


@dataclass
class Component:
    group: str
    name: str
    version: str
    license: str
    texts: list[tuple[str, str]] = field(default_factory=list)  # (file name, text)
    note: str = ""


def _texts(folder: Path) -> list[tuple[str, str]]:
    out = []
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        if p.is_file() and LICENSE_FILES.match(p.name) and p.stat().st_size <= MAX_TEXT:
            out.append((p.name, p.read_text(encoding="utf-8", errors="replace")))
    return out


# ---- Python -------------------------------------------------------------------------------------


def _license_of(dist: md.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    classifiers = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if classifiers:
        return " / ".join(classifiers)
    text = (meta.get("License") or "").strip()
    return text.splitlines()[0][:80] if text else "see the license text"


def _dist_texts(dist: md.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        parts = Path(str(f)).parts
        in_meta = parts and parts[0].endswith(".dist-info")
        if in_meta and LICENSE_FILES.match(Path(str(f)).name):
            path = Path(str(dist.locate_file(f)))
            if path.is_file() and path.stat().st_size <= MAX_TEXT:
                out.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
    return out


def python_components(root: str = "spa-core") -> list[Component]:
    """``root``'s runtime dependencies, recursively, as installed here."""
    seen: dict[str, md.Distribution] = {}
    todo = [root]
    while todo:
        name = todo.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        seen[key] = dist
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                todo.append(req.name)
    own = {"spa-core", "spa-model"}  # SPA itself: Apache-2.0, LICENSE.txt
    comps = [
        Component("Python package", d.metadata["Name"], d.version, _license_of(d), _dist_texts(d))
        for k, d in sorted(seen.items())
        if k not in own
    ]
    python = Path(sys.base_prefix) / "LICENSE.txt"
    comps.append(
        Component(
            "Python runtime", "CPython", ".".join(map(str, sys.version_info[:3])),
            "PSF-2.0", [("LICENSE.txt", python.read_text(encoding="utf-8"))] if python.is_file()
            else [], note="The frozen core includes the Python interpreter and standard library.",
        )
    )  # fmt: skip
    comps.append(
        Component(
            "Python runtime", "PyInstaller bootloader", "6.22.3",
            "GPL-2.0-or-later WITH Bootloader-exception",
            note="The frozen core starts through PyInstaller's bootloader. Its license exception "
            "allows distributing programs built with it under their own license. Source: "
            "https://github.com/pyinstaller/pyinstaller",
        )
    )  # fmt: skip
    return comps


# ---- JavaScript ---------------------------------------------------------------------------------


def js_components(listing: Path) -> list[Component]:
    """Packages in the web view, from the build's list of package folders."""
    comps = []
    for folder in json.loads(listing.read_text(encoding="utf-8")):
        root = Path(folder)
        pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
        lic = pkg.get("license")
        lic = lic.get("type") if isinstance(lic, dict) else lic
        comps.append(
            Component(
                "JavaScript package",
                pkg["name"],
                pkg.get("version", "?"),
                str(lic or "see the license text"),
                _texts(root),
            )
        )
    return sorted(comps, key=lambda c: c.name)


# ---- Rust ---------------------------------------------------------------------------------------


def rust_components(manifest: Path, target: str = "x86_64-pc-windows-msvc") -> list[Component]:
    """Crates linked into the companion for ``target``: normal dependencies only."""
    meta = json.loads(
        subprocess.run(  # noqa: S603 - cargo from this build environment
            ["cargo", "metadata", "--format-version", "1", "--locked",  # noqa: S607
             "--filter-platform", target, "--manifest-path", str(manifest)],
            capture_output=True, text=True, check=True, encoding="utf-8",
        ).stdout
    )  # fmt: skip
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    packages = {p["id"]: p for p in meta["packages"]}
    root = meta["resolve"]["root"]
    linked: set[str] = set()
    todo = [root]
    while todo:
        pid = todo.pop()
        if pid in linked:
            continue
        linked.add(pid)
        for dep in nodes[pid]["deps"]:
            kinds = {k.get("kind") for k in dep["dep_kinds"]}
            if None in kinds:  # a normal dependency (not build or dev)
                todo.append(dep["pkg"])
    linked.discard(root)
    comps = []
    for pid in sorted(linked, key=lambda i: (packages[i]["name"], packages[i]["version"])):
        p = packages[pid]
        folder = Path(p["manifest_path"]).parent
        lic = p.get("license") or (
            f"see {p['license_file']}" if p.get("license_file") else "see the license text"
        )
        texts = _texts(folder)
        # No license file in the published crate: point to its source, which has it.
        note = "" if texts else f"Source: https://crates.io/crates/{p['name']}/{p['version']}"
        comps.append(Component("Rust crate", p["name"], p["version"], lic, texts, note))
    return comps


# ---- Other files --------------------------------------------------------------------------------


BROWSER_USE_LICENSE = """MIT License

Copyright (c) 2024 Gregor Zunic

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def _read(name: str, path: Path | None) -> list[tuple[str, str]]:
    return [(name, path.read_text(encoding="utf-8"))] if path and path.is_file() else []


def playwright_driver_components() -> list[Component]:
    """Playwright's driver, frozen into the core with its Python package (ADR-0040 §10): the
    Node.js program and Playwright's JavaScript package, each with the texts it ships."""
    import playwright

    driver = Path(playwright.__file__).parent / "driver"
    package = driver / "package"
    if not (driver / "node.exe").is_file():
        return []
    run = subprocess.run([str(driver / "node.exe"), "--version"], capture_output=True, text=True)  # noqa: S603
    node_version = run.stdout.strip().removeprefix("v")
    js_version = json.loads((package / "package.json").read_text(encoding="utf-8"))["version"]
    js_texts = _texts(package) + _read("ThirdPartyNotices.txt", package / "ThirdPartyNotices.txt")
    return [
        Component("Program", "Node.js (Playwright's driver)", node_version, "MIT",
                  _read("LICENSE", driver / "LICENSE"), note="https://nodejs.org"),
        Component("Program", "Playwright driver (JavaScript)", js_version, "Apache-2.0",
                  js_texts, note="https://github.com/microsoft/playwright"),
    ]  # fmt: skip


def other_components(
    llama_license: Path | None,
    cua_license: Path | None = None,
    cua_notices: Path | None = None,
) -> list[Component]:
    llama = _read("LICENSE", llama_license)
    # cua-driver embeds other MIT projects; its own notices file names them (ADR-0039).
    cua = _read("LICENSE", cua_license) + _read("THIRD_PARTY_NOTICES.md", cua_notices)
    microsoft = "Microsoft Software License"
    return [
        Component("Program", "llama.cpp (llama-server)", "b12870", "MIT", llama,
                  note="https://github.com/ggml-org/llama.cpp"),
        Component("Program", "cua-driver", "0.71.1", "MIT", cua,
                  note="https://github.com/trycua/cua"),
        Component("Adapted code", "browser-use page reader", "0.1.48", "MIT",
                  [("LICENSE", BROWSER_USE_LICENSE)],
                  note="SPA's page reader (spa_core/integrations/browser/reader.js) adapts "
                  "browser_use/dom/buildDomTree.js: https://github.com/browser-use/browser-use"),
        Component("Program", "Microsoft Visual C++ runtime", "14.52", microsoft,
                  note="Redistributable files from Microsoft's Visual C++ Redistributable, "
                  "shipped under its license terms: "
                  "https://visualstudio.microsoft.com/license-terms/"),
        Component("Program", "Microsoft Edge WebView2 bootstrapper", "", microsoft,
                  note="Installs Microsoft's WebView2 runtime where Windows lacks it: "
                  "https://developer.microsoft.com/microsoft-edge/webview2/"),
        Component("Program", "NSIS (installer)", "3", "zlib/libpng",
                  note="The setup program is built with NSIS: https://nsis.sourceforge.io/License"),
    ]  # fmt: skip


# ---- Output -------------------------------------------------------------------------------------


def render(components: list[Component]) -> str:
    lines = [
        "SPA Preview: third-party notices",
        "",
        "SPA is licensed under the Apache License 2.0 (LICENSE.txt). SPA Preview also includes",
        "the third-party software listed below, each under its own license. License texts",
        "follow the list; a text shared by several components is printed once.",
        "",
    ]
    for group in dict.fromkeys(c.group for c in components):
        lines += ["", f"{group}s".upper(), ""]
        for c in (c for c in components if c.group == group):
            version = f" {c.version}" if c.version else ""
            lines.append(f"- {c.name}{version}: {c.license}")
            if c.note:
                lines.append(f"  {c.note}")
    by_text: dict[str, tuple[str, list[str]]] = {}
    for c in components:
        for fname, text in c.texts:
            body = text.strip().replace("\r\n", "\n")
            key = hashlib.sha256(body.encode()).hexdigest()
            by_text.setdefault(key, (body, []))[1].append(f"{c.name} {c.version} ({fname})")
    lines += ["", "", "LICENSE TEXTS"]
    for body, users in by_text.values():
        lines += ["", "=" * 78, "Used by: " + ", ".join(users), "=" * 78, "", body]
    missing = [c for c in components if not c.texts and not c.note]
    if missing:
        lines += ["", "", "Components whose package ships no license file (license as declared):"]
        lines += [f"- {c.name} {c.version}: {c.license}" for c in missing]
    return "\n".join(lines) + "\n"


def missing_texts(components: list[Component]) -> list[Component]:
    """Components with neither a license text nor a note saying where it is."""
    return [c for c in components if not c.texts and not c.note]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--js-packages", type=Path, required=True)
    parser.add_argument("--cargo-manifest", type=Path,
                        default=Path("companion/src-tauri/Cargo.toml"))  # fmt: skip
    parser.add_argument("--llama-license", type=Path)
    parser.add_argument("--cua-license", type=Path)
    parser.add_argument("--cua-notices", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    comps = (
        python_components()
        + js_components(args.js_packages)
        + rust_components(args.cargo_manifest)
        + other_components(args.llama_license, args.cua_license, args.cua_notices)
        + playwright_driver_components()
    )
    args.out.write_text(render(comps), encoding="utf-8", newline="\n")
    counts = {g: sum(c.group == g for c in comps) for g in dict.fromkeys(c.group for c in comps)}
    print(f"{args.out}: " + ", ".join(f"{n} {g.lower()}s" for g, n in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
