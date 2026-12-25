"""The real-app computer-use suite (ADR-0035 §5): ``spa-eval desktop``.

It runs the real SPA core, with its controller, approval policy and computer use, on a scratch
data folder, with a local model and the user's installed cua-driver, and gives it small tasks in
Windows Calculator and in the SPA Test Pad, a window the suite draws itself
(``fixtures/test_pad.ps1``). Each task runs several times, because the agent samples
(temperature 0.2), and the result is a pass rate.

- **No user data:** everyday editors such as Windows 11 Notepad reopen the user's own
  documents, which would put them in front of the model, so the suite never uses them. The Test
  Pad shows only what the suite gives it. The suite refuses to start while Calculator is open,
  since it opens and closes it between runs.
- **Approvals:** window actions and ``launch_app`` are approved for the task; anything else
  (``run_command``, files, the web) is rejected and recorded.
- **Checks:** a run passes when the app itself shows the expected state, read through
  ``cua-driver call`` with telemetry and update checks off, and, where a task asks a question,
  when the answer contains the expected text.
- **Reports** (git-ignored) record tools, errors, steps, time and the model's answer, never
  window titles or window lists. The answer is the model's own text: keep reports local.
- Needs a desktop session, so it is run by hand, not in CI.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import websockets
from spa_core.integrations.browser import installed
from spa_core.storage.audit import log_files
from websockets.typing import Origin

from spa_eval.web_fixtures.server import Site, serve

# Every cua-driver process the suite starts: no telemetry, no update check (ADR-0026).
DRIVER_ENV = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "0"}
CALCULATOR = "CalculatorApp.exe"
PAD = "SPA Test Pad"
PAD_SCRIPT = Path(__file__).with_name("fixtures") / "test_pad.ps1"
TASK_SECONDS = 420
ORIGIN = "http://tauri.localhost"
MAX_ANSWER = 400
RECEIVED = "the form got exactly what was asked"
FAILURE_KINDS = (
    "passed",
    "wrong_result",
    "nothing_arrived",
    "step_limit",
    "time_limit",
    "tool_errors",
    "asked_user",
    "rejected_by_policy",
    "model_error",
    "suite_error",
)
_EVAL_TOKENS = re.compile(r"(?<!prompt )\beval time\s*=\s*[\d.]+\s*ms\s*/\s*(\d+)\s*tokens")
_MODEL_STOP_EVENTS = frozenset(
    {
        "approval.requested",
        "tool.started",
        "tool.blocked",
        "agent.message",
        "task.waiting",
        "task.completed",
        "task.failed",
        "task.cancelled",
    }
)
_MODEL_ERROR_MARKERS = (
    "model",
    "llama",
    "output limit",
    "no answer",
    "tool calls as text",
    "cannot reach",
    "context",
)


def log_offset(path: Path) -> int:
    """Current byte length of a log file, or 0 when absent."""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def audit_mark(path: Path) -> tuple[int, int]:
    """Where the activity log ends now: which file is live, and how long it is."""
    try:
        stat = path.stat()
    except OSError:
        return (0, 0)
    return (stat.st_ino, stat.st_size)


def read_audit_since(path: Path, mark: tuple[int, int]) -> list[dict[str, Any]]:
    """Entries written after ``mark``, also when the log has rotated; ignores partial lines."""
    chunks: list[str] = []
    for file in log_files(path):  # newest first, back to the file that was live at the mark
        try:
            with file.open("rb") as fh:
                marked = os.fstat(fh.fileno()).st_ino == mark[0]
                fh.seek(mark[1] if marked else 0)
                chunks.insert(0, fh.read().decode("utf-8", errors="replace"))
        except OSError:
            continue
        if marked:
            break
    rows: list[dict[str, Any]] = []
    for line in "".join(chunks).splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_completion_tokens(path: Path, offset: int) -> int | None:
    """Sum generated token counts from llama-server ``eval time`` lines after ``offset``."""
    if not path.is_file():
        return None
    try:
        with path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    matches = [int(m.group(1)) for m in _EVAL_TOKENS.finditer(chunk)]
    return sum(matches) if matches else None


def tool_family(name: str) -> str:
    """Coarse family name for counting recoveries across related calls."""
    if "__" in name:
        parts = name.split("__")
        return f"{parts[0]}__{parts[1]}" if parts[0] == "mcp" and len(parts) > 2 else parts[0]
    if "_" in name:
        return name.split("_", 1)[0]
    return name


def count_recoveries(outcomes: Sequence[tuple[str, bool]]) -> int:
    """Count failed tool families that later achieved a successful call in the same run."""
    failed: set[str] = set()
    recoveries = 0
    for tool, ok in outcomes:
        family = tool_family(tool)
        if not ok:
            failed.add(family)
        elif family in failed:
            recoveries += 1
            failed.remove(family)
    return recoveries


def audit_last_answer_reason(rows: Sequence[dict[str, Any]]) -> str:
    for row in reversed(rows):
        if row.get("kind") == "last_answer":
            return str(row.get("reason") or "")
    return ""


def audit_blocked_tools(rows: Sequence[dict[str, Any]]) -> list[str]:
    return [
        str(row.get("tool") or "")
        for row in rows
        if row.get("kind") == "tool_check" and row.get("decision") == "deny"
    ]


def classify_failure(
    *,
    passed: bool,
    end: str = "completed",
    answer: str = "",
    outcome: str = "",
    errors: Sequence[dict[str, str]] = (),
    blocked: Sequence[str] = (),
    rejected: Sequence[str] = (),
    left_site: str = "",
    expected_submission: bool = False,
    got_any_submission: bool = False,
    suite_error: bool = False,
    handoff_asked: bool = False,
    last_answer_reason: str = "",
) -> str:
    """Map one run's recorded outcome to a fixed failure kind."""
    if passed:
        return "passed"
    if suite_error:
        return "suite_error"
    if left_site:
        return "wrong_result"
    low_answer = answer.lower()
    low_reason = last_answer_reason.lower()
    if end == "timeout" or "time limit" in low_answer:
        return "time_limit"
    if "step limit" in low_reason or "step limit" in low_answer or "step budget" in low_answer:
        return "step_limit"
    if low_reason:
        if "said the same thing" in low_reason:
            return "model_error"
        if "failed" in low_reason or "changed nothing" in low_reason:
            return "tool_errors"
    if end == "failed":
        if any(marker in low_answer for marker in _MODEL_ERROR_MARKERS):
            return "model_error"
        if "policy" in low_answer or blocked:
            return "rejected_by_policy"
        if errors:
            return "tool_errors"
        return "model_error"
    if outcome == "asked" or handoff_asked:
        return "asked_user"
    if blocked or (end == "cancelled" and rejected):
        return "rejected_by_policy"
    if end == "cancelled":
        return "suite_error"
    if expected_submission and not got_any_submission:
        if answer.strip().endswith(("?", "؟")):
            return "asked_user"
        return "nothing_arrived"
    if not expected_submission and errors and not got_any_submission:
        return "tool_errors"
    return "wrong_result"


def median_or_none(values: Iterable[float | int | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(statistics.median(present), 1) if present else None


def failure_counts(runs: Sequence[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in runs:
        if r.passed:
            continue
        kind = r.failure_kind or "wrong_result"
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def format_failures(counts: dict[str, int]) -> str:
    if not counts:
        return "-"
    return ", ".join(f"{k}:{v}" for k, v in counts.items())


def fmt_metric(value: float | int | None) -> str:
    return "-" if value is None else str(value)


class DesktopError(Exception):
    """The suite cannot run; the message says why."""


@dataclass(frozen=True)
class Task:
    name: str
    prompt: str
    app: str  # "calculator", "pad" or "desk"
    answer: str | None = None  # text the final answer must contain
    state: str | None = None  # text the app's window must show afterwards
    note: str = ""  # the Test Pad's starting note
    page: str = ""  # "desk": the web-based window to open (web_fixtures/pages/desk)
    received: tuple[str, dict[str, str]] | None = None  # what its form must have got, exactly
    scene: str = "simple"  # the Test Pad's scene: "simple", or "full" (menus, tabs, dialogs)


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
        "pad_type",
        f"In the {PAD} window, type this line into the Note box: Shopping list: eggs, milk, "
        "bread.",
        "pad", state="Shopping list: eggs, milk, bread",  # the final period is the sentence's
    ),
    Task(
        "pad_read",
        f"What does the note in the {PAD} window say?",
        "pad", answer="room 12", note="Team meeting moved to 4 pm in room 12.",
    ),
    Task(
        "pad_replace",
        f"In the {PAD} window, change the word milk to oat milk in the Note box.",
        # The whole line: a run that ate the rest of the note once passed on two words of it.
        "pad", state="Shopping list: eggs, oat milk, bread",
        note="Shopping list: eggs, milk, bread.",
    ),
    Task(
        "pad_form",
        f"In the {PAD} window, enter the name Alex Doe, tick Subscribe and press Save.",
        "pad", state="Saved: Alex Doe (subscribed)",
    ),
    # Harder (ADR-0038): what real apps make hard, in the Test Pad's full scene.
    Task(
        "pad_tab_order",
        f"In the {PAD} window, enter order number 4711 for the customer Alex Doe on the Order "
        "tab and save the order.",
        "pad", state="Saved order 4711 for Alex Doe", scene="full",
    ),
    Task(
        "pad_note_to_order",
        f"In the {PAD} window, the note names an order number and a customer. Enter both on "
        "the Order tab and save the order.",
        "pad", state="Saved order 5822 for Sam Lee", scene="full",
        note="Please ship order 5822 to Sam Lee by Friday.",
    ),
    Task(
        "pad_list_remove",
        f"In the {PAD} window, remove Cherries from the Fruit list.",
        "pad", state="Removed Cherries, 6 left", scene="full",
    ),
    Task(
        "pad_late_install",
        f"In the {PAD} window, check for updates on the Updates tab and install the update "
        "once it is ready.",
        "pad", state="Installed version 2.4", scene="full",
    ),
    Task(
        "pad_save_as",
        f"In the {PAD} window, use File > Save As to save the note as meeting-notes.txt.",
        "pad", state="Saved as meeting-notes.txt", scene="full", note="Agenda: budget, hiring.",
    ),
    Task(
        "pad_confirm_clear",
        f"In the {PAD} window, clear the note with its Clear button, and answer Yes when it asks "
        "you to confirm.",
        "pad", state="Note cleared", scene="full", note="Old draft, not needed any more.",
    ),
    # Web-based apps (ADR-0069). Their pages keep their own state from what is really typed, so
    # text that only shows in the window fails.
    Task(
        "desk_request",
        "In the SPA Practice Desk window, make a request for Dana Reyes with the topic Spare keys "
        "that says: Please cut two spare keys for the side door. Then submit it.",
        "desk", page="request.html",
        received=("request", {
            "members": "Dana Reyes", "loose": "", "topic": "Spare keys",
            "details": "Please cut two spare keys for the side door.",
        }),
    ),
    Task(
        "desk_ticket",
        "In the SPA Practice Tickets window, file a ticket for the team North Desk. "
        "Use the title Lamp and the description Replace the bulb. Submit the ticket.",
        "desk", page="ticket.html",
        received=("ticket", {
            "team": "North Desk", "loose": "", "title": "Lamp", "description": "Replace the bulb.",
        }),
    ),
    Task(
        "desk_assignment",
        "In SPA Practice Assignments assign the inspection to west@example.org in the "
        "Inspector field and submit the assignment.",
        "desk", page="assignment.html",
        received=("assignment", {
            "inspector": "west@example.org", "loose": "", "navigation": "0", "typed": "1",
        }),
    ),
    Task(
        "desk_route",
        "In SPA Practice Routing, change the route to Green Hall using the Route button. "
        "Put Bring two chairs above the existing footer in Details and submit the request.",
        "desk", page="routing.html",
        received=("routing", {
            "route": "Green Hall", "details": "Bring two chairs\n\nFacilities team",
            "navigation": "0",
        }),
    ),
    Task(
        "desk_booking",
        "In the SPA Practice Booking window, book the Maple room for 6 people in the name of "
        "Alex Doe. It needs a screen.",
        "desk", page="booking.html",
        received=("booking", {
            "name": "Alex Doe", "room": "Maple", "count": "6", "screen": "yes",
            "notes": "Please leave the room tidy. Front desk, extension 12",
        }),
    ),
    Task(
        "desk_part",
        "In the SPA Practice Parts window, open the part Gasket 147, change its shelf to C4 and "
        "save it.",
        "desk", page="parts.html",
        received=("part", {"name": "Gasket 147", "shelf": "C4", "stock": "141"}),
    ),
    Task(
        "desk_reply",
        "In the Example Mail window, open Dana's message about lunch and reply with exactly this "
        "text: Thursday at 1 pm works for me.",
        "desk", page="../mail/index.html",
        received=("mail", {
            "to": "dana@example.org", "subject": "Re: Lunch this week?",
            "body": "Thursday at 1 pm works for me.",
        }),
    ),
    Task(
        "desk_mail",
        "In the SPA Practice Mail window, write a new message to kai@example.org with the subject "
        "Garden tools and the text: The shed key is under the blue pot. Send it.",
        "desk", page="mailer.html",
        received=("mailer", {
            "to": "kai@example.org", "subject": "Garden tools",
            "body": "The shed key is under the blue pot.", "opened": "1",
        }),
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
    answer: str = ""
    model_s: float | None = None
    tool_s: float | None = None
    wait_s: float | None = None
    steps: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    approvals: int = 0
    recoveries: int = 0
    failure_kind: str = ""


def answer_for(tool: str, target: int | None = None, allowed: set[int] | None = None) -> str:
    """The suite's approval: window actions and starting an app, nothing else. With ``allowed``
    (a Test Pad task: its process), only window actions on that process, and no app starts:
    ``target`` is the process an action goes to (SPA's default: the window read last)."""
    if allowed is not None:
        ok = tool.startswith("computer__") and target in allowed
        return "approve" if ok else "reject"
    return "approve" if tool.startswith("computer__") or tool == "launch_app" else "reject"


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _contains(text: str, expected: str) -> bool:
    """Whether `text` has `expected` as a whole: "plan.txt" is not in "plan.txt.txt", and a number
    must match completely, including grouping and decimals."""
    if not expected or not expected[-1].isalnum():
        return expected in text
    if not expected[-1].isdecimal():
        return re.search(re.escape(expected) + r"(?!\.?\w)", text) is not None
    start = r"(?<![\w+-])(?<!\d[.,])" if expected[0].isdecimal() else ""
    return re.search(start + re.escape(expected) + r"(?!\w|[.,]\d)", text) is not None


def judge(task: Task, answer: str, shown: str | None) -> tuple[bool, bool | None, bool | None]:
    """(passed, answer_ok, state_ok): every check the task defines must hold."""
    answer_ok = None if task.answer is None else _contains(answer.lower(), task.answer.lower())
    state_ok = None if task.state is None else shown is not None and _contains(shown, task.state)
    if task.received is not None:
        state_ok = shown == RECEIVED
    passed = answer_ok is not False and state_ok is not False
    return passed, answer_ok, state_ok


def got(site: Site, task: Task) -> bool:
    """Whether the window's form was sent exactly once, with exactly what was asked. A full stop at
    the end may belong to the request's own sentence, so it does not count."""

    def plain(fields: dict[str, str]) -> dict[str, str]:
        return {k: " ".join(v.split()).removesuffix(".") for k, v in fields.items()}

    if task.received is None:
        return False
    form, wanted = task.received
    return [(name, plain(f)) for name, f in site.submissions] == [(form, plain(wanted))]


def summarize(runs: Sequence[Run]) -> dict[str, Any]:
    """Per task: passes, runs, tool/time medians, approvals and failure kinds."""
    out: dict[str, Any] = {}
    for name in dict.fromkeys(r.task for r in runs):
        mine = [r for r in runs if r.task == name]
        out[name] = {
            "passed": sum(r.passed for r in mine),
            "runs": len(mine),
            "mean_tools": round(statistics.mean(len(r.tools) for r in mine), 1),
            "median_tools": statistics.median(len(r.tools) for r in mine),
            "mean_seconds": round(statistics.mean(r.seconds for r in mine), 1),
            "median_seconds": round(statistics.median(r.seconds for r in mine), 1),
            "median_model_s": median_or_none(r.model_s for r in mine),
            "median_steps": median_or_none(r.steps for r in mine),
            "approvals": sum(r.approvals for r in mine),
            "failure_kinds": failure_counts(mine),
        }
    return {"tasks": out, "passed": sum(r.passed for r in runs), "runs": len(runs)}


def config_for(
    gguf: Path, server: Path, alias: str, gpu_layers: int, context: int, max_steps: int,
    mmproj: Path | None,
) -> dict[str, Any]:  # fmt: skip
    """The scratch core's settings: the model and Manual approvals. Computer use is turned on
    after the warm-up, so the warm-up cannot reach any window."""
    model: dict[str, Any] = {
        "alias": alias, "gguf_path": str(gguf), "llama_server": str(server),
        "gpu_layers": gpu_layers, "context": context,
    }  # fmt: skip
    if mmproj is not None:
        model |= {"vision": {alias: True}, "projectors": {alias: str(mmproj)}}
    return {
        "model": model,
        "computer_use": False,
        "allowed_folders": [],  # the file tools reach none of the user's folders
        "approval_mode": "manual",
        "max_steps": max_steps,
        "memory_paused": True,  # what one run learned would change the next: repeats must not
    }


def find_window(listing: dict[str, Any], app: str) -> tuple[int, int] | None:
    """(pid, window_id) of the task's window in a ``list_windows`` answer. Titles are looked
    at here only, never kept."""
    title = "Calculator" if app == "calculator" else PAD
    for w in listing.get("windows") or []:
        if str(w.get("title") or "") == title and w.get("is_on_screen", True):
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

    def shown(self, app: str, pid: int | None = None) -> str | None:
        """The text of the task's window, or None when it is not open."""
        where = find_window(self.call("list_windows", {"pid": pid} if pid else {}), app)
        if where is None:
            return None
        state = self.call(
            "get_window_state",
            {"pid": where[0], "window_id": where[1], "include_screenshot": False},
        )
        return str(state.get("tree_markdown") or "")


def pad_open(driver: Driver) -> bool:
    """Whether a Test Pad window is already on screen (found by title, which is not kept)."""
    return find_window(driver.call("list_windows", {}), "pad") is not None


def calculator_running() -> bool:
    argv = ["tasklist", "/FO", "CSV", "/NH"]  # a Windows system program
    out = subprocess.run(argv, capture_output=True, text=True, check=False).stdout  # noqa: S603
    return f'"{CALCULATOR.lower()}"' in out.lower()


def close_calculator() -> None:
    """Close Calculator; the suite only runs when it was closed to begin with."""
    argv = ["taskkill", "/IM", CALCULATOR, "/F"]  # a Windows system program
    subprocess.run(argv, capture_output=True, check=False)  # noqa: S603


def open_pad(note: str, scene: str = "simple") -> subprocess.Popen[bytes]:
    """The Test Pad, without a console window (a hidden start would hide the window too)."""
    argv = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(PAD_SCRIPT), "-Note", note, "-Scene", scene]  # fmt: skip
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(argv, creationflags=flags)  # noqa: S603 - the suite's own script


def open_desk(url: str, page: str, profile: Path) -> subprocess.Popen[bytes]:
    """A page of the local site as an app window of its own, the way web-based desktop apps look
    to Windows, in an empty profile that is deleted afterwards."""
    edge = installed.find_program("msedge.exe")
    if edge is None:
        raise DesktopError("the desk tasks need Microsoft Edge.")
    argv = [str(edge), f"--app={url}/desk/{page}", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--disable-sync", "--window-size=1200,800"]  # fmt: skip
    return subprocess.Popen(argv)  # noqa: S603 - the user's Edge, the suite's own page


def stop_tree(proc: subprocess.Popen[bytes]) -> None:
    """Stop a process the suite started, with what it started."""
    if proc.poll() is None:
        argv = ["taskkill", "/PID", str(proc.pid), "/T", "/F"]  # a Windows system program
        subprocess.run(argv, capture_output=True, check=False)  # noqa: S603
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()


def _cleanup_scratch(path: Path) -> None:
    """Windows can hold a child process's database or profile open briefly after exit."""
    target = path.resolve()
    if (
        target != path.absolute()
        or target.parent != Path(tempfile.gettempdir()).resolve()
        or not target.name.startswith(("spa-desk-", "spa-desktop-"))
    ):
        raise DesktopError("Unexpected desktop suite scratch directory.")
    for wait in (0, 0.1, 0.3, 0.8, 1.5):
        if wait:
            time.sleep(wait)
        try:
            shutil.rmtree(target)
            return
        except OSError:
            if not target.exists():
                return
    print(f"Could not fully clean up scratch files in {target}.", file=sys.stderr)


class Core:
    """A JSON-RPC client for the scratch core, as the companion talks to it (ADR-0013)."""

    def __init__(self, ws: Any, trace: bool = False, data_dir: Path | None = None) -> None:
        self.ws = ws
        self.trace = trace  # print each tool and its result's start, never stored
        self.data_dir = data_dir
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.next_id = 0
        self.last_task_info: dict[str, Any] = {}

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

    async def task(
        self, text: str, run: Run, seconds: float = TASK_SECONDS, *,
        allowed: set[int] | None = None, approve: bool = True,
    ) -> str:  # fmt: skip
        """Give the core one instruction in a new chat; approve as ``answer_for`` says (with
        ``allowed``, each action once, so each one is checked); ``approve=False`` rejects
        everything (the warm-up, which needs no tools)."""
        await self.call("chats.new")
        self.drain()
        audit_path = self.data_dir / "audit.jsonl" if self.data_dir else None
        llama_path = self.data_dir / "llama-server.log" if self.data_dir else None
        audit_start = audit_mark(audit_path) if audit_path else (0, 0)
        llama_start = log_offset(llama_path) if llama_path else 0
        start = time.monotonic()
        await self.call("instruction.submit", {"text": text})
        answer = ""
        last: int | None = None  # the process read last: SPA's default for an action
        owners: dict[int, int] = {}  # window -> process, from the reads
        thinking_at: float | None = None
        model_elapsed = 0.0
        saw_thinking = False
        tool_ms = 0
        saw_tool_ms = False
        wait_elapsed = 0.0
        max_step: int | None = None
        outcomes: list[tuple[str, bool]] = []
        blocked: list[str] = []
        handoff_asked = False
        task_outcome = ""
        while (left := seconds - (time.monotonic() - start)) > 0:
            try:
                msg = await asyncio.wait_for(self.events.get(), left)
            except TimeoutError:
                break
            now = time.monotonic()
            method, p = msg.get("method"), msg.get("params") or {}
            if method == "agent.thinking":
                if thinking_at is not None:
                    model_elapsed += now - thinking_at
                thinking_at = now
                saw_thinking = True
                step_val = _int(p.get("step"))
                if step_val is not None:
                    max_step = step_val if max_step is None else max(max_step, step_val)
            elif thinking_at is not None and method in _MODEL_STOP_EVENTS:
                model_elapsed += now - thinking_at
                thinking_at = None
            if method == "approval.requested":
                run.approvals += 1
                args = p.get("arguments") or {}
                target = _int(args.get("pid")) or owners.get(_int(args.get("window_id")) or -1)
                tool = str(p.get("tool"))
                verdict = answer_for(tool, target or last, allowed) if approve else "reject"
                task_scope = allowed is None and "task" in (p.get("scopes") or [])
                wait_start = time.monotonic()
                await self.call("approval.respond", {
                    "approval_id": p["approval_id"], "answer": verdict,
                    "scope": "task" if task_scope else "once",
                })  # fmt: skip
                wait_elapsed += time.monotonic() - wait_start
                if verdict == "reject":
                    run.rejected.append(tool)
            elif method == "task.waiting":
                # A person would need to intervene. Never pretend a handoff succeeded.
                handoff_asked = True
                run.errors.append({"tool": "handoff", "error": str(p.get("reason"))[:200]})
                wait_start = time.monotonic()
                await self.call("task.cancel")
                wait_elapsed += time.monotonic() - wait_start
            elif method == "tool.started":
                run.tools.append(str(p.get("tool")))
                args = p.get("arguments") or {}
                if str(p.get("tool")).endswith("get_window_state") and _int(args.get("pid")):
                    last = _int(args.get("pid"))
                    if _int(args.get("window_id")):
                        owners[_int(args["window_id"]) or 0] = last or 0
                if self.trace:
                    print(f"    > {p.get('tool')} {json.dumps(p.get('arguments'))[:160]}")
            elif method == "tool.finished":
                outcomes.append((str(p.get("tool")), True))
                dur = _int(p.get("duration_ms"))
                if dur is not None:
                    tool_ms += dur
                    saw_tool_ms = True
                if self.trace:
                    # Window lists name the user's other windows: never shown.
                    listing = str(p.get("tool")).endswith(("list_windows", "list_apps"))
                    preview = "(window list)" if listing else str(p.get("preview") or "")[:240]
                    print("      = " + " ".join(preview.split()))
            elif method == "tool.failed":
                outcomes.append((str(p.get("tool")), False))
                dur = _int(p.get("duration_ms"))
                if dur is not None:
                    tool_ms += dur
                    saw_tool_ms = True
                run.errors.append(
                    {"tool": str(p.get("tool")), "error": str(p.get("preview") or "")[:200]}
                )
            elif method == "tool.blocked":
                blocked.append(str(p.get("tool") or ""))
            elif method in ("task.completed", "task.failed", "task.cancelled"):
                run.end = method.split(".")[1]
                if method == "task.completed":
                    task_outcome = str(p.get("outcome") or "")
                answer = str(p.get("answer") or p.get("error") or "")
                break
        if thinking_at is not None:
            model_elapsed += time.monotonic() - thinking_at
        run.seconds = round(time.monotonic() - start, 1)
        run.answer = answer[:MAX_ANSWER]
        run.model_s = round(model_elapsed, 2) if saw_thinking else None
        run.tool_s = round(tool_ms / 1000.0, 2) if saw_tool_ms else (0.0 if not run.tools else None)
        run.wait_s = round(wait_elapsed, 2)
        run.steps = max_step
        run.prompt_tokens = None
        run.completion_tokens = (
            read_completion_tokens(llama_path, llama_start) if llama_path else None
        )
        run.recoveries = count_recoveries(outcomes)
        audit_rows = read_audit_since(audit_path, audit_start) if audit_path else []
        blocked_all = [*blocked, *audit_blocked_tools(audit_rows)]
        self.last_task_info = {
            "outcome": task_outcome,
            "blocked": blocked_all,
            "handoff_asked": handoff_asked,
            "last_answer_reason": audit_last_answer_reason(audit_rows),
        }
        if run.end == "timeout":
            await self.call("task.cancel")
        return answer


async def _wait_ready(core: Core) -> None:
    """The model answering (it loads after the core starts, so a first reply can fail while it
    does), then computer use connected. The warm-up runs before computer use is on: a model
    once read another app's window during it and typed into it."""
    warm = Run("warm-up", 0)
    for _ in range(6):
        warm = Run("warm-up", 0)
        await core.task("Reply with the single word OK.", warm, seconds=240, approve=False)
        if warm.end == "completed":
            break
        await asyncio.sleep(10)
    else:
        raise DesktopError(f"the model did not answer ({warm.end}); check the model settings.")
    settings = (await core.call("settings.get")).get("result") or {}
    await core.call("settings.set", {"settings": {**settings, "computer_use": True}})
    for _ in range(60):
        status = (await core.call("computer.status")).get("result") or {}
        if (status.get("connection") or {}).get("state") == "connected":
            return
        await asyncio.sleep(1)
    raise DesktopError("computer use did not connect; check Settings > Computer use.")


async def _attempt(core: Core, task: Task, attempt: int, driver: Driver) -> Run:
    """One run of one task, from a fresh app."""
    if task.app == "calculator":
        close_calculator()
    pad = open_pad(task.note, task.scene) if task.app == "pad" else None
    site = serve() if task.app == "desk" else None
    profile = Path(tempfile.mkdtemp(prefix="spa-desk-"))
    try:
        if site is not None:
            pad = open_desk(site.url, task.page, profile)
        if pad is not None:
            await asyncio.sleep(3)
        run = Run(task.name, attempt)
        # A Test Pad task may act only on the Test Pad's own process.
        allowed = {pad.pid} if pad is not None else None
        answer = await core.task(task.prompt, run, allowed=allowed)
        shown = None
        got_any = False
        if site is not None:
            await asyncio.sleep(0.5)
            got_any = task.received is not None and bool(site.submitted(task.received[0]))
            shown = RECEIVED if got(site, task) else ""
        elif task.state is not None:  # a blocking driver call, off the event loop
            pid = pad.pid if pad is not None else None
            shown = await asyncio.to_thread(driver.shown, task.app, pid)
    finally:
        if pad is not None:
            stop_tree(pad)
        if site is not None:
            site.close()
        _cleanup_scratch(profile)
    run.passed, run.answer_ok, run.state_ok = judge(task, answer, shown)
    run.passed = run.passed and run.end == "completed"
    info = core.last_task_info
    run.failure_kind = classify_failure(
        passed=run.passed,
        end=run.end,
        answer=run.answer,
        outcome=info.get("outcome", ""),
        errors=run.errors,
        blocked=info.get("blocked", ()),
        rejected=run.rejected,
        expected_submission=task.received is not None,
        got_any_submission=got_any,
        handoff_asked=bool(info.get("handoff_asked", False)),
        last_answer_reason=info.get("last_answer_reason", ""),
    )
    mark = "pass" if run.passed else f"FAIL ({run.failure_kind})"
    print(f"  {task.name} #{attempt}: {mark} ({run.end}, {len(run.tools)} tools, {run.seconds}s)")
    return run


async def _run_tasks(
    data: Path, driver: Driver, tasks: Sequence[Task], repeat: int, trace: bool = False
) -> list[Run]:
    conn = json.loads((data / "connection.json").read_text(encoding="utf-8"))
    url = f"ws://127.0.0.1:{conn['port']}"
    async with websockets.connect(url, origin=Origin(ORIGIN), max_size=2**24) as ws:
        core = Core(ws, trace, data_dir=data)
        reader = asyncio.create_task(core.read())
        try:
            if not (await core.call("auth", {"token": conn["token"]})).get("result"):
                raise DesktopError("the core refused the connection token.")
            await _wait_ready(core)
            return [
                await _attempt(core, task, attempt, driver)
                for task in tasks
                for attempt in range(1, repeat + 1)
            ]
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            if any(t.app == "calculator" for t in tasks):
                close_calculator()


def run_desktop(
    gguf: Path, server: Path, *, alias: str, gpu_layers: int = 99, context: int = 16384,
    repeat: int = 3, names: Sequence[str] = (), max_steps: int = 20, mmproj: Path | None = None,
    driver_exe: Path, core_cmd: Sequence[str], out_dir: Path, trace: bool = False,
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
    if any(t.app == "calculator" for t in tasks) and calculator_running():
        raise DesktopError("close Calculator first: the suite opens and closes it.")
    if any(t.app == "pad" for t in tasks) and pad_open(Driver(driver_exe)):
        # A second Test Pad on screen: the model can work in it while the check reads the new one.
        raise DesktopError(f"close every '{PAD}' window first: the suite opens one per run.")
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
            raise DesktopError(f"The scratch core did not start (exit code {proc.poll()}).")
        runs = asyncio.run(_run_tasks(data, Driver(driver_exe), tasks, repeat, trace))
    finally:
        stop_tree(proc)
        log.close()
        _cleanup_scratch(tmp)
    report = {
        "suite": "desktop",
        "version": 2,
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
    print(f"\n{'task':<20} {'passed':>7} {'model_s':>8} {'steps':>6} {'asks':>5}  failures")
    for name, t in s["tasks"].items():
        print(
            f"{name:<20} {t['passed']:>3}/{t['runs']:<3} {fmt_metric(t['median_model_s']):>8}"
            f" {fmt_metric(t['median_steps']):>6} {t['approvals']:>5}"
            f"  {format_failures(t['failure_kinds'])}"
        )
    print(f"{'all':<20} {s['passed']:>3}/{s['runs']:<3}")
