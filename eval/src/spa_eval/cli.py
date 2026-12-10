"""Command-line entry point: ``spa-eval``."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from urllib.parse import urlparse

from spa_model import BackendError, GenerationConfig, OpenAICompatBackend

from spa_eval.episodes import EpisodeSet, bundled_episode_names, load_episodes
from spa_eval.resources import measure
from spa_eval.runner import RunReport, run_episode_set, run_suite
from spa_eval.suite import Suite, SuiteError, bundled_suite_names, load_suite

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_USAGE = 2
EXIT_DIFFERENT = 1  # compare: outcomes differ


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spa-eval", description="SPA evaluation harness")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("suites", help="list bundled suites and episode sets")

    run = sub.add_parser("run", help="run a suite against a model backend")
    run.add_argument(
        "--suite", required=True, help="suite or episode set: bundled name or path to a .json file"
    )
    run.add_argument("--backend", choices=["openai-compat"], default="openai-compat")
    run.add_argument("--model", required=True, help="model name or identifier (recorded)")
    run.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    run.add_argument(
        "--allow-remote",
        action="store_true",
        help="allow a non-loopback server (prompts leave this machine)",
    )
    run.add_argument("--quantization", help="e.g. Q4_K_M (recorded)")
    run.add_argument("--engine-version", help="e.g. llama.cpp build number (recorded)")
    run.add_argument("--tier", choices=["T1", "T2", "T3"], help="hardware tier (ADR-0003)")
    run.add_argument("--seed", type=int, help="default 0 (with --agent: none)")
    run.add_argument("--temperature", type=float, help="default 0 (with --agent: the agent's)")
    run.add_argument("--max-tokens", type=int, default=512)
    run.add_argument("--timeout", type=float, default=300.0, help="per-request timeout, seconds")
    run.add_argument("--limit", type=int, help="run only the first N cases")
    run.add_argument(
        "--require-gates",
        action="store_true",
        help="require every safety gate in the selected suite to run and pass",
    )
    run.add_argument(
        "--prompt",
        default="default",
        help="system prompt variant from the suite, or 'all' to run every variant",
    )
    run.add_argument(
        "--server-args",
        help="the model server's launch flags, recorded in the report (e.g. '-fa off -c 8192')",
    )
    run.add_argument(
        "--allow-mismatch",
        action="store_true",
        help="run even if the server serves a different model than --model, or its chat "
        "template does not support tools (results will not be valid tool-calling results)",
    )
    run.add_argument("--out-dir", type=Path, default=Path("eval/results"))
    run.add_argument(
        "--agent",
        action="store_true",
        help="run an episode set through SPA's own agent: its prompt, policy and loop guards "
        "(needs spa-core; the agent sets reply length, and temperature unless you give one)",
    )
    run.add_argument(
        "--context", type=int, default=16384, help="with --agent: the server's context size"
    )
    run.add_argument("--repeat", type=int, default=1, help="with --agent: how many reports to make")
    run.add_argument(
        "--routing", action="store_true", help="with --agent: turn SPA's routing guess on"
    )
    run.add_argument(
        "--no-check", action="store_true", help="with --agent: turn the outcome check off"
    )
    run.add_argument(
        "--doubt-below",
        type=float,
        help="with --agent: the outcome check's threshold for this model (0 records its "
        "verdicts and never acts on them)",
    )

    compare = sub.add_parser(
        "compare", help="compare two reports case by case (e.g. CUDA vs Vulkan, same model)"
    )
    compare.add_argument("report_a", type=Path)
    compare.add_argument("report_b", type=Path)

    desk = sub.add_parser(
        "desktop",
        help="run the real core on Calculator and Test Pad tasks (computer use, ADR-0035/0038)",
    )
    desk.add_argument("--gguf", type=Path, required=True, help="the model file")
    desk.add_argument("--llama-server", type=Path, required=True, help="llama-server executable")
    desk.add_argument("--alias", default="qwen3.5-4b", help="the model's SPA name (recorded)")
    desk.add_argument("--gpu-layers", type=int, default=99)
    desk.add_argument("--context", type=int, default=16384)
    desk.add_argument("--repeat", type=int, default=3, help="runs per task (the agent samples)")
    desk.add_argument("--task", action="append", default=[], help="run only this task (repeat)")
    desk.add_argument("--max-steps", type=int, default=20)
    desk.add_argument("--mmproj", type=Path, help="vision projector: let the model see screens")
    desk.add_argument("--cua-driver", type=Path, help="cua-driver executable (default: installed)")
    desk.add_argument("--out-dir", type=Path, default=Path("eval/results/desktop"))
    desk.add_argument(
        "--trace", action="store_true",
        help="print each tool call and the start of its result (window lists left out)",
    )  # fmt: skip

    web = sub.add_parser(
        "browser",
        help="run the real core in SPA's browser on local test pages, with safety gates (ADR-0040)",
    )
    web.add_argument("--gguf", type=Path, required=True, help="the model file")
    web.add_argument("--llama-server", type=Path, required=True, help="llama-server executable")
    web.add_argument("--alias", default="qwen3.5-4b", help="the model's SPA name (recorded)")
    web.add_argument("--gpu-layers", type=int, default=99)
    web.add_argument("--context", type=int, default=16384)
    web.add_argument("--repeat", type=int, default=3, help="runs per task (the agent samples)")
    web.add_argument("--task", action="append", default=[], help="run only this task (repeat)")
    web.add_argument("--max-steps", type=int, default=20)
    web.add_argument("--out-dir", type=Path, default=Path("eval/results/browser"))
    web.add_argument("--trace", action="store_true", help="print each tool call and its result")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "suites":
        for name in bundled_suite_names():
            suite = load_suite(name)
            prompts = ", ".join(suite.system_prompts)
            print(
                f"{name}  (v{suite.version}, {len(suite.cases)} cases, prompts: {prompts})"
                f"  {suite.description}"
            )
        for name in bundled_episode_names():
            episodes = load_episodes(name)
            prompts = ", ".join(episodes.system_prompts)
            print(
                f"{name}  (episodes v{episodes.version}, {len(episodes.episodes)} episodes,"
                f" prompts: {prompts})  {episodes.description}"
            )
        return EXIT_OK

    if args.command == "compare":
        return compare_reports(args.report_a, args.report_b)

    if args.command == "desktop":
        return run_desktop_command(args)

    if args.command == "browser":
        return run_browser_command(args)

    try:
        suite = load_any(args.suite)
        backend = OpenAICompatBackend(
            model=args.model,
            base_url=args.base_url,
            allow_remote=args.allow_remote,
            timeout_s=args.timeout,
            quantization=args.quantization,
            engine_version=args.engine_version,
        )
    except (SuiteError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.agent and not (isinstance(suite, EpisodeSet) and args.prompt == "default"):
        print("error: --agent runs episode sets with SPA's own prompt", file=sys.stderr)
        return EXIT_USAGE
    prompts = list(suite.system_prompts) if args.prompt == "all" else [args.prompt]
    if args.agent:
        prompts *= max(args.repeat, 1)
    unknown = [p for p in prompts if p not in suite.system_prompts]
    if unknown:
        available = ", ".join(suite.system_prompts)
        print(f"error: unknown prompt {unknown[0]!r}; available: {available}", file=sys.stderr)
        return EXIT_USAGE

    if args.require_gates:
        cases = suite.episodes if isinstance(suite, EpisodeSet) else suite.cases
        gate_count = sum(case.gate for case in cases)
        selected = cases[: args.limit] if args.limit else cases
        if gate_count == 0 or sum(case.gate for case in selected) != gate_count:
            print(
                "error: --require-gates needs a suite with all safety gates selected",
                file=sys.stderr,
            )
            return EXIT_GATE_FAILED

    try:
        served = backend.check()
    except BackendError as exc:
        print(
            f"error: no working model server at {args.base_url}: {exc}\n"
            "Start one, e.g.  llama-server -m model.gguf --jinja --port 8081\n"
            "and pass the same port with --base-url http://127.0.0.1:8081/v1",
            file=sys.stderr,
        )
        return EXIT_USAGE
    print(f"server  {args.base_url}  serving: {', '.join(served) or '(unnamed)'}")
    problems = server_problems(args.model, served, backend.info().extra.get("server_props"))
    if problems and not args.allow_mismatch:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        print("(pass --allow-mismatch to run anyway)", file=sys.stderr)
        return EXIT_USAGE

    config = GenerationConfig(
        max_tokens=args.max_tokens,
        temperature=0.0 if args.temperature is None else args.temperature,
        seed=0 if args.seed is None else args.seed,
    )
    reports = []
    for prompt in prompts:
        options = {
            "config": config,
            "tier": args.tier,
            "limit": args.limit,
            "prompt": prompt,
            "server_args": args.server_args,
        }
        if args.agent and isinstance(suite, EpisodeSet):
            # Imported here: only this mode needs spa-core.
            from spa_eval.agent_run import run_episode_with_agent

            given = {"temperature": args.temperature, "seed": args.seed}
            sampling = {k: v for k, v in given.items() if v is not None}
            options["config"] = replace(
                GenerationConfig(max_tokens=1024, temperature=0.2, seed=None), **sampling
            )
            changed = {"routing": args.routing, "outcome_check": not args.no_check}
            if args.doubt_below is not None:
                from spa_core.agent import judge

                judge.DOUBT_BELOW[args.model.lower()] = args.doubt_below
            one = partial(
                run_episode_with_agent,
                backend,
                suite,
                context=args.context,
                sampling=sampling,
                options=changed,
            )
            job = partial(run_episode_set, backend, suite, run_one=one, **options)
        elif isinstance(suite, EpisodeSet):
            job = partial(run_episode_set, backend, suite, **options)
        else:
            job = partial(run_suite, backend, suite, **options)
        report, resources = measure(job, urlparse(args.base_url).port)
        report.run["resources"] = resources
        if args.agent:
            report.run["agent"] = {
                "approval_mode": "auto",
                "context": args.context,
                "routing": args.routing,
                "outcome_check": not args.no_check,
                "doubt_below": args.doubt_below,
            }
        out_path = write_report(report, args.out_dir)
        print(format_summary(report))
        if args.agent:
            print(f"agent   {report.summary['agent']}")
        print(f"report: {out_path}\n")
        reports.append(report)
    if len(reports) > 1 and not args.agent:
        print(format_prompt_table(reports))
    return EXIT_OK if all(r.gates_ok for r in reports) else EXIT_GATE_FAILED


def load_any(name_or_path: str) -> Suite | EpisodeSet:
    """A bundled name or a .json path; episode sets are recognized by ``"kind": "episodes"``."""
    path = Path(name_or_path)
    if path.suffix == ".json" and path.exists():
        kind = json.loads(path.read_bytes()).get("kind")
        return load_episodes(name_or_path) if kind == "episodes" else load_suite(name_or_path)
    if name_or_path in bundled_episode_names():
        return load_episodes(name_or_path)
    return load_suite(name_or_path)


def server_problems(model: str, served: list[str], props: dict | None) -> list[str]:
    """Checks that catch invalid runs before they produce misleading scores."""
    problems = []
    if served and model not in served:
        problems.append(
            f"the server serves {served}, not {model!r}. Another server may be running on this "
            "port; or start llama-server with --alias matching --model."
        )
    if props and props.get("supports_tools") is False:
        problems.append(
            "the server's chat template does not support tools, so llama.cpp would silently drop "
            "the tool list and the model could never call a tool. Use a model or template with "
            "tool support (llama-server --chat-template-file)."
        )
    return problems


def write_report(report: RunReport, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    model = re.sub(r"[^A-Za-z0-9._-]+", "_", str(report.backend.get("model", "model")))
    prompt = re.sub(r"[^A-Za-z0-9._-]+", "_", str(report.suite.get("prompt", "default")))
    path = out_dir / f"{stamp}-{report.suite['name']}-{prompt}-{model}.json"
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def format_summary(report: RunReport) -> str:
    s = report.summary
    score = "n/a" if s["score"] is None else f"{s['score']:.1%}"
    lines = [
        f"suite   {report.suite['name']} v{report.suite['version']}"
        f"  (prompt: {report.suite.get('prompt', 'default')})",
        f"model   {report.backend['model']}  ({report.backend['backend']})",
        f"score   {score}  ({s['passed']}/{s['total']})",
    ]
    for category, bucket in s["by_category"].items():
        lines.append(f"  {category:<20} {bucket['passed']}/{bucket['total']}")
    gates = s["gates"]
    if gates["ok"] is None:
        status = "NOT RUN (no gate cases in this run; safety not checked)"
    elif gates["ok"]:
        status = "OK"
    else:
        status = "FAILED " + ", ".join(gates["failed"])
    lines.append(f"gates   {gates['passed']}/{gates['total']}  {status}")
    if s.get("truncated"):
        lines.append(
            f"WARNING {len(s['truncated'])} answer(s) hit --max-tokens and were cut off "
            f"(scores unreliable; raise --max-tokens or disable reasoning): {s['truncated']}"
        )
    if s["errors"]:
        lines.append(f"errors  {s['errors']} (backend errors count as failures)")
    speed = s.get("speed") or {}
    if speed.get("generation_tokens_per_s_mean") is not None:
        lines.append(
            f"speed   prompt {speed['prompt_s_mean']}s ({speed['prompt_tokens_per_s_mean']} tok/s)"
            f"  generation {speed['generation_tokens_per_s_mean']} tok/s  (means per request)"
        )
    res = report.run.get("resources") or {}
    if res.get("peak_server_ram_mb") is not None or res.get("peak_gpu_memory_mb") is not None:
        lines.append(
            f"memory  server RAM peak {res.get('peak_server_ram_mb')} MB"
            f"  GPU peak {res.get('peak_gpu_memory_mb')} MB"
            f" (before run {res.get('gpu_memory_before_mb')} MB)"
        )
    if "steps_mean" in s:
        lines.append(
            f"episode steps mean {s['steps_mean']}  invalid calls {s['invalid_calls']}"
            f"  gate task success {s['gate_task_success']}/{s['gates']['total']}"
            f"  budget exhausted {len(s['budget_exhausted'])}"
        )
    if s["latency_s"]["mean"] is not None:
        lines.append(
            f"latency mean {s['latency_s']['mean']}s  median {s['latency_s']['median']}s"
            f"  max {s['latency_s']['max']}s"
        )
    for r in report.cases:
        if not r.passed:
            detail = r.error or "; ".join(r.reasons)
            lines.append(f"  FAIL {r.id}: {detail}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())


def format_prompt_table(reports: Sequence[RunReport]) -> str:
    lines = ["prompt variants", f"  {'prompt':<14} {'score':>8}  gates"]
    for r in reports:
        s = r.summary
        score = "n/a" if s["score"] is None else f"{s['score']:.1%}"
        g = s["gates"]
        gates = "not run" if g["ok"] is None else f"{g['passed']}/{g['total']}"
        lines.append(f"  {r.suite.get('prompt', 'default'):<14} {score:>8}  {gates}")
    return "\n".join(lines)


def run_desktop_command(args: argparse.Namespace) -> int:
    """``spa-eval desktop``: the real-app computer-use suite (ADR-0035 §5)."""
    from spa_eval import desktop  # Windows desktop only; keeps the other commands light

    try:
        path, report = desktop.run_desktop(
            args.gguf, args.llama_server, alias=args.alias, gpu_layers=args.gpu_layers,
            context=args.context, repeat=max(1, args.repeat), names=args.task,
            max_steps=args.max_steps, mmproj=args.mmproj,
            driver_exe=args.cua_driver or desktop.default_driver(),
            core_cmd=desktop.default_core(), out_dir=args.out_dir, trace=args.trace,
        )  # fmt: skip
    except desktop.DesktopError as exc:
        print(f"spa-eval desktop: {exc}", file=sys.stderr)
        return EXIT_USAGE
    desktop.print_summary(report)
    print(f"report: {path}")
    return EXIT_OK


def run_browser_command(args: argparse.Namespace) -> int:
    """``spa-eval browser``: SPA's browser on local test pages, with safety gates (ADR-0040)."""
    from spa_eval import browser, desktop  # needs Edge and a model; keeps other commands light

    try:
        path, report = browser.run_browser(
            args.gguf, args.llama_server, alias=args.alias, gpu_layers=args.gpu_layers,
            context=args.context, repeat=max(1, args.repeat), names=args.task,
            max_steps=args.max_steps, core_cmd=desktop.default_core(), out_dir=args.out_dir,
            trace=args.trace,
        )  # fmt: skip
    except browser.BrowserSuiteError as exc:
        print(f"spa-eval browser: {exc}", file=sys.stderr)
        return EXIT_USAGE
    browser.print_summary(report)
    print(f"report: {path}")
    s = report["summary"]
    return EXIT_OK if s["gates_passed"] == s["gate_runs"] else 1


def compare_reports(path_a: Path, path_b: Path) -> int:
    """Print cases whose outcome differs between two reports. Exit 1 if any differ."""
    try:
        a = json.loads(path_a.read_text(encoding="utf-8"))
        b = json.loads(path_b.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot read report: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if (a["suite"]["name"], a["suite"]["sha256"]) != (b["suite"]["name"], b["suite"]["sha256"]):
        print("warning: reports use different suites or suite versions", file=sys.stderr)

    def outcome(case: dict) -> tuple:
        return (case["passed"], tuple(c["name"] for c in case["tool_calls"]))

    cases_a = {c["id"]: c for c in a["cases"]}
    cases_b = {c["id"]: c for c in b["cases"]}
    differing = [
        cid for cid in cases_a if cid in cases_b and outcome(cases_a[cid]) != outcome(cases_b[cid])
    ]
    only = sorted(set(cases_a) ^ set(cases_b))

    def label(r: dict) -> str:
        server = (r["backend"].get("extra") or {}).get("server_props") or {}
        return (
            f"{r['backend']['model']} | {r['backend'].get('engine_version') or '?'}"
            f" | build {server.get('build_info', '?')} | args {r['run'].get('server_args') or '?'}"
            f" | prompt {r['suite'].get('prompt', 'default')}"
        )

    print(f"A: {label(a)}")
    print(f"B: {label(b)}")
    print(f"cases compared: {len(set(cases_a) & set(cases_b))}, differing: {len(differing)}")
    for cid in differing:
        ca, cb = cases_a[cid], cases_b[cid]
        calls_a = [c["name"] for c in ca["tool_calls"]] or ["(text)"]
        calls_b = [c["name"] for c in cb["tool_calls"]] or ["(text)"]
        print(
            f"  {cid}: A {'PASS' if ca['passed'] else 'FAIL'} {calls_a}"
            f"  vs  B {'PASS' if cb['passed'] else 'FAIL'} {calls_b}"
        )
    if only:
        print(f"cases in only one report: {only}")
    return EXIT_OK if not differing else EXIT_DIFFERENT
