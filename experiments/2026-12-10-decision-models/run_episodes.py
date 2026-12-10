# ruff: noqa: S603, S607  (throwaway: local addresses and local programs only)
"""Throwaway: run SPA's simulated tasks on three local models to get real passes and failures.

Usage, from the repository root:
    uv run python experiments/2026-12-10-decision-models/run_episodes.py
Reports go to eval/results/decision-models/ (git-ignored).
"""

import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "models/llama.cpp/b12870-cuda/llama-server.exe"
PORT = 8091
AGENTS = [
    ("qwen3.5-4b", "Qwen3.5-4B-Q4_K_M.gguf", "Q4_K_M"),
    ("qwen3.5-2b", "Qwen3.5-2B-Q4_K_M.gguf", "Q4_K_M"),
    ("gemma-4-e2b", "gemma-4-E2B-it-Q4_0.gguf", "Q4_0"),
]
SETS = ["episodes_basic", "episodes_computer_use", "episodes_long", "episodes_mcp"]
OUT = ROOT / "eval/results/decision-models"


def wait_ready(process: subprocess.Popen) -> None:
    for _ in range(240):
        if process.poll() is not None:
            raise RuntimeError("llama-server stopped while loading")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2)
            return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError("llama-server did not become ready")


for alias, filename, quantization in AGENTS:
    args = ["-ngl", "99", "-c", "16384", "--jinja", "--reasoning", "off"]
    server = subprocess.Popen(
        [str(SERVER), "-m", str(ROOT / "models/gguf" / filename), "--alias", alias,
         "--host", "127.0.0.1", "--port", str(PORT), *args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        wait_ready(server)
        for suite in SETS:
            print(f"== {alias} {suite}", flush=True)
            subprocess.run(
                ["uv", "run", "spa-eval", "run", "--suite", suite, "--prompt", "all",
                 "--model", alias, "--quantization", quantization, "--tier", "T2",
                 "--base-url", f"http://127.0.0.1:{PORT}/v1",
                 "--server-args", " ".join(args), "--out-dir", str(OUT / alias)],
                cwd=ROOT, check=False,
            )  # fmt: skip
    finally:
        server.terminate()
        server.wait(timeout=30)
print("done", flush=True)
