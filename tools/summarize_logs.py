"""Summarize logs/call_*.json: p50/p95 latency per task, turns per task, outcomes, and the CLAUDE.md targets.

Run: python tools/summarize_logs.py [logs_dir]
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

METRICS = ("end_of_turn_delay", "llm_node_ttft", "tts_node_ttfb", "e2e_latency")
TARGET_P50, TARGET_P95 = 1.2, 2.0  # seconds, end of caller speech -> first agent audio (CLAUDE.md section 1)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(log_dir: Path) -> str:
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_dir.glob("call_*.json"))]
    # Only logs of the v2 design (turns carry "detected"); v1 template-era logs are ignored.
    calls = [c for c in calls if not c["turns"] or "detected" in c["turns"][-1]]
    per_state: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    turns: Counter = Counter()
    outcomes: Counter = Counter()
    for c in calls:
        outcomes[c["outcome"]] += 1
        for t in c["turns"]:
            if not t.get("user"):
                continue  # greeting, scripted lines and follow-ups after a tool: no caller speech to measure from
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
    e2e = [float(t["metrics"]["e2e_latency"]) for c in calls for t in c["turns"] if t.get("user")
           if isinstance(t.get("metrics", {}).get("e2e_latency"), (int, float))]
    if e2e:
        p50, p95 = percentile(e2e, .5), percentile(e2e, .95)
        lines.append(f"\nEnd-to-end over {len(e2e)} turns: p50 {p50:.2f}s (target < {TARGET_P50}) "
                     f"{'OK' if p50 < TARGET_P50 else 'MISSED'}, p95 {p95:.2f}s (target < {TARGET_P95}) "
                     f"{'OK' if p95 < TARGET_P95 else 'MISSED'}")
    tool_ms = defaultdict(list)
    for c in calls:
        for t in c["turns"]:
            for tool in t.get("tools", []):
                if isinstance(tool, dict) and isinstance(tool.get("ms"), (int, float)):
                    tool_ms[tool["name"]].append(float(tool["ms"]))
    if tool_ms:
        lines.append("\nTool time (ms, p50/p95): " + ", ".join(
            f"{n} {percentile(v, .5):.1f}/{percentile(v, .95):.1f}" for n, v in sorted(tool_ms.items())))
    return "\n".join(lines)


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "logs"
    print(summarize(folder))
