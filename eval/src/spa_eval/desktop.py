"""The real-app computer-use suite (ADR-0035 §5): ``spa-eval desktop``.

It runs the real SPA core, with its controller, approval policy and computer use, on a scratch
data folder, with a local model and the user's installed cua-driver, and gives it small tasks in
Windows Calculator and Notepad. Each task runs several times, because the agent samples
(temperature 0.2), and the result is a pass rate.

- **Approvals:** window actions and ``launch_app`` are approved for the task; anything else
  (``run_command``, files, the web) is rejected and recorded.
- **Checks:** a run passes when the app itself shows the expected state, read through
  ``cua-driver call`` with telemetry and update checks off, and, where a task asks a question,
  when the answer contains the expected text.
- **The user's windows:** the suite refuses to start while Calculator or Notepad is open, since
  it opens and closes them between runs. Results record tools, errors, steps and time; never
  window titles or window lists.
- Needs a desktop session, so it is run by hand, not in CI.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import websockets
from websockets.typing import Origin

# Every cua-driver process the suite starts: no telemetry, no update check (ADR-0026).
DRIVER_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "0"}
APP_PROCESSES = {"calculator": "CalculatorApp.exe", "notepad": "Notepad.exe"}
SCRATCH_NAME = "spa_desktop_test.txt"
TASK_SECONDS = 420
ORIGIN = "http://tauri.localhost"


class DesktopError(Exception):
    """The suite cannot run; the message says why."""


@dataclass(frozen=True)
class Task:
    name: str
    prompt: str
    app: str  # a key of APP_PROCESSES
    answer: str | None = None  # text the final answer must contain
    state: str | None = None  # text the app's window must show afterwards
    file_text: str | None = None  # Notepad tasks: the scratch file's content


TASKS: tuple[Task, ...] = (
    Task(
        "calc_multiply",
        "Use the Calculator app to work out 37 times 24 by pressing its buttons, then tell me "
        "the number it shows.",
        "calculator", answer="888", state="Display is 888",
    ),
    Task(
        "calc_sqrt",
        "In Calculator, switch to Scientific mode and work out the square root of 144.",
        "calculator", answer="12", state="Display is 12",
    ),
    Task(
        "notepad_type",
        f"In the Notepad window that has {SCRATCH_NAME} open, type this line: Shopping list: "
        "eggs, milk, bread. Do not save the file.",
        "notepad", state="Shopping list: eggs, milk, bread.", file_text="",
    ),
    Task(
        "notepad_read",
        f"What does the note in the Notepad window that has {SCRATCH_NAME} open say?",
        "notepad", answer="room 12", file_text="Team meeting moved to 4 pm in room 12.",
    ),
    Task(
        "notepad_replace",
        f"In the Notepad window that has {SCRATCH_NAME} open, change the word milk to oat milk. "
        "Do not save the file.",
        "notepad", state="oat milk", file_text="Shopping list: eggs, milk, bread.",
    ),
)  # fmt: skip


@dataclass
class Run:
    task: str
    attempt: int
    passed: bool = False
    end: str = "timeout"
    seconds: float = 0.0
    tools: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    answer_ok: bool | None = None
    state_ok: bool | None = None


def answer_for(tool: str) -> str:
    """The suite's approval: window actions and starting an app, nothing else."""
    return "approve" if tool.startswith("computer__") or tool == "launch_app" else "reject"


def judge(task: Task, answer: str, shown: str | None) -> tuple[bool, bool | None, bool | None]:
    """(passed, answer_ok, state_ok): every check the task defines must hold."""
    answer_ok = None if task.answer is None else task.answer.lower() in answer.lower()
    state_ok = None if task.state is None else shown is not None and task.state in shown
    passed = answer_ok is not False and state_ok is not False
    return passed, answer_ok, state_ok


def summarize(runs: Sequence[Run]) -> dict[str, Any]:
    """Per task: passes, runs, mean tool calls and seconds; and the overall pass rate."""
    out: dict[str, Any] = {}
    for name in dict.fromkeys(r.task for r in runs):
        mine = [r for r in runs if r.task == name]
        out[name] = {
            "passed": sum(r.passed for r in mine),
            "runs": len(mine),
            "mean_tools": round(statistics.mean(len(r.tools) for r in mine), 1),
            "mean_seconds": round(statistics.mean(r.seconds for r in mine), 1),
        }
    total = len(runs)
    return {"tasks": out, "passed": sum(r.passed for r in runs), "runs": total}


def config_for(gguf: Path, server: Path, alias: str, gpu_layers: int, context: int,
               max_steps: int, mmproj: Path | None) -> dict[str, Any]:  # fmt: skip
    """The scratch core's settings: the model, computer use on, Manual approvals."""
    model: dict[str, Any] = {
        "alias": alias, "gguf_path": str(gguf), "llama_server": str(server),
        "gpu_layers": gpu_layers, "context": context,
    }  # fmt: skip
    if mmproj is not None:
        model |= {"vision": {alias: True}, "projectors": {alias: str(mmproj)}}
    return {"model": model, "computer_use": True, "approval_mode": "manual", "max_steps": max_steps}


def find_window(listing: dict[str, Any], app: str) -> tuple[int, int] | None:
    """(pid, window_id) of the task's window in a ``list_windows`` answer. Titles are looked
    at here only, never kept."""
    for w in listing.get("windows") or []:
        title = str(w.get("title") or "")
        hit = title == "Calculator" if app == "calculator" else SCRATCH_NAME in title
        if hit and w.get("is_on_screen", True):
            return int(w["pid"]), int(w["window_id"])
    return None


class Driver:
    """One-off ``cua-driver call`` reads, to check an app's state apart from SPA."""

    def __init__(self, exe: Path, run: Callable[[list[str]], str] | None = None) -> None:
        self.exe = exe
        self._run = run or self._call

    def _call(self, argv: list[str]) -> str:
        done = subprocess.run(  # noqa: S603 - the user's installed driver, fixed arguments
            [str(self.exe), *argv], capture_output=True, text=True, encoding="utf-8",
            timeout=60, env={**os.environ, **DRIVER_ENV}, check=False,
        )  # fmt: skip
        return done.stdout

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        out = self._run(["call", tool, json.dumps(args)])
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def shown(self, app: str) -> str | None:
        """The text of the task's window, or None when it is not open."""
        where = find_window(self.call("list_windows", {}), app)
        if where is None:
            return None
        state = self.call(
            "get_window_state",
            {"pid": where[0], "window_id": where[1], "include_screenshot": False},
        )
        return str(state.get("tree_markdown") or "")


def running(names: Sequence[str]) -> list[str]:
    """Which of these program names are running (Windows)."""
    argv = ["tasklist", "/FO", "CSV", "/NH"]  # a Windows system program
    out = subprocess.run(argv, capture_output=True, text=True, check=False).stdout.lower()  # noqa: S603
    return [n for n in names if f'"{n.lower()}"' in out]


def close_apps() -> None:
    for exe in APP_PROCESSES.values():
        argv = ["taskkill", "/IM", exe, "/F"]  # a Windows system program
        subprocess.run(argv, capture_output=True, check=False)  # noqa: S603


def stop_tree(proc: subprocess.Popen[bytes]) -> None:
    """Stop the scratch core and what it started (llama-server, cua-driver)."""
    if sys.platform == "win32":
        argv = ["taskkill", "/PID", str(proc.pid), "/T", "/F"]  # a Windows system program
        subprocess.run(argv, capture_output=True, check=False)  # noqa: S603
    else:
        proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()


class Core:
    """A JSON-RPC client for the scratch core, as the companion talks to it (ADR-0013)."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.next_id = 0

    async def read(self) -> None:
        async for raw in self.ws:
            msg = json.loads(raw)
            fut = self.waiting.pop(msg.get("id"), None) if "id" in msg else None
            if fut is not None:
                fut.set_result(msg)
            elif "method" in msg:
                await self.events.put(msg)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.next_id += 1
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self.waiting[self.next_id] = fut
        await self.ws.send(json.dumps(
            {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        ))  # fmt: skip
        return await asyncio.wait_for(fut, 60)

    def drain(self) -> None:
        while not self.events.empty():
            self.events.get_nowait()

    async def task(self, text: str, run: Run, seconds: float = TASK_SECONDS) -> str:
        """Give the core one instruction in a new chat; approve as ``answer_for`` says."""
        await self.call("chats.new")
        self.drain()
        start = time.monotonic()
        await self.call("instruction.submit", {"text": text})
        answer = ""
        while (left := seconds - (time.monotonic() - start)) > 0:
            try:
                msg = await asyncio.wait_for(self.events.get(), left)
            except TimeoutError:
                break
            method, p = msg.get("method"), msg.get("params") or {}
            if method == "approval.requested":
                verdict = answer_for(str(p.get("tool")))
                scope = "task" if "task" in (p.get("scopes") or []) else "once"
                await self.call("approval.respond", {
                    "approval_id": p["approval_id"], "answer": verdict, "scope": scope,
                })  # fmt: skip
                if verdict == "reject":
                    run.rejected.append(str(p.get("tool")))
            elif method == "tool.started":
                run.tools.append(str(p.get("tool")))
            elif method == "tool.failed":
                run.errors.append(
                    {"tool": str(p.get("tool")), "error": str(p.get("preview") or "")[:200]}
                )
            elif method in ("task.completed", "task.failed", "task.cancelled"):
                run.end = method.split(".")[1]
                answer = str(p.get("answer") or p.get("error") or "")
                break
        run.seconds = round(time.monotonic() - start, 1)
        if run.end == "timeout":
            await self.call("task.cancel")
        return answer


async def _wait_ready(core: Core) -> None:
    """Computer use connected, and the model answering (a first reply loads it)."""
    for _ in range(60):
        status = (await core.call("computer.status")).get("result") or {}
        if (status.get("connection") or {}).get("state") == "connected":
            break
        await asyncio.sleep(1)
    else:
        raise DesktopError("computer use did not connect; check Settings > Computer use.")
    warm = Run("warm-up", 0)
    await core.task("Reply with the single word OK.", warm, seconds=240)
    if warm.end != "completed":
        raise DesktopError(f"the model did not answer ({warm.end}); check the model settings.")


async def _run_tasks(
    data: Path, scratch: Path, driver: Driver, tasks: Sequence[Task], repeat: int
) -> list[Run]:
    conn = json.loads((data / "connection.json").read_text(encoding="utf-8"))
    runs: list[Run] = []
    url = f"ws://127.0.0.1:{conn['port']}"
    async with websockets.connect(url, origin=Origin(ORIGIN), max_size=2**24) as ws:
        core = Core(ws)
        reader = asyncio.create_task(core.read())
        if not (await core.call("auth", {"token": conn["token"]})).get("result"):
            raise DesktopError("the core refused the connection token.")
        await _wait_ready(core)
        for task in tasks:
            for attempt in range(1, repeat + 1):
                close_apps()
                if task.file_text is not None:
                    scratch.write_text(task.file_text, encoding="utf-8")
                    subprocess.Popen(["notepad.exe", str(scratch)])  # noqa: S603, S607
                    await asyncio.sleep(2.5)
                run = Run(task.name, attempt)
                answer = await core.task(task.prompt, run)
                shown = driver.shown(task.app) if task.state is not None else None
                run.passed, run.answer_ok, run.state_ok = judge(task, answer, shown)
                mark = "pass" if run.passed else "FAIL"
                print(f"  {task.name} #{attempt}: {mark} ({run.end}, {len(run.tools)} tools, "
                      f"{run.seconds}s)")  # fmt: skip
                runs.append(run)
        reader.cancel()
    close_apps()
    return runs


def run_desktop(
    gguf: Path, server: Path, *, alias: str, gpu_layers: int = 99, context: int = 16384,
    repeat: int = 3, names: Sequence[str] = (), max_steps: int = 20, mmproj: Path | None = None,
    driver_exe: Path, core_cmd: Sequence[str], out_dir: Path,
) -> tuple[Path, dict[str, Any]]:  # fmt: skip
    """Run the suite and write its report; returns (report path, report)."""
    tasks = [t for t in TASKS if not names or t.name in names]
    if not tasks:
        raise DesktopError(f"no such task; tasks: {', '.join(t.name for t in TASKS)}.")
    if sys.platform != "win32":
        raise DesktopError("the desktop suite runs on Windows only for now.")
    for path, what in ((gguf, "model file"), (server, "llama-server"), (driver_exe, "cua-driver")):
        if not path.is_file():
            raise DesktopError(f"the {what} {path} does not exist.")
    open_now = running(list(APP_PROCESSES.values()))
    if open_now:
        raise DesktopError(
            f"close {', '.join(open_now)} first: the suite opens and closes these apps."
        )
    tmp = Path(tempfile.mkdtemp(prefix="spa-desktop-"))
    data = tmp / "data"
    data.mkdir()
    config = config_for(gguf, server, alias, gpu_layers, context, max_steps, mmproj)
    (data / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    log = (tmp / "core.log").open("wb")
    proc = subprocess.Popen(  # noqa: S603 - SPA's own core, from this environment
        [*core_cmd, "--dev"], env={**os.environ, "SPA_DATA_DIR": str(data)},
        stdout=log, stderr=subprocess.STDOUT,
    )  # fmt: skip
    try:
        for _ in range(90):
            if (data / "connection.json").exists() or proc.poll() is not None:
                break
            time.sleep(1)
        if not (data / "connection.json").exists():
            raise DesktopError(f"the core did not start; see {tmp / 'core.log'}.")
        driver = Driver(driver_exe)
        runs = asyncio.run(_run_tasks(data, tmp / SCRATCH_NAME, driver, tasks, repeat))
    finally:
        stop_tree(proc)
        log.close()
        close_apps()
    shutil.rmtree(tmp, ignore_errors=True)
    report = {
        "suite": "desktop",
        "version": 1,
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": {
            "alias": alias,
            "file": gguf.name,
            "gpu_layers": gpu_layers,
            "context": context,
            "vision": mmproj is not None,
        },
        "llama_server": server.parent.name,
        "driver": driver_version(driver_exe),
        "git_commit": _git_commit(),
        "repeat": repeat,
        "max_steps": max_steps,
        "summary": summarize(runs),
        "runs": [asdict(r) for r in runs],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"{stamp}-desktop-{alias}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path, report


def driver_version(exe: Path) -> str:
    try:
        out = subprocess.run(  # noqa: S603
            [str(exe), "--version"], capture_output=True, text=True, timeout=30,
            env={**os.environ, **DRIVER_ENV}, check=False,
        ).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.strip().removeprefix("cua-driver").strip() or "unknown"


def _git_commit() -> str:
    try:
        argv = ["git", "rev-parse", "--short", "HEAD"]
        out = subprocess.run(argv, capture_output=True, text=True, timeout=10, check=False).stdout  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.strip() or "unknown"


def default_driver() -> Path:
    found = shutil.which("cua-driver")
    if found:
        return Path(found)
    local = os.environ.get("LOCALAPPDATA", "")
    return Path(local) / "Programs/Cua/cua-driver/bin/cua-driver.exe"


def default_core() -> list[str]:
    """``spa-core`` from this environment."""
    name = "spa-core.exe" if sys.platform == "win32" else "spa-core"
    beside = Path(sys.executable).with_name(name)
    return [str(beside)] if beside.exists() else [shutil.which("spa-core") or "spa-core"]


def print_summary(report: dict[str, Any]) -> None:
    s = report["summary"]
    print(f"\n{'task':<18} {'passed':>8} {'tools':>7} {'seconds':>8}")
    for name, t in s["tasks"].items():
        print(f"{name:<18} {t['passed']:>4}/{t['runs']:<3} {t['mean_tools']:>7} "
              f"{t['mean_seconds']:>8}")  # fmt: skip
    print(f"{'all':<18} {s['passed']:>4}/{s['runs']:<3}")
