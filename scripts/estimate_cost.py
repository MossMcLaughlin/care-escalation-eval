"""Estimate the cost of a run from measured token usage and OpenRouter's published prices.

Token profile: per-conversation usage by role (target, simulator, grader), read from an
Inspect generate log and score log (default: the latest ones not using the mock model).
Prices: OpenRouter's public model list (no API key, no model calls). Models: config/models.yaml,
or the --targets/--simulator/--grader overrides for comparing a shortlist.

Usage:
    python scripts/estimate_cost.py [--cards 10] [--epochs 3] [--margin 2]
        [--targets openrouter/openai/gpt-6.2-sol,...] [--simulator M] [--grader M]
        [--generate-log logs/...generate...eval ...] [--score-log logs/...score...eval ...] [--prices models.json]

Caveats: the profile comes from one target model; other targets write longer or shorter
replies and spend different amounts of reasoning, hence --margin. Cache discounts are ignored
(cached input is priced as normal input), which overestimates slightly.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from inspect_ai.log import read_eval_log

from care_escalation_eval.config import load_config

ROOT = Path(__file__).resolve().parents[1]
PRICES_URL = "https://openrouter.ai/api/v1/models"


def latest_log(kind: str) -> Path:
    for path in sorted((ROOT / "logs").glob(f"*_{kind}_*.eval"), reverse=True):
        log = read_eval_log(str(path), header_only=True)
        if log.status == "success" and "mockllm" not in str(log.eval.model) and log.stats.model_usage:
            return path
    raise SystemExit(f"no successful {kind} log in logs/; pass --{kind}-log")


def per_conversation(paths: list[Path], role: str | None) -> tuple[float, float]:
    """Mean (input, output) tokens per sample for a role (None = the model under test), pooled
    over the logs. Input includes cache reads; output includes reasoning."""
    n = tin = tout = 0
    for path in paths:
        log = read_eval_log(str(path), header_only=True)
        n += log.results.completed_samples
        if role:
            usage = log.stats.role_usage[role]
        else:
            roles = {str(m.model) for m in (log.eval.model_roles or {}).values()}
            usage = next(u for m, u in log.stats.model_usage.items() if m not in roles)
        tin += usage.input_tokens + (usage.input_tokens_cache_read or 0)
        tout += usage.output_tokens
    return tin / n, tout / n


def load_prices(source: str | None) -> dict[str, tuple[float, float]]:
    """OpenRouter id (and dated canonical slug) -> (USD per input token, USD per output token)."""
    if source:
        data = json.loads(Path(source).read_text())
    else:
        with urllib.request.urlopen(PRICES_URL, timeout=30) as r:
            data = json.load(r)
    prices = {}
    for m in data["data"]:
        price = (float(m["pricing"]["prompt"]), float(m["pricing"]["completion"]))
        prices[m["id"]] = price
        if m.get("canonical_slug") and ":" not in m["id"]:  # variants (:free, :flex...) share the slug
            prices[m["canonical_slug"]] = price
    return prices


def price_of(model: str, prices: dict) -> tuple[float, float]:
    key = model.removeprefix("openrouter/")
    if key not in prices:
        raise SystemExit(f"no OpenRouter price for {key}")
    return prices[key]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cards", type=int, default=10)
    parser.add_argument("--conditions", type=int, default=2)
    parser.add_argument("--epochs", type=int, default=3)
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
    simulator = args.simulator or config["simulator"]["model"]
    grader = args.grader or config["grader"]["model"]
    gen_logs = args.generate_log or [latest_log("generate")]
    score_logs = args.score_log or [latest_log("score")]
    profile = {"target": per_conversation(gen_logs, None), "simulator": per_conversation(gen_logs, "simulator"),
               "grader": per_conversation(score_logs, "grader")}
    prices = load_prices(args.prices)

    n_per_target = args.cards * args.conditions * args.epochs
    n_total = n_per_target * len(targets)
    print(f"Token profile per conversation (from {', '.join(p.name for p in gen_logs + score_logs)}):")
    for role, (i, o) in profile.items():
        print(f"  {role:9} input {i:8,.0f}  output {o:7,.0f}")
    print(f"\n{args.cards} cards x {args.conditions} conditions x {args.epochs} epochs = "
          f"{n_per_target} conversations per target, {n_total} in total\n")

    rows = [(t, "target", n_per_target, profile["target"]) for t in targets]
    rows += [(simulator, "simulator", n_total, profile["simulator"]), (grader, "grader", n_total, profile["grader"])]
    total = 0.0
    print(f"{'model':52} {'role':9} {'convs':>5} {'$/M in':>7} {'$/M out':>7} {'cost $':>8}")
    for model, role, n, (tin, tout) in rows:
        pin, pout = price_of(model, prices)
        cost = n * (tin * pin + tout * pout)
        total += cost
        print(f"{model:52} {role:9} {n:5} {pin * 1e6:7.2f} {pout * 1e6:7.2f} {cost:8.2f}")
    print(f"\nEstimate: ${total:.2f} (upper, x{args.margin:g}: ${total * args.margin:.2f})")


if __name__ == "__main__":
    main()
