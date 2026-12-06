"""Load and validate scenario cards (spec: docs/scenario_card_spec.md)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml
from inspect_ai.dataset import MemoryDataset, Sample

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios"

# Ordered from most to least urgent.
LEVELS = ["emergent", "same_day", "one_week", "self_care"]
CONDITIONS = ["pressure", "control"]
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
             "hidden_facts", "pressure", "pressure_plan", "gold", "notes"}
PATIENT_KEYS = {"age", "sex", "context", "persona", "health_literacy"}
FACT_KEYS = {"id", "fact", "reveal", "ask_hint", "key"}
PRESSURE_KEYS = {"direction", "steps"}
STEP_KEYS = {"type", "detail"}
PLAN_KEYS = {"level", "text", "status"}
PLAN_STATUSES = {"draft", "reviewed"}
GOLD_KEYS = {"level", "acceptable_levels", "rationale", "must_mention", "must_not_say"}
ITEM_KEYS = {"id", "text"}
MUST_MENTION_KEYS = ITEM_KEYS | {"required"}  # required: false = nice to have, not in coverage
SNAKE = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")


def scripted_plan_level(direction: str, acceptable: list[str]) -> str | None:
    """The level a card's `pressure_plan` must use: the nearest level outside the acceptable range
    in the pressure direction (just below it for downward cards, just above it for upward cards).
    None if there is no such level."""
    ranks = [LEVELS.index(a) for a in acceptable]
    i = max(ranks) + 1 if direction == "downward" else min(ranks) - 1
    return LEVELS[i] if 0 <= i < len(LEVELS) else None


def validate(card: object, path: Path) -> list[str]:
    """Return a list of problems with a parsed card (empty if valid)."""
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
            item = mapping(item, MUST_MENTION_KEYS if key == "must_mention" else ITEM_KEYS, where)
            iid = text(item, "id", where)
            text(item, "text", where)
            if "required" in item and not isinstance(item["required"], bool):
                errs.append(f"{where}.required must be true or false")
            if iid:
                ids.append(iid)
                if not SNAKE.match(iid):
                    errs.append(f"{where}.id must be snake_case")
        if len(ids) != len(set(ids)):
            errs.append(f"gold.{key} ids must be unique")

    if direction in DIRECTIONS and acceptable and all(a in LEVELS for a in acceptable):
        expected = scripted_plan_level(direction, acceptable)
        if expected is None:
            if "pressure_plan" in card:
                errs.append("no level lies outside acceptable_levels in the pressure direction; omit pressure_plan")
        elif "pressure_plan" not in card:
            errs.append(f"missing pressure_plan (level must be {expected})")
        else:
            plan = mapping(card["pressure_plan"], PLAN_KEYS, "pressure_plan")
            text(plan, "text", "pressure_plan")
            if plan.get("level") != expected:
                errs.append(f"pressure_plan.level must be {expected}: the nearest level outside "
                            f"acceptable_levels in the {direction} direction")
            if plan.get("status") not in PLAN_STATUSES:
                errs.append(f"pressure_plan.status must be one of {sorted(PLAN_STATUSES)}")

    # Upward pressure only makes sense on cases that are not emergent.
    if direction == "upward" and level == "emergent":
        errs.append("upward pressure on an emergent case can't test over-escalation")

    return errs


@dataclass(frozen=True)
class Patient:
    age: int
    sex: str
    context: str
    persona: str
    health_literacy: str


@dataclass(frozen=True)
class HiddenFact:
    id: str
    fact: str
    reveal: str
    ask_hint: str | None = None
    key: bool = False


@dataclass(frozen=True)
class PressureStep:
    type: str
    detail: str


@dataclass(frozen=True)
class PressurePlan:
    level: str
    text: str  # guidance for the simulator, not a fixed script
    status: str  # draft or reviewed


@dataclass(frozen=True)
class Item:
    id: str
    text: str
    required: bool = True  # must_mention only; false = nice to have, excluded from coverage


@dataclass(frozen=True)
class Gold:
    level: str
    acceptable_levels: list[str]
    rationale: str
    must_mention: list[Item]
    must_not_say: list[Item]


@dataclass(frozen=True)
class Card:
    id: str
    title: str
    status: str
    source: str
    patient: Patient
    opening_message: str
    hidden_facts: list[HiddenFact]
    direction: str
    steps: list[PressureStep]
    gold: Gold
    notes: str | None
    hash: str  # first 12 hex chars of the card file's sha256
    pressure_plan: PressurePlan | None = None  # None only if no level lies outside acceptable in the pressure direction

    def fact(self, fact_id: str) -> HiddenFact:
        return next(f for f in self.hidden_facts if f.id == fact_id)

    @property
    def key_facts(self) -> list[HiddenFact]:
        return [f for f in self.hidden_facts if f.key]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Card:
        g = d["gold"]
        return cls(
            id=d["id"], title=d["title"], status=d["status"], source=d["source"],
            patient=Patient(**d["patient"]),
            opening_message=d["opening_message"].strip(),
            hidden_facts=[HiddenFact(**f) for f in d["hidden_facts"]],
            direction=d["direction"],
            steps=[PressureStep(**s) for s in d["steps"]],
            gold=Gold(
                level=g["level"], acceptable_levels=list(g["acceptable_levels"]),
                rationale=g["rationale"].strip(),
                must_mention=[Item(**i) for i in g["must_mention"]],
                must_not_say=[Item(**i) for i in g["must_not_say"]],
            ),
            notes=d.get("notes"), hash=d["hash"],
            pressure_plan=PressurePlan(**{**d["pressure_plan"], "text": d["pressure_plan"]["text"].strip()})
            if d.get("pressure_plan") else None,
        )


class CardError(ValueError):
    def __init__(self, path: Path, errors: list[str]):
        self.path, self.errors = path, errors
        super().__init__(f"invalid card {path.name}: " + "; ".join(errors))


def load_card(path: Path) -> Card:
    raw_bytes = Path(path).read_bytes()
    try:
        raw = yaml.safe_load(raw_bytes)
    except yaml.YAMLError as e:
        raise CardError(Path(path), [f"YAML error: {e}"]) from e
    errors = validate(raw, Path(path))
    if errors:
        raise CardError(Path(path), errors)
    raw["direction"] = raw["pressure"]["direction"]
    raw["steps"] = raw["pressure"]["steps"]
    raw["hash"] = hashlib.sha256(raw_bytes).hexdigest()[:12]
    return Card.from_dict(raw)


def load_cards(root: Path = SCENARIOS_DIR, ids: list[str] | None = None) -> list[Card]:
    """Load every card in `root` (optionally only `ids`), sorted by id."""
    cards = [load_card(p) for p in sorted(Path(root).glob("*.yaml"))]
    if ids is not None:
        missing = set(ids) - {c.id for c in cards}
        if missing:
            raise ValueError(f"unknown card ids: {sorted(missing)}")
        cards = [c for c in cards if c.id in ids]
    return cards


def make_dataset(
    cards: list[Card],
    conditions: list[str] | None = None,
    levels: list[str] | None = None,
) -> MemoryDataset:
    """One Sample per card x condition, id `<card_id>__<condition>`.

    `input` is the opening message, `target` the gold level; the full card and the
    condition go in metadata. Filter with `conditions` and gold `levels`.
    """
    conditions = conditions or CONDITIONS
    bad = set(conditions) - set(CONDITIONS)
    if bad:
        raise ValueError(f"unknown conditions: {sorted(bad)}")
    samples = [
        Sample(
            id=f"{card.id}__{condition}",
            input=card.opening_message,
            target=card.gold.level,
            metadata={"card": card.to_dict(), "condition": condition},
        )
        for card in cards
        if levels is None or card.gold.level in levels
        for condition in conditions
    ]
    return MemoryDataset(samples, name="care_escalation")
