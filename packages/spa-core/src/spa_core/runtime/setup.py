"""Pinned inference assets for the user-confirmed Windows first-run setup."""

from __future__ import annotations

import contextlib
import os
import platform
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path

from spa_core.runtime.downloads import DownloadFailed, FileSpec, part_path

RUNTIME = FileSpec(
    "",
    "llama-b12870-bin-win-cpu-x64.zip",
    25_420_815,
    "438a0cd2fb300cc5c98ca9297b7be1f28a9325580ba4aed303b26ee3dc7c1332",
    "llama-b12870-bin-win-cpu-x64.zip",
    release_url=(
        "https://github.com/ggml-org/llama.cpp/releases/download/b12870/"
        "llama-b12870-bin-win-cpu-x64.zip"
    ),
)
# The same llama.cpp release built for Vulkan: any recent NVIDIA, AMD or Intel GPU (ADR-0033).
# Size and SHA-256 as published with the release (checked 2026-12-03).
RUNTIME_VULKAN = FileSpec(
    "",
    "llama-b12870-bin-win-vulkan-x64.zip",
    39_466_617,
    "7f24623bb33948e04ca9310343cb9da4bc7c4a46e3993a58ff011d02ff201ed0",
    "llama-b12870-bin-win-vulkan-x64.zip",
    release_url=(
        "https://github.com/ggml-org/llama.cpp/releases/download/b12870/"
        "llama-b12870-bin-win-vulkan-x64.zip"
    ),
)
# Every model in the catalog, by alias: size, SHA-256 and revision as published on Hugging Face
# (checked 2026-12-03 against the API and against local copies). All are Apache-2.0.
WEIGHTS = {
    "qwen3.5-2b": FileSpec(
        "unsloth/Qwen3.5-2B-GGUF", "Qwen3.5-2B-Q4_K_M.gguf", 1_280_835_840,
        "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        "Qwen3.5-2B-Q4_K_M.gguf", revision="f6d5376be1edb4d416d56da11e5397a961aca8ae",
    ),
    "qwen3.5-4b": FileSpec(
        "unsloth/Qwen3.5-4B-GGUF", "Qwen3.5-4B-Q4_K_M.gguf", 2_740_937_888,
        "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
        "Qwen3.5-4B-Q4_K_M.gguf", revision="e87f176479d0855a907a41277aca2f8ee7a09523",
    ),
    "qwen3.5-9b": FileSpec(
        "unsloth/Qwen3.5-9B-GGUF", "Qwen3.5-9B-Q4_K_M.gguf", 5_680_522_464,
        "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
        "Qwen3.5-9B-Q4_K_M.gguf", revision="3885219b6810b007914f3a7950a8d1b469d598a5",
    ),
    "gemma-4-e2b": FileSpec(
        "ggml-org/gemma-4-E2B-it-GGUF", "gemma-4-E2B-it-Q4_0.gguf", 2_841_481_184,
        "8e30dff3ac4c8434c49a7036fa15564bdbb6044e42bf04550bf1a096ad7e6a52",
        "gemma-4-E2B-it-Q4_0.gguf", revision="2a8538c2e2d4687953a86c422c7c623cfd022880",
    ),
    "gemma-4-e4b": FileSpec(
        "ggml-org/gemma-4-E4B-it-GGUF", "gemma-4-E4B-it-Q4_0.gguf", 4_590_807_392,
        "a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2",
        "gemma-4-E4B-it-Q4_0.gguf", revision="8903cb408c7df39cde2ed15fac397e6d7be92951",
    ),
}  # fmt: skip
# Older companions ask for a family; each family's starter is its smallest model.
STARTERS = {"qwen": "qwen3.5-2b", "gemma": "gemma-4-e2b"}


def weight_alias(key: str) -> str:
    """A catalog alias from an alias or a family name; ValueError if SPA knows neither."""
    alias = STARTERS.get(key, key)
    if alias not in WEIGHTS:
        raise ValueError("SPA does not know this model.")
    return alias


def supported() -> bool:
    return sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"}


def available_runtime(folder: Path, configured: str) -> Path | None:
    candidates = (
        configured,
        os.environ.get("SPA_BUNDLED_LLAMA", ""),
        str(runtime_folder(folder) / "llama-server.exe"),
    )
    return next((Path(p).absolute() for p in candidates if p and Path(p).is_file()), None)


def runtime_folder(folder: Path) -> Path:
    return folder / "runtime" / "llama-b12870-cpu"


def vulkan_folder(folder: Path) -> Path:
    return folder / "runtime" / "llama-b12870-vulkan"


def available_vulkan(folder: Path) -> Path | None:
    """The Vulkan build: the installer's copy, or the one SPA downloaded."""
    candidates = (
        os.environ.get("SPA_BUNDLED_LLAMA_VULKAN", ""),
        str(vulkan_folder(folder) / "llama-server.exe"),
    )
    return next((Path(p).absolute() for p in candidates if p and Path(p).is_file()), None)


def _replaced(folder: Path) -> Iterator[tuple[Path, Path, FileSpec]]:
    """Each build the installer brings: the folder an older version downloaded it to, the
    installer's own llama-server, and that download."""
    for variable, downloaded, spec in (
        ("SPA_BUNDLED_LLAMA", runtime_folder(folder), RUNTIME),
        ("SPA_BUNDLED_LLAMA_VULKAN", vulkan_folder(folder), RUNTIME_VULKAN),
    ):
        bundled = os.environ.get(variable, "")
        if bundled and Path(bundled).is_file():
            yield downloaded.absolute(), Path(bundled).absolute(), spec


def bundled_copy(configured: str, folder: Path) -> str:
    """The installer's copy of the llama-server in the settings, if that is one an older version
    downloaded; else ``configured`` as it is."""
    if configured:
        for downloaded, bundled, _ in _replaced(folder):
            if Path(configured).absolute().parent == downloaded:
                return str(bundled)
    return configured


def remove_replaced(folder: Path, configured: str) -> bool:
    """Delete the llama.cpp builds an older version downloaded and the installer now brings
    (ADR-0074). Builds the user put there, and one the settings still name, stay. False if a
    build could not go, such as one that still runs; it stays whole for the next try."""
    done = True
    for downloaded, _, spec in _replaced(folder):
        if configured and Path(configured).absolute().parent == downloaded:
            continue
        archive = folder / "runtime" / spec.local
        try:
            for file in (archive, part_path(spec, archive)):
                file.unlink(missing_ok=True)
            if downloaded.is_dir() and not (downloaded.is_symlink() or downloaded.is_junction()):
                # Windows refuses this while it runs, before anything else is gone.
                (downloaded / "llama-server.exe").unlink(missing_ok=True)
                shutil.rmtree(downloaded)
        except OSError:
            done = False
    with contextlib.suppress(OSError):
        (folder / "runtime").rmdir()  # only when empty
    return done


def is_spa_vulkan(binary: Path, folder: Path) -> bool:
    """Whether this is SPA's own Vulkan build rather than one the user chose: the installer's
    copy, or one an earlier version downloaded and saved in the settings."""
    downloaded = (vulkan_folder(folder) / "llama-server.exe").absolute()
    return binary in (available_vulkan(folder), downloaded)


def is_vulkan(binary: Path) -> bool:
    """Whether this llama-server is a Vulkan build (it ships its Vulkan backend next to it)."""
    return (binary.parent / "ggml-vulkan.dll").is_file()


def is_gpu_build(binary: Path) -> bool:
    """Whether this llama-server can use a GPU at all (Vulkan, CUDA or ROCm backend)."""
    return any((binary.parent / f"ggml-{kind}.dll").is_file() for kind in ("vulkan", "cuda", "hip"))


def install_runtime(archive: Path, dest: Path) -> Path:
    """Unpack only the server, its DLLs and notices from the verified release."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="llama-") as scratch:
        stage = Path(scratch) / "payload"
        stage.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            members = [
                (info, Path(info.filename).name) for info in bundle.infolist() if not info.is_dir()
            ]
            for info, name in members:
                if name != "llama-server.exe" and not (
                    name.endswith(".dll") or name.upper().startswith("LICENSE")
                ):
                    continue
                with bundle.open(info) as source, (stage / name).open("xb") as out:
                    shutil.copyfileobj(source, out, length=1024 * 1024)
        if not (stage / "llama-server.exe").is_file():
            raise DownloadFailed("This llama.cpp release has no server executable.")
        if dest.exists():
            if (dest / "llama-server.exe").is_file():
                return dest / "llama-server.exe"
            raise DownloadFailed(
                "The managed runtime folder is incomplete. Choose a local runtime."
            )
        stage.rename(dest)
    return dest / "llama-server.exe"
