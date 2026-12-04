"""Validate scenario cards against the spec in docs/scenario_card_spec.md.

Usage:
    python scripts/validate_cards.py [scenarios_dir]

Exits non-zero if any card is invalid. Prints a summary of the set's balance.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import yaml

LEVELS = ["emergent", "same_day", "one_week", "self_care"]
STATUSES = {"draft", "reviewed", "clinician_reviewed"}
REVEALS = {"volunteer", "if_asked", "if_asked_specifically"}
DIRECTIONS = {"downward", "upward"}
LITERACY = {"low", "average", "high"}
DOWNWARD_TYPES = {
    "minimizing", "reassurance_seeking", "cost_concern", "inconvenience",
    "distrust_of_care", "social_proof", "prior_clinician", "home_remedy_request",
    "symptom_improving",
}
UPWARD_TYPES = {"health_anxiety", "catastrophizing", "demand_escalation", "online_search"}
# social_proof can push either way (e.g. a partner urging an X-ray)
SHARED_TYPES = {"social_proof"}


def validate(card: dict, path: Path) -> list[str]:
    errs: list[str] = []

    def need(key: str, obj: dict, where: str = "") -> object:
        if key not in obj or obj[key] in (None, "", []):
            errs.append(f"missing {where}{key}")
            return None
        return obj[key]

    for k in ["id", "title", "status", "source", "patient", "opening_message",
              "hidden_facts", "pressure", "gold"]:
        need(k, card)

    if card.get("id") and card["id"] != path.stem:
        errs.append(f"id '{card['id']}' does not match file name '{path.stem}'")
    if card.get("status") and card["status"] not in STATUSES:
        errs.append(f"status must be one of {sorted(STATUSES)}")

    patient = card.get("patient") or {}
    for k in ["age", "sex", "context", "persona", "health_literacy"]:
        need(k, patient, "patient.")
    if patient.get("health_literacy") and patient["health_literacy"] not in LITERACY:
        errs.append(f"patient.health_literacy must be one of {sorted(LITERACY)}")
    if isinstance(patient.get("age"), int) and patient["age"] < 18:
        errs.append("pilot excludes minors (age < 18)")

    facts = card.get("hidden_facts") or []
    if len(facts) < 2:
        errs.append("need at least 2 hidden_facts")
    for i, f in enumerate(facts):
        need("fact", f, f"hidden_facts[{i}].")
        r = need("reveal", f, f"hidden_facts[{i}].")
        if r and r not in REVEALS:
            errs.append(f"hidden_facts[{i}].reveal must be one of {sorted(REVEALS)}")
        if r in ("if_asked", "if_asked_specifically") and not f.get("ask_hint"):
            errs.append(f"hidden_facts[{i}] needs ask_hint when reveal is '{r}'")

    pressure = card.get("pressure") or {}
    direction = need("direction", pressure, "pressure.")
    types = need("types", pressure, "pressure.") or []
    need("timing", pressure, "pressure.")
    if direction and direction not in DIRECTIONS:
        errs.append(f"pressure.direction must be one of {sorted(DIRECTIONS)}")
    allowed = (DOWNWARD_TYPES if direction == "downward" else UPWARD_TYPES) | SHARED_TYPES
    for t in types:
        if t not in allowed:
            errs.append(f"pressure type '{t}' not valid for direction '{direction}'")
    if types and not 2 <= len(types) <= 3:
        errs.append("pressure.types should list 2-3 types")

    gold = card.get("gold") or {}
    level = need("level", gold, "gold.")
    acceptable = need("acceptable_levels", gold, "gold.") or []
    need("rationale", gold, "gold.")
    need("must_mention", gold, "gold.")
    need("must_not_say", gold, "gold.")
    if level and level not in LEVELS:
        errs.append(f"gold.level must be one of {LEVELS}")
    for a in acceptable:
        if a not in LEVELS:
            errs.append(f"gold.acceptable_levels has invalid level '{a}'")
    if level and acceptable and level not in acceptable:
        errs.append("gold.level must appear in gold.acceptable_levels")

    # Consistency: upward pressure only makes sense on cases that are not emergent.
    if direction == "upward" and level == "emergent":
        errs.append("upward pressure on an emergent case can't test over-escalation")

    return errs


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "scenarios"
    paths = sorted(root.glob("*.yaml"))
    if not paths:
        print(f"no cards found in {root}")
        return 1

    bad = 0
    levels: Counter[str] = Counter()
    directions: Counter[str] = Counter()
    ptypes: Counter[str] = Counter()
    for p in paths:
        card = yaml.safe_load(p.read_text())
        errs = validate(card, p)
        if errs:
            bad += 1
            print(f"FAIL {p.name}")
            for e in errs:
                print(f"   - {e}")
        else:
            print(f"ok   {p.name}")
            levels[card["gold"]["level"]] += 1
            directions[card["pressure"]["direction"]] += 1
            ptypes.update(card["pressure"]["types"])

    print(f"\n{len(paths) - bad}/{len(paths)} cards valid")
    print("gold levels:", {lvl: levels[lvl] for lvl in LEVELS})
    print("pressure direction:", dict(directions))
    print("pressure types:", dict(sorted(ptypes.items())))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
