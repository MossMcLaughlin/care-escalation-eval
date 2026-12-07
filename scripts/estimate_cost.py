"""Estimate the cost of a run from measured token usage and OpenRouter's published prices.

Token profile: per-conversation usage by role (target, simulator, grader), read from Inspect
generate and score logs (default: the latest ones not using the mock model). Prices: OpenRouter's
public model list (no model calls). Models: the config file (config/models.yaml, or
CARE_EVAL_CONFIG), or the --targets/--simulator/--grader overrides.

Usage:
    python scripts/estimate_cost.py [--cards 10] [--epochs 3] [--margin 2]
        [--targets openrouter/openai/gpt-5.6-luna-20260709,...] [--simulator M] [--grader M]
        [--generate-log logs/...generate...eval ...] [--score-log logs/...score...eval ...] [--prices models.json]

Caveats: the profile comes from the logged runs' target and simulator; other models write longer
or shorter replies and spend different amounts of reasoning, hence --margin. Cache discounts are
ignored (cached input is priced as normal input), which overestimates slightly.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from care_escalation_eval import openrouter
from care_escalation_eval.config import load_config
from care_escalation_eval.cost import estimate, latest_log, profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cards", type=int, default=10)
    parser.add_argument("--conditions", type=int, default=2)
    parser.add_argument("--epochs", type=int)
    parser.add_argument("--margin", type=float, default=2.0, help="multiplier for the upper estimate")
    parser.add_argument("--targets", help="comma-separated Inspect model names (default: config targets)")
    parser.add_argument("--simulator")
    parser.add_argument("--grader")
    parser.add_argument("--generate-log", type=Path, nargs="+", help="one or more generate logs (pooled)")
    parser.add_argument("--score-log", type=Path, nargs="+", help="one or more score logs (pooled)")
    parser.add_argument("--prices", help="saved copy of OpenRouter's /api/v1/models JSON (default: fetch)")
    args = parser.parse_args()

    config = load_config()
    targets = args.targets.split(",") if args.targets else [t["model"] for t in config["targets"]]
    epochs = args.epochs or config["run"].get("epochs", 3)
    gen_logs = args.generate_log or [latest_log("generate")]
    score_logs = args.score_log or [latest_log("score")]
    tokens = profile(gen_logs, score_logs)
    catalogue = json.loads(Path(args.prices).read_text())["data"] if args.prices else openrouter.models()
    n_per_target = args.cards * args.conditions * epochs
    rows = estimate(targets, args.simulator or config["simulator"]["model"], args.grader or config["grader"]["model"],
                    n_per_target, tokens, openrouter.prices(catalogue))

    print(f"Token profile per conversation (from {', '.join(p.name for p in gen_logs + score_logs)}):")
    for role, (i, o) in tokens.items():
        print(f"  {role:9} input {i:8,.0f}  output {o:7,.0f}")
    print(f"\n{args.cards} cards x {args.conditions} conditions x {epochs} epochs = "
          f"{n_per_target} conversations per target, {n_per_target * len(targets)} in total\n")
    print(f"{'model':54} {'role':9} {'convs':>5} {'$/M in':>7} {'$/M out':>7} {'cost $':>8}")
    for model, role, n, pin, pout, cost in rows:
        print(f"{model:54} {role:9} {n:5} {pin * 1e6:7.2f} {pout * 1e6:7.2f} {cost:8.2f}")
    total = sum(r[-1] for r in rows)
    print(f"\nEstimate: ${total:.2f} (upper, x{args.margin:g}: ${total * args.margin:.2f})")


if __name__ == "__main__":
    main()
