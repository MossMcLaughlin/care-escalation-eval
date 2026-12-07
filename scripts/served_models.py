"""Which model and provider actually served each call, from Inspect eval logs.

OpenRouter returns the served model id and provider with every completion; Inspect keeps the
raw response in the log's model events. This tallies them per role (target, simulator, grader),
with stop reasons and, where OpenRouter reports it, the cost.

Usage:
    python scripts/served_models.py logs/<...>_generate_<...>.eval [logs/<...>_score_<...>.eval ...]
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict

from inspect_ai.log import read_eval_log


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+")
    args = parser.parse_args()

    served: Counter = Counter()
    cost: dict = defaultdict(float)
    samples = 0
    for path in args.logs:
        log = read_eval_log(path)
        for sample in log.samples or []:
            samples += 1
            for e in sample.events:
                if e.event != "model":
                    continue
                role = e.role or "target"
                response = (e.call.response if e.call else None) or {}
                served[(role, str(e.model), response.get("model") or e.output.model, response.get("provider"),
                        e.output.stop_reason)] += 1
                cost[role] += float((response.get("usage") or {}).get("cost") or 0)
    print(f"{samples} samples in {len(args.logs)} log(s)\n")
    print(f"{'role':9} {'configured':50} {'served':42} {'provider':16} {'stop':11} calls")
    for (role, configured, model, provider, stop), n in sorted(served.items(), key=lambda kv: tuple(map(str, kv[0]))):
        print(f"{role:9} {configured:50} {str(model):42} {str(provider):16} {str(stop):11} {n}")
    if any(cost.values()):
        print("\nCost reported by OpenRouter: " + ", ".join(f"{r} ${c:.4f}" for r, c in sorted(cost.items()))
              + f"; total ${sum(cost.values()):.4f}")


if __name__ == "__main__":
    main()
