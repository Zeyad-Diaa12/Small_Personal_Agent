"""Probe llama.cpp's per-request thinking switch and prompt-cache counters on loopback."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_entry",
        "description": "Find the fixture entry with the supplied number.",
        "parameters": {
            "type": "object",
            "properties": {"entry": {"type": "integer"}},
            "required": ["entry"],
            "additionalProperties": False,
        },
    },
}
MESSAGES = [
    {
        "role": "system",
        "content": "Use the fixture index below. Answer using the lookup_entry tool.\n"
        + "\n".join(f"Entry {i} is stored in bin {i * 17 % 431}." for i in range(256)),
    },
    {
        "role": "user",
        "content": "Call lookup_entry with the entry number equal to the product of 17 and 11.",
    },
]


def observe(body: dict[str, Any], seconds: float) -> dict[str, Any]:
    choice = body["choices"][0]
    message = choice["message"]
    content = str(message.get("content") or "")
    calls = message.get("tool_calls") or []
    correct_call = False
    if len(calls) == 1:
        function = calls[0].get("function") or {}
        try:
            args = json.loads(function.get("arguments", ""))
        except (TypeError, ValueError):
            args = None
        correct_call = function.get("name") == "lookup_entry" and args == {"entry": 187}
    usage = body.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    timing = body.get("timings") or {}
    prompt_n = timing.get("prompt_n")
    prompt_tokens = usage.get("prompt_tokens")
    cached = details.get("cached_tokens")
    reprocessed, source = None, None
    if isinstance(prompt_n, int):
        reprocessed, source = prompt_n, "timings.prompt_n"
    elif (
        isinstance(prompt_tokens, int) and isinstance(cached, int) and 0 <= cached <= prompt_tokens
    ):
        reprocessed, source = prompt_tokens - cached, "usage.prompt_tokens - cached_tokens"
    return {
        "reasoning_content": bool(str(message.get("reasoning_content") or "").strip()),
        "inline_think": bool(re.search(r"</?think\s*>", content, re.IGNORECASE)),
        "parsed_tool_call": bool(calls),
        "correct_tool_call": correct_call,
        "finish_reason": choice.get("finish_reason"),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached,
        "reprocessed_tokens": reprocessed,
        "reprocessed_source": source,
        "prompt_ms": timing.get("prompt_ms"),
        "seconds": round(seconds, 3),
    }


def probe(base_url: str, model: str, max_tokens: int) -> dict[str, Any]:
    url = urlsplit(base_url)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or (url.username or url.password or url.query or url.fragment)
    ):
        raise ValueError("use the HTTP loopback address of the local llama-server")
    connection = http.client.HTTPConnection(url.hostname, url.port, timeout=300)
    payload: dict[str, Any] = {
        "model": model,
        "messages": MESSAGES,
        "tools": [TOOL],
        "temperature": 0,
        "seed": 0,
        "max_tokens": max_tokens,
        "cache_prompt": True,
    }
    observations = {}
    try:
        for label, enabled in (
            ("server_default", None),
            ("off_warm", False),
            ("on", True),
            ("off_again", False),
        ):
            request = dict(payload)
            if enabled is not None:
                request["chat_template_kwargs"] = {"enable_thinking": enabled}
            start = time.perf_counter()
            connection.request(
                "POST",
                url.path.rstrip("/") + "/chat/completions",
                json.dumps(request),
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            raw = response.read()
            if response.status != 200:
                raise ValueError(f"{label}: llama-server returned HTTP {response.status}")
            observations[label] = observe(json.loads(raw), time.perf_counter() - start)
    finally:
        connection.close()
    return observations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="alias passed to llama-server")
    parser.add_argument("--base-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--max-tokens", type=int, default=1024)
    options = parser.parse_args()
    try:
        results = probe(options.base_url, options.model, options.max_tokens)
    except (LookupError, OSError, ValueError, http.client.HTTPException) as exc:
        parser.exit(2, f"Probe failed: {exc}\n")
    print(json.dumps(results, indent=2))
    thinks = results["on"]["reasoning_content"] or results["on"]["inline_think"]
    off_rows = [row for name, row in results.items() if name != "on"]
    off_clean = all(not (row["reasoning_content"] or row["inline_think"]) for row in off_rows)
    parsed = all(row["correct_tool_call"] for row in results.values())
    timing = all(row["reprocessed_tokens"] is not None for row in results.values())
    return 0 if thinks and off_clean and parsed and timing else 1


if __name__ == "__main__":
    raise SystemExit(main())
