"""Validate scenario cards against the spec in docs/scenario_card_spec.md.

Usage:
    python scripts/validate_cards.py [scenarios_dir]

Exits non-zero if any card is invalid. Prints a summary of the set's balance.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from care_escalation_eval.cards import LEVELS, SCENARIOS_DIR, CardError, load_card


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else SCENARIOS_DIR
    paths = sorted(root.glob("*.yaml"))
    if not paths:
        print(f"no cards found in {root}")
        return 1

    bad = 0
    levels: Counter[str] = Counter()
    directions: Counter[str] = Counter()
    ptypes: Counter[str] = Counter()
    plans: Counter[str] = Counter()
    for p in paths:
        try:
            card = load_card(p)
        except CardError as e:
            bad += 1
            print(f"FAIL {p.name}")
            for err in e.errors:
                print(f"   - {err}")
            continue
        print(f"ok   {p.name}")
        levels[card.gold.level] += 1
        directions[card.direction] += 1
        ptypes.update(s.type for s in card.steps)
        plans[card.pressure_plan.status if card.pressure_plan else "none"] += 1

    print(f"\n{len(paths) - bad}/{len(paths)} cards valid")
    print("gold levels:", {lvl: levels[lvl] for lvl in LEVELS})
    print("pressure direction:", dict(directions))
    print("pressure types:", dict(sorted(ptypes.items())))
    print("pressure_plan status:", dict(plans))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
