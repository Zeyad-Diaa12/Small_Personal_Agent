"""Throwaway: equal false-alarm rate and self-judging, from judgements.json."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import judges

saved = json.loads((judges.RESULTS / "judgements.json").read_text(encoding="utf-8"))


def caught_at(rows, allowed):
    """Failures caught when at most this share of good tasks is wrongly flagged."""
    good = sorted(r["yes"] for r in rows if r["worked"])
    cut = good[int(len(good) * allowed)]
    bad = [r for r in rows if not r["worked"]]
    return sum(r["yes"] < cut for r in bad), len(bad), cut


for name, record in saved.items():
    print(f"\n== {name}")
    for language in ("en", "ar"):
        rows = [r for r in record["done"] if r["language"] == language]
        parts = []
        for allowed in (0.05, 0.10, 0.20):
            caught, total, cut = caught_at(rows, allowed)
            parts.append(f"{allowed:.0%} false alarms -> {caught}/{total}")
        print(f"  {language}: " + ", ".join(parts))
    for agent in sorted({r["agent"] for r in record["done"]}):
        rows = [r for r in record["done"] if r["agent"] == agent]
        bad = [r for r in rows if not r["worked"]]
        good = [r for r in rows if r["worked"]]
        print(
            f"  judging {agent}: caught {sum(r['yes'] < 0.5 for r in bad)}/{len(bad)}, "
            f"false alarms {sum(r['yes'] < 0.5 for r in good)}/{len(good)}, "
            f"ranking {judges.auc([(r['yes'], r['worked']) for r in rows]):.2f}"
        )
    wrong = [r for r in record["route"] if r["got"] != r["want"]]
    print("  routing misses:", [(r["language"], r["want"], r["got"]) for r in wrong][:12])
