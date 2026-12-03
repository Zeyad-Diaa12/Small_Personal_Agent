"""Pinned inference assets for the user-confirmed Windows first-run setup."""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from spa_core.runtime.downloads import DownloadFailed, FileSpec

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
WEIGHTS = {
    "qwen": FileSpec(
        "unsloth/Qwen3.5-2B-GGUF", "Qwen3.5-2B-Q4_K_M.gguf", 1_280_835_840,
        "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        "Qwen3.5-2B-Q4_K_M.gguf", revision="f6d5376be1edb4d416d56da11e5397a961aca8ae",
    ),
    "gemma": FileSpec(
        "ggml-org/gemma-4-E2B-it-GGUF", "gemma-4-E2B-it-Q4_0.gguf", 2_841_481_184,
        "8e30dff3ac4c8434c49a7036fa15564bdbb6044e42bf04550bf1a096ad7e6a52",
        "gemma-4-E2B-it-Q4_0.gguf", revision="2a8538c2e2d4687953a86c422c7c623cfd022880",
    ),
}  # fmt: skip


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
