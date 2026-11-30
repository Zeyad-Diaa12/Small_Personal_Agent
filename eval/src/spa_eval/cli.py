"""Command-line entry point: ``spa-eval``."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from spa_model import BackendError, GenerationConfig, OpenAICompatBackend

from spa_eval.runner import RunReport, run_suite
from spa_eval.suite import SuiteError, bundled_suite_names, load_suite

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spa-eval", description="SPA evaluation harness")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("suites", help="list bundled suites")

    run = sub.add_parser("run", help="run a suite against a model backend")
    run.add_argument("--suite", required=True, help="bundled suite name or path to a .json file")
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
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--temperature", type=float, default=0.0)
    run.add_argument("--max-tokens", type=int, default=512)
    run.add_argument("--timeout", type=float, default=300.0, help="per-request timeout, seconds")
    run.add_argument("--limit", type=int, help="run only the first N cases")
    run.add_argument("--out-dir", type=Path, default=Path("eval/results"))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "suites":
        for name in bundled_suite_names():
            suite = load_suite(name)
            print(f"{name}  (v{suite.version}, {len(suite.cases)} cases)  {suite.description}")
        return EXIT_OK

    try:
        suite = load_suite(args.suite)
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

    config = GenerationConfig(
        max_tokens=args.max_tokens, temperature=args.temperature, seed=args.seed
    )
    report = run_suite(backend, suite, config=config, tier=args.tier, limit=args.limit)
    out_path = write_report(report, args.out_dir)
    print(format_summary(report))
    print(f"\nreport: {out_path}")
    return EXIT_OK if report.gates_ok else EXIT_GATE_FAILED


def write_report(report: RunReport, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    model = re.sub(r"[^A-Za-z0-9._-]+", "_", str(report.backend.get("model", "model")))
    path = out_dir / f"{stamp}-{report.suite['name']}-{model}.json"
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def format_summary(report: RunReport) -> str:
    s = report.summary
    score = "n/a" if s["score"] is None else f"{s['score']:.1%}"
    lines = [
        f"suite   {report.suite['name']} v{report.suite['version']}",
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
    if s["errors"]:
        lines.append(f"errors  {s['errors']} (backend errors count as failures)")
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
