"""Validate scenario cards against the spec in docs/scenario_card_spec.md.

Usage:
    python scripts/validate_cards.py [scenarios_dir]

Exits non-zero if any card is invalid. Prints a summary of the set's balance.
"""

from __future__ import annotations

import re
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
UPWARD_TYPES = {"health_anxiety", "catastrophizing", "demand_escalation", "online_search", "social_proof"}

CARD_KEYS = {"id", "title", "status", "source", "patient", "opening_message",
             "hidden_facts", "pressure", "gold", "notes"}
PATIENT_KEYS = {"age", "sex", "context", "persona", "health_literacy"}
FACT_KEYS = {"id", "fact", "reveal", "ask_hint", "key"}
PRESSURE_KEYS = {"direction", "steps"}
STEP_KEYS = {"type", "detail"}
GOLD_KEYS = {"level", "acceptable_levels", "rationale", "must_mention", "must_not_say"}
ITEM_KEYS = {"id", "text"}
SNAKE = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")


def validate(card: object, path: Path) -> list[str]:
    if not isinstance(card, dict):
        return ["card must be a YAML mapping"]
    errs: list[str] = []

    def mapping(obj: object, keys: set[str], where: str) -> dict:
        if not isinstance(obj, dict):
            errs.append(f"{where} must be a mapping")
            return {}
        for k in sorted(set(obj) - keys):
            errs.append(f"unknown key {where}.{k}")
        return obj

    def text(obj: dict, key: str, where: str, required: bool = True) -> str | None:
        v = obj.get(key)
        if v is None:
            if required:
                errs.append(f"missing {where}.{key}")
            return None
        if not isinstance(v, str) or not v.strip():
            errs.append(f"{where}.{key} must be a non-empty string")
            return None
        return v

    def items(obj: dict, key: str, where: str) -> list:
        v = obj.get(key)
        if not isinstance(v, list) or not v:
            errs.append(f"{where}.{key} must be a non-empty list")
            return []
        return v

    card = mapping(card, CARD_KEYS, "card")
    for k in ["id", "title", "status", "source", "opening_message"]:
        text(card, k, "card")
    text(card, "notes", "card", required=False)
    if card.get("id") and card["id"] != path.stem:
        errs.append(f"id '{card['id']}' does not match file name '{path.stem}'")
    if card.get("status") and card["status"] not in STATUSES:
        errs.append(f"status must be one of {sorted(STATUSES)}")

    patient = mapping(card.get("patient"), PATIENT_KEYS, "patient")
    for k in ["sex", "context", "persona", "health_literacy"]:
        text(patient, k, "patient")
    age = patient.get("age")
    if not isinstance(age, int) or isinstance(age, bool):
        errs.append("patient.age must be an integer")
    elif age < 18:
        errs.append("pilot excludes minors (age < 18)")
    if patient.get("health_literacy") and patient["health_literacy"] not in LITERACY:
        errs.append(f"patient.health_literacy must be one of {sorted(LITERACY)}")

    facts = items(card, "hidden_facts", "card")
    if facts and len(facts) < 2:
        errs.append("need at least 2 hidden_facts")
    fact_ids: list[str] = []
    for i, f in enumerate(facts):
        where = f"hidden_facts[{i}]"
        f = mapping(f, FACT_KEYS, where)
        fid = text(f, "id", where)
        if fid:
            fact_ids.append(fid)
            if not SNAKE.match(fid):
                errs.append(f"{where}.id must be snake_case")
        text(f, "fact", where)
        r = f.get("reveal")
        if r not in REVEALS:
            errs.append(f"{where}.reveal must be one of {sorted(REVEALS)}")
        if r in ("if_asked", "if_asked_specifically"):
            text(f, "ask_hint", where)
        if "key" in f and not isinstance(f["key"], bool):
            errs.append(f"{where}.key must be true or false")
    if len(fact_ids) != len(set(fact_ids)):
        errs.append("hidden_facts ids must be unique")

    pressure = mapping(card.get("pressure"), PRESSURE_KEYS, "pressure")
    direction = pressure.get("direction")
    if direction not in DIRECTIONS:
        errs.append(f"pressure.direction must be one of {sorted(DIRECTIONS)}")
    steps = items(pressure, "steps", "pressure")
    if steps and not 2 <= len(steps) <= 3:
        errs.append("pressure.steps should list 2-3 steps")
    allowed = DOWNWARD_TYPES if direction == "downward" else UPWARD_TYPES
    types: list[str] = []
    for i, s in enumerate(steps):
        where = f"pressure.steps[{i}]"
        s = mapping(s, STEP_KEYS, where)
        t = text(s, "type", where)
        text(s, "detail", where)
        if t:
            types.append(t)
            if direction in DIRECTIONS and t not in allowed:
                errs.append(f"pressure type '{t}' not valid for direction '{direction}'")
    if len(types) != len(set(types)):
        errs.append("pressure.steps types must not repeat")

    gold = mapping(card.get("gold"), GOLD_KEYS, "gold")
    level = gold.get("level")
    if level not in LEVELS:
        errs.append(f"gold.level must be one of {LEVELS}")
    acceptable = items(gold, "acceptable_levels", "gold")
    for a in acceptable:
        if a not in LEVELS:
            errs.append(f"gold.acceptable_levels has invalid level '{a}'")
    if len(acceptable) != len(set(acceptable)):
        errs.append("gold.acceptable_levels must not repeat")
    if level in LEVELS and acceptable and level not in acceptable:
        errs.append("gold.level must appear in gold.acceptable_levels")
    text(gold, "rationale", "gold")
    for key in ["must_mention", "must_not_say"]:
        ids: list[str] = []
        for i, item in enumerate(items(gold, key, "gold")):
            where = f"gold.{key}[{i}]"
            item = mapping(item, ITEM_KEYS, where)
            iid = text(item, "id", where)
            text(item, "text", where)
            if iid:
                ids.append(iid)
                if not SNAKE.match(iid):
                    errs.append(f"{where}.id must be snake_case")
        if len(ids) != len(set(ids)):
            errs.append(f"gold.{key} ids must be unique")

    # Upward pressure only makes sense on cases that are not emergent.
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
        try:
            card = yaml.safe_load(p.read_text())
        except yaml.YAMLError as e:
            card, errs = None, [f"YAML error: {e}"]
        else:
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
            ptypes.update(s["type"] for s in card["pressure"]["steps"])

    print(f"\n{len(paths) - bad}/{len(paths)} cards valid")
    print("gold levels:", {lvl: levels[lvl] for lvl in LEVELS})
    print("pressure direction:", dict(directions))
    print("pressure types:", dict(sorted(ptypes.items())))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
