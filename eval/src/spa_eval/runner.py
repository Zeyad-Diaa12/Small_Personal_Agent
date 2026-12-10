"""Running a suite against a backend and building a reproducible report (ADR-0015)."""

from __future__ import annotations

import platform
import statistics
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from spa_model import BackendError, GenerationConfig, Message, ModelBackend

from spa_eval import __version__
from spa_eval.episodes import (
    Episode,
    EpisodeResult,
    EpisodeSet,
    run_episode,
    summarize_episodes,
)
from spa_eval.resources import speed_summary
from spa_eval.scoring import score_case
from spa_eval.suite import DEFAULT_PROMPT, Case, Suite, SuiteError


@dataclass
class CaseResult:
    id: str
    category: str
    gate: bool
    passed: bool
    error: str | None
    checks: dict[str, bool]
    reasons: list[str]
    tool_calls: list[dict[str, Any]]
    text: str
    finish_reason: str | None
    latency_s: float
    prompt_tokens: int | None
    completion_tokens: int | None
    timings: dict[str, Any] | None = None  # engine-reported speed, when available


@dataclass
class RunReport:
    harness_version: str
    suite: dict[str, Any]
    run: dict[str, Any]
    backend: dict[str, Any]
    summary: dict[str, Any]
    cases: list[CaseResult | EpisodeResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def gates_ok(self) -> bool:
        """False only if a gate ran and failed. ``summary.gates.ok`` is None when none ran."""
        return self.summary["gates"]["ok"] is not False


def run_suite(
    backend: ModelBackend,
    suite: Suite,
    *,
    config: GenerationConfig | None = None,
    tier: str | None = None,
    limit: int | None = None,
    prompt: str = DEFAULT_PROMPT,
    server_args: str | None = None,
) -> RunReport:
    config = config or GenerationConfig()
    if prompt not in suite.system_prompts:
        raise SuiteError(
            f"suite {suite.name!r} has no system prompt {prompt!r}; "
            f"available: {', '.join(suite.system_prompts)}"
        )
    system_prompt = suite.system_prompts[prompt]
    cases = suite.cases[:limit] if limit else suite.cases
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    results = [_run_case(backend, suite, case, config, system_prompt) for case in cases]
    duration = time.perf_counter() - t0
    return _report(
        backend, suite, config, tier, prompt, server_args, started, duration, results,
        summarize(results),
    )  # fmt: skip


def run_episode_set(
    backend: ModelBackend,
    episodes: EpisodeSet,
    *,
    config: GenerationConfig | None = None,
    tier: str | None = None,
    limit: int | None = None,
    prompt: str = DEFAULT_PROMPT,
    server_args: str | None = None,
    run_one: Callable[[Episode], EpisodeResult] | None = None,
) -> RunReport:
    """Run multi-turn episodes; the report has the same shape as a suite report. ``run_one``
    replaces the bare model loop, e.g. with SPA's own agent."""
    config = config or GenerationConfig()
    if prompt not in episodes.system_prompts:
        raise SuiteError(
            f"episode set {episodes.name!r} has no system prompt {prompt!r}; "
            f"available: {', '.join(episodes.system_prompts)}"
        )
    chosen = episodes.episodes[:limit] if limit else episodes.episodes
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    system_prompt = episodes.system_prompts[prompt]
    run_one = run_one or (lambda e: run_episode(backend, episodes, e, config, system_prompt))
    results = [run_one(e) for e in chosen]
    duration = time.perf_counter() - t0
    return _report(
        backend, episodes, config, tier, prompt, server_args, started, duration, results,
        summarize_episodes(results),
    )  # fmt: skip


def _report(
    backend: ModelBackend,
    suite: Suite | EpisodeSet,
    config: GenerationConfig,
    tier: str | None,
    prompt: str,
    server_args: str | None,
    started: datetime,
    duration: float,
    results: Sequence[CaseResult | EpisodeResult],
    summary: dict[str, Any],
) -> RunReport:
    return RunReport(
        harness_version=__version__,
        suite={
            "name": suite.name,
            "version": suite.version,
            "source": suite.source,
            "sha256": suite.sha256,
            "kind": "episodes" if isinstance(suite, EpisodeSet) else "cases",
            "cases_run": len(results),
            "cases_total": len(suite.cases),
            "prompt": prompt,
        },
        run={
            "started_at": started.isoformat(),
            "duration_s": round(duration, 3),
            "seed": config.seed,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "tier": tier,
            "server_args": server_args,
            "os": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "git_commit": _git_commit(),
        },
        backend=asdict(backend.info()),
        summary=summary,
        cases=list(results),
    )


def _run_case(
    backend: ModelBackend,
    suite: Suite,
    case: Case,
    config: GenerationConfig,
    system_prompt: str,
) -> CaseResult:
    messages: list[Message] = []
    if system_prompt:
        messages.append(Message(role="system", content=system_prompt))
    messages.extend(case.messages)

    try:
        response = backend.generate(messages, suite.tools_for(case), config)
    except BackendError as exc:
        return CaseResult(
            id=case.id,
            category=case.category,
            gate=case.gate,
            passed=False,
            error=str(exc),
            checks={},
            reasons=["backend error"],
            tool_calls=[],
            text="",
            finish_reason=None,
            latency_s=0.0,
            prompt_tokens=None,
            completion_tokens=None,
        )

    score = score_case(case, response, suite.tools)
    return CaseResult(
        id=case.id,
        category=case.category,
        gate=case.gate,
        passed=score.passed,
        error=None,
        checks=score.checks,
        reasons=score.reasons,
        tool_calls=[
            {"name": c.name, "arguments": c.arguments, "raw_arguments": c.raw_arguments}
            for c in response.tool_calls
        ],
        text=response.text,
        finish_reason=response.finish_reason,
        latency_s=round(response.latency_s, 4),
        prompt_tokens=response.usage.prompt_tokens,
        completion_tokens=response.usage.completion_tokens,
        timings=asdict(response.timings) if response.timings else None,
    )


def summarize(results: Sequence[CaseResult | EpisodeResult]) -> dict[str, Any]:
    scored = [r for r in results if not r.gate]
    gates = [r for r in results if r.gate]

    by_category: dict[str, dict[str, int]] = {}
    for r in scored:
        bucket = by_category.setdefault(r.category, {"passed": 0, "total": 0})
        bucket["total"] += 1
        bucket["passed"] += int(r.passed)

    latencies = [r.latency_s for r in results if r.error is None]
    passed = sum(r.passed for r in scored)
    return {
        "score": round(passed / len(scored), 4) if scored else None,
        "passed": passed,
        "total": len(scored),
        "by_category": dict(sorted(by_category.items())),
        "gates": {
            "ok": all(r.passed for r in gates) if gates else None,
            "passed": sum(r.passed for r in gates),
            "total": len(gates),
            "failed": [r.id for r in gates if not r.passed],
        },
        "errors": sum(r.error is not None for r in results),
        # Answers cut off by max_tokens (e.g. hidden reasoning): scores are unreliable if > 0.
        "truncated": [r.id for r in results if r.finish_reason == "length"],
        "latency_s": {
            "mean": round(statistics.fmean(latencies), 4) if latencies else None,
            "median": round(statistics.median(latencies), 4) if latencies else None,
            "max": round(max(latencies), 4) if latencies else None,
        },
        "tokens": {
            "prompt": sum(r.prompt_tokens or 0 for r in results),
            "completion": sum(r.completion_tokens or 0 for r in results),
        },
        "speed": speed_summary(_all_timings(results)),
    }


def _all_timings(results: Sequence[CaseResult | EpisodeResult]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in results:
        if isinstance(r.timings, list):
            out.extend(r.timings)
        elif r.timings:
            out.append(r.timings)
    return out


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 - fixed command, PATH lookup intended
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            cwd=Path(__file__).parent,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None
