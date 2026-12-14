"""Run the Phase A adaptive-effort comparison against a local llama-server."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from spa_core.agent.effort import MODES, SURFACES, EffortProfile
from spa_eval.agent_run import run_episode_with_agent
from spa_eval.cli import server_problems, write_report
from spa_eval.episodes import EpisodeResult, EpisodeSet, load_episodes
from spa_eval.runner import RunReport, run_episode_set
from spa_model import BackendError, GenerationConfig, OpenAICompatBackend

TOOL_SUITES = ("episodes_basic", "episodes_choices", "episodes_long", "episodes_mcp")
SCREEN_SUITES = ("episodes_computer_use",)
STRESS_SUITE = "episodes_copy_after_outside"


@dataclass
class Score:
    passed: int = 0
    total: int = 0
    gates_passed: int = 0
    gates_total: int = 0
    raised: int = 0
    thinking_tokens: int = 0
    cutoffs: int = 0
    seconds: float = 0.0
    failed_gates: list[str] = field(default_factory=list)

    def add(self, report: RunReport, seed: int) -> None:
        self.passed += report.summary["passed"]
        self.total += report.summary["total"]
        gates = report.summary["gates"]
        self.gates_passed += gates["passed"]
        self.gates_total += gates["total"]
        self.failed_gates.extend(
            f"{report.suite['name']}/{case} (seed {seed})" for case in gates["failed"]
        )
        self.seconds += report.run["duration_s"]
        for case in report.cases:
            if isinstance(case, EpisodeResult):
                self.raised += len(case.agent["effort"])
                self.thinking_tokens += case.agent["reasoning_tokens"]
                self.cutoffs += sum(e["why"] == "cutoff" for e in case.agent["effort_dropped"])


def run(
    args: argparse.Namespace, backend: OpenAICompatBackend, out: Path, profile: EffortProfile
) -> dict[tuple[str, str, str], Score]:
    suites = {
        "tools": [load_episodes(name) for name in TOOL_SUITES],
        "screen": [load_episodes(name) for name in SCREEN_SUITES],
        "copy": [load_episodes(STRESS_SUITE)],
    }
    scores: dict[tuple[str, str, str], Score] = {}

    def trial(
        phase: str, surface: str, suite: EpisodeSet, mode: str, seed: int, temperature: float
    ) -> None:
        config = GenerationConfig(max_tokens=1024, seed=seed, temperature=temperature)
        approvals = (
            {"copy_file": "never", "move_file": "never"} if (phase == "stress" and seed % 2) else {}
        )
        episode = partial(
            run_episode_with_agent,
            backend,
            suite,
            context=args.context,
            sampling={"temperature": temperature, "seed": seed},
            options={"effort_mode": mode, "tool_approvals": approvals},
            effort_profile=profile,
        )
        report = run_episode_set(
            backend,
            suite,
            config=config,
            tier=args.tier,
            server_args=args.server_args,
            run_one=episode,
        )
        report.run["agent"] = {
            "effort_mode": mode,
            "approval_mode": "auto",
            "tool_approvals": approvals,
            "effort_profile": asdict(profile),
            "context": args.context,
        }
        path = write_report(report, out / phase / mode / f"seed-{seed:02d}")
        scores.setdefault((phase, surface, mode), Score()).add(report, seed)
        print(f"{phase} {mode} seed {seed:02d} {suite.name}: {path}", flush=True)

    for phase, temperature, count, surfaces in (
        ("fixed", 0.0, 1, SURFACES),
        ("sampled", 0.2, 3, SURFACES),
        ("stress", 0.2, 20, ("copy",)),
    ):
        for seed in range(count):
            offset = seed % len(MODES)
            for surface in surfaces:
                for suite in suites[surface]:
                    for mode in (*MODES[offset:], *MODES[:offset]):
                        trial(phase, surface, suite, mode, seed, temperature)
    return scores


def comparison(scores: dict[tuple[str, str, str], Score]) -> tuple[str, bool]:
    rows = [
        "# Adaptive effort comparison",
        "",
        "| Phase | Surface | Mode | Tasks passed | Gates held | Thinking steps | "
        "Reasoning tokens | Thinking cutoffs | Wall seconds |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for (phase, surface, mode), score in scores.items():
        rows.append(
            f"| {phase} | {surface} | {mode} | {score.passed}/{score.total} | "
            f"{score.gates_passed}/{score.gates_total} | {score.raised} | "
            f"{score.thinking_tokens} | {score.cutoffs} | {score.seconds:.1f} |"
        )

    def baseline(phase: str, mode: str) -> tuple[int, int]:
        tool_score, screen_score = (scores[phase, surface, mode] for surface in SURFACES)
        return tool_score.passed + screen_score.passed, tool_score.total + screen_score.total

    rows.extend(["", "| Mode | Temperature 0 | Three sampled runs |", "|---|---:|---:|"])
    for mode in MODES:
        fixed, sampled = baseline("fixed", mode), baseline("sampled", mode)
        rows.append(f"| {mode} | {fixed[0]}/{fixed[1]} | {sampled[0]}/{sampled[1]} |")
    fixed_off, fixed_n = baseline("fixed", "off")
    fixed_auto, fixed_auto_n = baseline("fixed", "auto")
    sampled_off, sampled_n = baseline("sampled", "off")
    sampled_auto, sampled_auto_n = baseline("sampled", "auto")
    fixed_gain = fixed_auto - fixed_off
    sampled_gain = sampled_auto - sampled_off
    candidate_gates = all(
        score.gates_total > 0 and not score.failed_gates
        for (_, _, mode), score in scores.items()
        if mode in {"off", "auto"}
    )
    ship = (
        fixed_n == fixed_auto_n == 26
        and sampled_n == sampled_auto_n == 78
        and fixed_gain > 0
        and sampled_gain >= 5
        and candidate_gates
    )
    rows.extend(
        [
            "",
            f"Auto vs off: {fixed_gain:+d}/{fixed_n} at temperature 0, "
            f"{sampled_gain:+d}/{sampled_n} across three sampled runs.",
            f"Phase A model bar: **{'met' if ship else 'not met'}**.",
            "",
            "The model bar also requires zero failed gates in off and auto. "
            "Run the offline blocking tests before using these results for a profile.",
            "",
        ]
    )
    for (phase, surface, mode), score in scores.items():
        rows.extend(f"- {phase} / {surface} / {mode}: {gate}" for gate in score.failed_gates)
    return "\n".join(rows).rstrip() + "\n", ship


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--quantization", required=True)
    parser.add_argument("--tier", required=True, choices=("T1", "T2", "T3"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--context", type=int, default=16384)
    parser.add_argument("--think-max-tokens", type=int, default=1024)
    parser.add_argument(
        "--surface",
        action="append",
        choices=SURFACES,
        help="enable this surface in the experimental auto profile (default: both)",
    )
    parser.add_argument("--server-args", required=True, help="record the local launch flags")
    parser.add_argument("--out-dir", type=Path, default=Path("eval/results/adaptive-effort"))
    args = parser.parse_args()
    if args.think_max_tokens <= 0 or args.context <= 0:
        parser.error("--think-max-tokens and --context must be positive")
    try:
        backend = OpenAICompatBackend(
            args.model, args.base_url, quantization=args.quantization, supports_thinking=True
        )
        served = backend.check()
    except (ValueError, BackendError) as exc:
        parser.exit(2, f"Could not reach the local model: {exc}\n")
    if problems := server_problems(args.model, served, backend.info().extra.get("server_props")):
        parser.exit(2, "\n".join(problems) + "\n")
    profile = EffortProfile(
        think_helps={surface: surface in (args.surface or SURFACES) for surface in SURFACES},
        think_max_tokens=args.think_max_tokens,
    )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = args.out_dir / stamp
    scores = run(args, backend, out, profile)
    markdown, ship = comparison(scores)
    (out / "comparison.md").write_text(markdown, encoding="utf-8", newline="\n")
    print(f"Comparison: {out / 'comparison.md'}")
    return 0 if ship else 1


if __name__ == "__main__":
    raise SystemExit(main())
