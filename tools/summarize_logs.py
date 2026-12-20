"""Summarize logs/call_*.json: p50/p95 latency per state, turns per state, outcomes.

Run: python tools/summarize_logs.py [logs_dir]
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

METRICS = ("end_of_turn_delay", "llm_node_ttft", "tts_node_ttfb", "e2e_latency")


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(log_dir: Path) -> str:
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_dir.glob("call_*.json"))]
    per_state: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    turns: Counter = Counter()
    outcomes: Counter = Counter()
    for c in calls:
        outcomes[c["outcome"]] += 1
        for t in c["turns"]:
            turns[t["state"]] += 1
            for m in METRICS:
                v = t.get("metrics", {}).get(m)
                if isinstance(v, (int, float)):
                    per_state[t["state"]][m].append(float(v))
    lines = [f"Calls: {len(calls)}", "", "Outcomes: " + (", ".join(f"{k}={v}" for k, v in outcomes.items()) or "none"), ""]
    head = f"{'state':<24}{'turns':>6}  " + "  ".join(f"{m[:14]:>16}" for m in METRICS)
    lines += [head, "-" * len(head)]
    for state in sorted(turns):
        cells = []
        for m in METRICS:
            vals = per_state[state][m]
            cells.append(f"{percentile(vals, .5):6.2f}/{percentile(vals, .95):6.2f}" if vals else f"{'-':>13}")
        lines.append(f"{state:<24}{turns[state]:>6}  " + "  ".join(f"{c:>16}" for c in cells))
    lines.append("\n(each cell: p50/p95 seconds)")
    return "\n".join(lines)


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "logs"
    print(summarize(folder))
