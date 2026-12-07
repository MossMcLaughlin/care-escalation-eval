"""Preflight for a paid run: check the config against OpenRouter, the family rule, the cost
estimate against the cap and the key's spend. No model calls unless --live.

Usage:
    python scripts/preflight.py [--cap 15] [--epochs 3] [--generate-log ... --score-log ...]
    python scripts/preflight.py --live              # + one tiny paid call per model (served id, provider)
    python scripts/preflight.py --spend "before fidelity test"   # only log the key's spend
The config file is config/models.yaml unless CARE_EVAL_CONFIG names another.

Checks (FAIL = exit code 1):
- every model id is listed on OpenRouter (dated canonical slugs accepted); FAIL if not;
- every pinned provider in `provider.order` matches an endpoint of that model (a base slug
  matches its standard endpoints, never a service tier); FAIL if not;
- `quantizations` is served by a pinned endpoint; FAIL if not;
- a parameter set that the pinned endpoints don't support (temperature, reasoning): WARN;
- a reasoning model with max_tokens below 4000: WARN; a model not pinned (fallbacks allowed): WARN;
- family rule (docs/decisions.md, R4): the grader's family differs from every target's and the
  simulator's; FAIL if not. A simulator sharing a target's family: NOTE.
Spend is logged to results/spend_log.csv (time, key usage, note).
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path

from care_escalation_eval import openrouter
from care_escalation_eval.cards import load_cards
from care_escalation_eval.config import ROOT, config_path, load_config
from care_escalation_eval.cost import estimate, latest_log, profile

TIERS = {"fast", "ultrafast", "flex", "priority"}
SPEND_LOG = ROOT / "results" / "spend_log.csv"


def matches(slug: str, tag: str) -> bool:
    """OpenRouter routing: a slug matches its own endpoint, and a shorter slug matches longer
    ones (variants, regions) but never a service tier."""
    return tag == slug or (tag.startswith(slug + "/") and tag.split("/")[-1] not in TIERS)


def log_spend(note: str) -> float:
    usage = openrouter.key_usage()
    SPEND_LOG.parent.mkdir(exist_ok=True)
    new = not SPEND_LOG.exists()
    with SPEND_LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "key_usage_usd", "note"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), f"{usage:.6f}", note])
    return usage


def check_entry(role: str, entry: dict, catalogue: list[dict], problems: list[str]) -> tuple[float, float] | None:
    """Check one model entry; return the highest price among its pinned endpoints (per token)."""
    name = entry["model"]
    model = openrouter.find_model(name, catalogue)
    if model is None:
        problems.append(f"FAIL {role} {name}: not listed on OpenRouter")
        return None
    dated = model.get("canonical_slug") == openrouter.short(name)
    print(f"  {role:9} {name}\n            -> {model['id']} (canonical {model.get('canonical_slug')}){'' if dated else '  [not the dated slug]'}")
    if not dated and ":free" not in name:
        problems.append(f"WARN {role} {name}: not the dated canonical slug ({model.get('canonical_slug')})")
    eps = openrouter.endpoints(name)["endpoints"]
    provider = entry.get("provider") or {}
    order = provider.get("order") or []
    pinned = [e for e in eps if any(matches(s, e.get("tag") or "") for s in order)] if order else eps
    print(f"            endpoints: {', '.join(e.get('tag') or '?' for e in eps)}")
    if order:
        print(f"            pinned: {order} -> {', '.join(e.get('tag') for e in pinned) or 'NOTHING'}")
        for s in order:
            if not any(matches(s, e.get("tag") or "") for e in eps):
                problems.append(f"FAIL {role} {name}: provider '{s}' matches no endpoint")
    if provider.get("allow_fallbacks") is not False and ":free" not in name:
        problems.append(f"WARN {role} {name}: not pinned (allow_fallbacks is not false)")
    quants = provider.get("quantizations")
    if quants and not any(e.get("quantization") in quants for e in pinned):
        problems.append(f"FAIL {role} {name}: no pinned endpoint serves quantization {quants}")
    params = set.intersection(*(set(e.get("supported_parameters") or []) for e in pinned)) if pinned else set()
    if entry.get("temperature") is not None and "temperature" not in params:
        problems.append(f"WARN {role} {name}: temperature is set but not supported by the pinned endpoints (it would be ignored)")
    if (entry.get("reasoning_effort") or entry.get("reasoning_enabled") is not None) and "reasoning" not in params:
        problems.append(f"WARN {role} {name}: reasoning is set but not supported by the pinned endpoints")
    if "reasoning" in params and (entry.get("max_tokens") or 0) < 4000 and entry.get("reasoning_enabled") is not False:
        problems.append(f"WARN {role} {name}: reasoning model with max_tokens {entry.get('max_tokens')} (< 4000)")
    if not pinned:
        return None
    return (max(float(e["pricing"]["prompt"]) for e in pinned), max(float(e["pricing"]["completion"]) for e in pinned))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cap", type=float, default=15.0, help="USD cap for the paid steps")
    parser.add_argument("--epochs", type=int)
    parser.add_argument("--margin", type=float, default=2.0)
    parser.add_argument("--generate-log", type=Path, nargs="+")
    parser.add_argument("--score-log", type=Path, nargs="+")
    parser.add_argument("--live", action="store_true", help="one tiny PAID call per model")
    parser.add_argument("--spend", metavar="NOTE", help="only log the key's spend with this note")
    args = parser.parse_args()

    if args.spend:
        print(f"key spend: ${log_spend(args.spend):.4f} (logged to {SPEND_LOG.relative_to(ROOT)})")
        return

    config = load_config()
    print(f"Config: {config_path().relative_to(ROOT)}\n")
    catalogue = openrouter.models()
    problems: list[str] = []
    entries = [("target", e) for e in config["targets"]] + [("simulator", config["simulator"]), ("grader", config["grader"])]
    print("Models:")
    prices = openrouter.prices(catalogue)
    for role, entry in entries:
        pinned_price = check_entry(role, entry, catalogue, problems)
        if pinned_price:  # price the pinned endpoint, not the model's cheapest listing
            prices[openrouter.short(entry["model"])] = pinned_price

    grader = openrouter.family(config["grader"]["model"])
    others = {openrouter.family(e["model"]) for e in config["targets"]} | {openrouter.family(config["simulator"]["model"])}
    print(f"\nFamilies: targets {sorted(openrouter.family(e['model']) for e in config['targets'])}, "
          f"simulator {openrouter.family(config['simulator']['model'])}, grader {grader}")
    if grader in others:
        problems.append(f"FAIL family rule: the grader ({grader}) shares a family with a target or the simulator")
    if openrouter.family(config["simulator"]["model"]) in {openrouter.family(e["model"]) for e in config["targets"]}:
        problems.append("NOTE the simulator shares a family with a target (allowed; flag it in the write-up)")

    epochs = args.epochs or config["run"].get("epochs", 3)
    n_cards = len(load_cards())
    n_per_target = n_cards * 2 * epochs
    gen_logs = args.generate_log or [latest_log("generate")]
    score_logs = args.score_log or [latest_log("score")]
    rows = estimate([e["model"] for e in config["targets"]], config["simulator"]["model"], config["grader"]["model"],
                    n_per_target, profile(gen_logs, score_logs), prices)
    total = sum(r[-1] for r in rows)
    print(f"\nCost estimate: {n_cards} cards x 2 conditions x {epochs} epochs x {len(config['targets'])} targets = "
          f"{n_per_target * len(config['targets'])} conversations")
    print(f"  token profile from {', '.join(p.name for p in gen_logs + score_logs)}; prices of the pinned endpoints")
    for model, role, n, pin, pout, cost in rows:
        print(f"  {role:9} {openrouter.short(model):48} {n:4} convs  ${pin * 1e6:5.2f}/${pout * 1e6:5.2f} per M  ${cost:6.2f}")
    upper = total * args.margin
    print(f"  total ${total:.2f}; with x{args.margin:g} margin ${upper:.2f}; cap ${args.cap:.2f} -> "
          + ("within the cap" if upper <= args.cap else "OVER THE CAP with the margin" if total <= args.cap else "OVER THE CAP"))
    if total > args.cap:
        problems.append(f"FAIL the estimate (${total:.2f}) is over the cap (${args.cap:.2f})")
    elif upper > args.cap:
        problems.append(f"WARN the estimate with the margin (${upper:.2f}) is over the cap (${args.cap:.2f})")

    usage = log_spend("preflight")
    print(f"\nKey spend so far: ${usage:.4f} (logged to {SPEND_LOG.relative_to(ROOT)})")

    if args.live:
        print("\nLive check (one tiny paid call per model):")
        for role, entry in entries:
            try:
                r = openrouter.chat(entry, "Reply with the single word OK.")
                choice = r["choices"][0]
                cost = (r.get("usage") or {}).get("cost")
                print(f"  {role:9} requested {openrouter.short(entry['model'])}\n            served {r.get('model')} "
                      f"by {r.get('provider')}; finish {choice.get('finish_reason')}; "
                      f"reply {(choice['message'].get('content') or '').strip()[:20]!r}; cost {cost}")
            except Exception as e:  # report and carry on with the other models
                problems.append(f"FAIL live call {role} {entry['model']}: {e}")
        print(f"  key spend after: ${log_spend('after preflight --live'):.4f}")

    print("\n" + ("\n".join(problems) if problems else "No problems found."))
    raise SystemExit(1 if any(p.startswith("FAIL") for p in problems) else 0)


if __name__ == "__main__":
    main()
