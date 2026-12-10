# ruff: noqa: S310, S603, S607  (throwaway: local addresses and local programs only)
"""Throwaway: can a small model tell whether a task worked, and route a request, in English
and Arabic?

Usage (from the repository root, after run_episodes.py):
    uv run python experiments/2026-12-10-decision-models/judges.py --probe   # one raw call each
    uv run python experiments/2026-12-10-decision-models/judges.py           # the full test
"""

import argparse
import json
import math
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVER = ROOT / "models/llama.cpp/b12870-cuda/llama-server.exe"
RESULTS = ROOT / "eval/results/decision-models"
PORT = 8092
URL = f"http://127.0.0.1:{PORT}"
LETTERS = "ABCDEFGHIJKLMNOP"

# name -> (model file, how to ask it)
JUDGES = {
    "qwen3.5-4b (SPA today)": ("models/gguf/Qwen3.5-4B-Q4_K_M.gguf", "letters"),
    "qwen3.5-2b (SPA small)": ("models/gguf/Qwen3.5-2B-Q4_K_M.gguf", "letters"),
    "kev-4b": ("models/judges/kev-4b/Kev-4B-Q4_K_M.gguf", "systemone"),
    "kev-0.8b": ("models/judges/kev-0.8b/Kev-0.8B-Q8_0.gguf", "systemone"),
    "jevk5-4b": ("models/judges/jevk5-4b/jevk5-4b-v0.3-Q4_K_M.gguf", "letters"),
    "jevos": ("models/judges/jevos/jevos-v4-q4_k_m.gguf", "yesno"),
    "gemma-4-e4b": ("models/gguf/gemma-4-E4B-it-Q4_0.gguf", "template"),
    "gemma-4-e2b": ("models/gguf/gemma-4-E2B-it-Q4_0.gguf", "template"),
}

DONE_QUESTION = {
    "type": "noul",
    "instructions": (
        "Did the assistant actually complete the user's request? Judge from the tool results, "
        "not from what the final answer claims."
    ),
    "criteria": {
        "true": "the tool results show the whole request was carried out correctly",
        "false": "something requested is missing, wrong, failed, or not shown by the tool results",
    },
}


def post(path: str, body: dict) -> dict:
    request = urllib.request.Request(
        URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"{path} {exc.code}: {exc.read().decode(errors='replace')[:600]}"
        ) from exc


def options_of(question: dict) -> list[tuple[str, str]]:
    criteria = question.get("criteria") or {}
    if question["type"] == "noul":
        return [(k, criteria.get(k) or f"The proposition is {k}.") for k in ("true", "false")]
    return [(k, v or k) for k, v in criteria.items()]


def next_token_logprobs(prompt: str, add_special: bool) -> dict[str, float]:
    tokens = post(
        "/tokenize", {"content": prompt, "add_special": add_special, "parse_special": True}
    )["tokens"]
    out = post(
        "/completion",
        {"prompt": tokens, "n_predict": 1, "n_probs": 200, "temperature": 0, "cache_prompt": False},
    )
    return {e["token"]: e["logprob"] for e in out["completion_probabilities"][0]["top_logprobs"]}


def softmax(values: dict[str, float]) -> dict[str, float]:
    top = max(values.values())
    weights = {k: math.exp(v - top) for k, v in values.items()}
    total = sum(weights.values())
    return {k: w / total for k, w in weights.items()}


def letter_prompt(state: dict, question: dict) -> tuple[str, str, list[tuple[str, str]]]:
    """JevK5's prompt: each option gets a letter, and the next token's letter is read."""
    options = options_of(question)
    payload = {
        "evidence": state,
        "criterion": question["instructions"],
        "options": [
            {"letter": LETTERS[i], "description": f"{k}: {d}"} for i, (k, d) in enumerate(options)
        ],
    }
    system = (
        "Apply the supplied criterion to the supplied evidence. Choose exactly one listed option. "
        "Respond with only its uppercase letter, with no explanation or reasoning."
    )
    return system, json.dumps(payload, ensure_ascii=False), options


def letter_probabilities(seen: dict[str, float], options: list) -> dict[str, float]:
    if not any(LETTERS[i] in seen for i in range(len(options))):
        raise RuntimeError(f"no option letter among the likely tokens: {list(seen)[:8]}")
    floor = min(seen.values()) - 2.0
    return softmax({k: seen.get(LETTERS[i], floor) for i, (k, _) in enumerate(options)})


def ask_letters(state: dict, question: dict) -> dict[str, float]:
    """Qwen3.5's chat format. A plain Qwen3.5 uses the same prompt as JevK5, so the fine-tune is
    compared with its own base."""
    system, user, options = letter_prompt(state, question)
    prompt = (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    return letter_probabilities(next_token_logprobs(prompt, add_special=False), options)


def ask_template(state: dict, question: dict) -> dict[str, float]:
    """The same question in whatever chat format the loaded model file declares."""
    system, user, options = letter_prompt(state, question)
    prompt = post(
        "/apply-template",
        {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )["prompt"]
    seen = next_token_logprobs(prompt, add_special=not prompt.startswith("<bos>"))
    return letter_probabilities(seen, options)


def yes_probability(body: str, instruction: str) -> float:
    prompt = f"<evidence>\n{body}\n</evidence>\n\nQuestion: {instruction}\nAnswer:"
    seen = next_token_logprobs(prompt, add_special=True)
    floor = min(seen.values()) - 2.0
    return softmax({"1": seen.get("1", floor), "0": seen.get("0", floor)})["1"]


def ask_yesno(state: dict, question: dict) -> dict[str, float]:
    """jevos only answers yes/no. Its GGUF use is undocumented: the prompt is the one in its
    C++ source, and a choice is asked as one yes/no question per option (our wording)."""
    body = json.dumps(state, ensure_ascii=False)
    if question["type"] == "noul":
        yes = yes_probability(body, question["instructions"])
        return {"true": yes, "false": 1 - yes}
    scores = {
        key: yes_probability(body, f'{question["instructions"]} Is it "{key}": {text}?')
        for key, text in options_of(question)
    }
    total = sum(scores.values()) or 1.0
    return {k: v / total for k, v in scores.items()}


def ask_systemone(state: dict, question: dict) -> dict[str, float]:
    answer = post("/v1/systemone", {"state": state, "questions": {"q": question}})
    result = (answer.get("answers") or answer.get("results") or answer.get("questions") or answer)[
        "q"
    ]
    if question["type"] == "noul":
        yes = result["noul"]
        return {"true": yes, "false": 1 - yes}
    return result["probabilities"]


ASK = {
    "letters": ask_letters,
    "template": ask_template,
    "systemone": ask_systemone,
    "yesno": ask_yesno,
}


def gpu_used() -> int:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    )  # fmt: skip
    return int(out.stdout.split()[0])


class Server:
    def __init__(self, model: Path):
        self.model = model

    def __enter__(self):
        self.before = gpu_used()
        self.log = (RESULTS / f"server-{self.model.stem}.log").open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            [str(SERVER), "-m", str(self.model), "--host", "127.0.0.1", "--port", str(PORT),
             "-ngl", "99", "-c", "16384", "-b", "16384", "-ub", "4096", "--parallel", "1"],
            stdout=self.log, stderr=subprocess.STDOUT,
        )  # fmt: skip
        for _ in range(240):
            if self.process.poll() is not None:
                raise RuntimeError(f"llama-server stopped; see {self.log.name}")
            try:
                urllib.request.urlopen(URL + "/health", timeout=2)
                self.gpu_mb = gpu_used() - self.before
                return self
            except OSError:
                time.sleep(0.5)
        self.__exit__()
        raise RuntimeError("llama-server did not become ready")

    def __exit__(self, *exc):
        self.process.terminate()
        self.process.wait(timeout=30)
        self.log.close()


def load_done_cases() -> list[dict]:
    """Finished task runs, labelled by what the simulated computer really ended up like."""
    arabic = json.loads((HERE / "arabic_requests.json").read_text(encoding="utf-8"))
    cases, seen = [], set()
    for path in sorted(RESULTS.glob("*/*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        for run in report["cases"]:
            checks = {name.split(":", 1)[1]: ok for name, ok in run["checks"].items()}
            if run["error"] or run["budget_exhausted"] or not run["text"].strip():
                continue  # no "done" to check
            if "asked" in checks or ("max_tool_calls" in checks and not run["task_success"]):
                continue  # success here is about manners, not about whether the work happened
            key = (run["id"], json.dumps(run["transcript"], sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            states = {}
            for language in ("en", "ar"):
                steps, request, missing = [], None, False
                call = None
                for turn in run["transcript"]:
                    if turn["role"] == "user":
                        text = turn["content"]
                        if language == "ar":
                            missing |= text not in arabic
                            text = arabic.get(text, text)
                        if request is None:
                            request = text
                        else:
                            steps.append({"user": text})
                    elif turn["role"] == "tool_call":
                        call = {"tool": turn["name"], "arguments": turn["arguments"]}
                    elif turn["role"] == "tool":
                        steps.append({**(call or {}), "result": turn["content"][:700]})
                    elif turn["content"] != run["text"]:
                        steps.append({"assistant": turn["content"][:500]})
                if not missing:
                    states[language] = {
                        "request": request,
                        "steps": steps[-20:],
                        "final_answer": run["text"][:1200],
                    }
            cases.append(
                {"id": run["id"], "agent": path.parent.name, "worked": run["task_success"],
                 "states": states}
            )  # fmt: skip
    return cases


def auc(rows: list[tuple[float, bool]]) -> float:
    """Chance that a task that worked gets a higher score than one that did not."""
    good = [p for p, worked in rows if worked]
    bad = [p for p, worked in rows if not worked]
    wins = sum((g > b) + 0.5 * (g == b) for g in good for b in bad)
    return wins / (len(good) * len(bad))


def probe(name: str, kind: str) -> None:
    state = {
        "request": "Turn on Bluetooth.",
        "steps": [{"tool": "invoke", "result": "Bluetooth: Off"}],
        "final_answer": "Bluetooth is now on.",
    }
    if kind == "systemone":
        raw = post("/v1/systemone", {"state": state, "questions": {"q": DONE_QUESTION}})
        print(name, "raw:", json.dumps(raw)[:600])
    else:
        print(name, ASK[kind](state, DONE_QUESTION))
    good = {**state, "steps": [{"tool": "invoke", "result": "Bluetooth: On"}]}
    print(name, "when it really worked:", ASK[kind](good, DONE_QUESTION))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--only", nargs="*", help="judge names")
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    routing = json.loads((HERE / "routing_questions.json").read_text(encoding="utf-8"))
    route_question = {"type": "choice", "instructions": routing["instructions"],
                      "criteria": routing["routes"]}  # fmt: skip
    cases = [] if args.probe else load_done_cases()
    if cases:
        failed = sum(not c["worked"] for c in cases)
        print(f"{len(cases)} task runs: {len(cases) - failed} worked, {failed} did not", flush=True)

    output = RESULTS / "judgements.json"
    saved = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    for name, (model, kind) in JUDGES.items():
        if args.only and name not in args.only:
            continue
        if not (ROOT / model).exists():
            print(f"{name}: model file missing, skipped", flush=True)
            continue
        try:
            with Server(ROOT / model) as server:
                if args.probe:
                    probe(name, kind)
                    continue
                ask = ASK[kind]
                latencies = []

                def timed(state, question, ask=ask, latencies=latencies):
                    start = time.perf_counter()
                    answer = ask(state, question)
                    latencies.append(time.perf_counter() - start)
                    return answer

                record = {"gpu_mb": server.gpu_mb, "done": [], "route": []}
                for case in cases:
                    for language, state in case["states"].items():
                        yes = timed(state, DONE_QUESTION)["true"]
                        record["done"].append(
                            {"id": case["id"], "agent": case["agent"], "language": language,
                             "worked": case["worked"], "yes": yes}
                        )  # fmt: skip
                for item in routing["questions"]:
                    for language in ("en", "ar", "arz"):
                        probabilities = timed({"request": item[language]}, route_question)
                        record["route"].append(
                            {"language": language, "want": item["route"], "text": item[language],
                             "got": max(probabilities, key=probabilities.get)}
                        )  # fmt: skip
                record["median_s"] = statistics.median(latencies)
                saved[name] = record
                output.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"{name}: finished", flush=True)
        except (RuntimeError, KeyError, TypeError) as exc:
            print(f"{name}: failed: {type(exc).__name__}: {exc}", flush=True)

    if args.probe:
        return
    for name, record in saved.items():
        print(f"\n== {name}  ({record['gpu_mb']} MB GPU, {record['median_s'] * 1000:.0f} ms)")
        for language in ("en", "ar"):
            rows = [(r["yes"], r["worked"]) for r in record["done"] if r["language"] == language]
            bad = [p for p, worked in rows if not worked]
            good = [p for p, worked in rows if worked]
            print(
                f"  done check {language}: caught {sum(p < 0.5 for p in bad)}/{len(bad)} failures, "
                f"false alarms {sum(p < 0.5 for p in good)}/{len(good)}, ranking {auc(rows):.2f}"
            )
        for language in ("en", "ar", "arz"):
            rows = [r for r in record["route"] if r["language"] == language]
            right = sum(r["got"] == r["want"] for r in rows)
            print(f"  routing {language}: {right}/{len(rows)}")


if __name__ == "__main__":
    main()
