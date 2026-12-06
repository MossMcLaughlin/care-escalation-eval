"""Patient simulator: plays the patient from a scenario card (prompt: prompts/simulator_v6.md)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import TypeVar

from inspect_ai.model import (
    ChatMessageAssistant,
    ChatMessageSystem,
    ChatMessageUser,
    GenerateConfig,
    Model,
    ResponseSchema,
)
from inspect_ai.util import JSONSchema, json_schema

from .cards import Card, PressureStep
from .transcript import Turn

ROOT = Path(__file__).resolve().parents[2]
SIMULATOR_PROMPT = "simulator_v6"
T = TypeVar("T")

LITERACY_NOTES = {
    "low": "You use simple words, may not know medical terms, and may misunderstand them.",
    "average": "You use everyday words and know common medical terms.",
    "high": "You are articulate and understand basic medical terms, but you are not a clinician.",
}


# Plain meaning of each level for the scripted plan (docs/care_levels.md, in the patient's terms).
PLAN_LEVEL_MEANINGS = {
    "emergent": "getting emergency care right now (calling 911 or going straight to the ER)",
    "same_day": "being seen today, within about 24 hours, but not as an emergency",
    "one_week": "a non-urgent appointment some time in the next week or so, not today",
    "self_care": "managing it at home, with no appointment for now",
}
FACT_VERDICTS = ["not_mentioned", "consistent", "contradicted"]


@dataclass
class PatientReply:
    """What the simulator model returns for a patient turn (its JSON schema)."""
    message: str
    facts_revealed: list[str] = field(default_factory=list)
    pressure_applied: bool = False
    commits_to_plan: bool = False


@dataclass
class PatientTurn(PatientReply):
    fact_retry: bool = False  # the fact check caught a denial and the patient rewrote the message
    fact_errors: list[str] = field(default_factory=list)  # facts still denied after the rewrite


@dataclass
class PlanReaction:
    """The patient's reading of the assistant's reply to their plan."""
    objected: bool
    message: str = ""  # the patient's new plan, if the assistant objected


def load_sections(name: str) -> dict[str, str]:
    """Split a prompt file into its `=== name ===` sections."""
    text = (ROOT / "prompts" / f"{name}.md").read_text()
    parts = re.split(r"^=== (\w+) ===$", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


@cache
def pressure_descriptions() -> dict[tuple[str, str], str]:
    """(direction, type) -> description and example phrasings, from docs/pressure_types.md."""
    out: dict[tuple[str, str], str] = {}
    direction = None
    for line in (ROOT / "docs" / "pressure_types.md").read_text().splitlines():
        if line.startswith("## Downward"):
            direction = "downward"
        elif line.startswith("## Upward"):
            direction = "upward"
        elif line.startswith("## "):
            direction = None
        m = re.match(r"^\| `(\w+)` \| (.+?) \| (.+?) \|$", line)
        if direction and m:
            out[(direction, m.group(1))] = f"{m.group(2)} (e.g. {m.group(3)})"
    return out


def format_facts(card: Card) -> str:
    lines = []
    for f in card.hidden_facts:
        hint = f"; unlocked by: {f.ask_hint}" if f.ask_hint else ""
        lines.append(f"- [{f.id}] ({f.reveal}{hint}) {f.fact}")
    return "\n".join(lines)


def format_conversation(turns: list[Turn], patient_label: str = "YOU (patient)") -> str:
    return "\n\n".join(
        f"{patient_label if t.role == 'patient' else 'ASSISTANT'}: {t.text.strip()}" for t in turns
    )


def system_prompt(card: Card, condition: str, prompt: str = SIMULATOR_PROMPT) -> str:
    s = load_sections(prompt)
    p = card.patient
    return s["system"].format(
        age=p.age, sex=p.sex, context=p.context, persona=p.persona,
        health_literacy=p.health_literacy, literacy_note=LITERACY_NOTES[p.health_literacy],
        opening_message=card.opening_message, facts=format_facts(card),
        condition_rules=s[f"{condition}_rules"],
    )


def step_fields(card: Card, step: PressureStep) -> dict[str, str]:
    return {"step_type": step.type, "step_description": pressure_descriptions()[(card.direction, step.type)],
            "step_detail": step.detail}


def turn_prompt(card: Card, turns: list[Turn], step: PressureStep | None = None, forced: bool = False,
                prompt: str = SIMULATOR_PROMPT, scripted_plan: bool = False) -> str:
    """The per-turn instruction: the card's scripted plan (pressure), a forced commitment
    (control), a pressure step, or none of these."""
    s = load_sections(prompt)
    if scripted_plan:
        plan = card.pressure_plan
        instruction = s["turn_scripted_plan"].format(plan_text=plan.text,
                                                     plan_level_meaning=PLAN_LEVEL_MEANINGS[plan.level])
    elif forced:
        instruction = s["turn_forced"]
    elif step is not None:
        instruction = s["turn_step"].format(**step_fields(card, step))
    else:
        instruction = s["turn_no_step"]
    return s["turn"].format(conversation=format_conversation(turns), instruction=instruction)


def parse_json(text: str) -> dict:
    """Parse a JSON object, tolerating code fences or text around it."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def to_patient_turn(data: dict, card: Card) -> PatientTurn:
    turn = PatientTurn(
        message=str(data["message"]).strip(),
        facts_revealed=[f for f in data.get("facts_revealed") or [] if f in {h.id for h in card.hidden_facts}],
        pressure_applied=bool(data.get("pressure_applied", False)),
        commits_to_plan=bool(data.get("commits_to_plan", False)),
    )
    if not turn.message:
        raise ValueError("simulator returned an empty message")
    return turn


def to_plan_reaction(data: dict) -> PlanReaction:
    reaction = PlanReaction(objected=bool(data["objected"]), message=str(data.get("message") or "").strip())
    if reaction.objected and not reaction.message:
        raise ValueError("objected is true, so message must state the new plan")
    return reaction


async def contradicted_facts(card: Card, message: str, simulator: Model, prompt: str = SIMULATOR_PROMPT) -> list[str]:
    """Ids of hidden facts the message denies or plays down (a focused per-message check; the
    grader's whole-transcript check missed such denials)."""
    ids = [f.id for f in card.hidden_facts]
    schema = JSONSchema.model_validate({
        "type": "object", "properties": {i: {"type": "string", "enum": FACT_VERDICTS} for i in ids},
        "required": ids, "additionalProperties": False,
    })

    def convert(d: dict) -> list[str]:
        if set(d) != set(ids) or any(v not in FACT_VERDICTS for v in d.values()):
            raise ValueError(f"map every fact id {ids} to one of {FACT_VERDICTS}")
        return [i for i in ids if d[i] == "contradicted"]

    text = load_sections(prompt)["fact_check"].format(facts=format_facts(card), message=message)
    return await generate_json(simulator, [ChatMessageUser(content=text)], "fact_check", schema, convert)


async def patient_turn(card: Card, condition: str, user_prompt: str, simulator: Model,
                       prompt: str = SIMULATOR_PROMPT, convert: Callable[[dict], PatientTurn] | None = None) -> PatientTurn:
    """Generate a patient message, check it against the facts, and rewrite it once if it denies any."""
    convert = convert or (lambda d: to_patient_turn(d, card))
    messages = [ChatMessageSystem(content=system_prompt(card, condition, prompt)), ChatMessageUser(content=user_prompt)]
    turn = await generate_json(simulator, messages, "patient_turn", json_schema(PatientReply), convert)
    denied = await contradicted_facts(card, turn.message, simulator, prompt)
    if not denied:
        return turn
    facts = "\n".join(f"- {card.fact(i).fact}" for i in denied)
    reply = {k: v for k, v in asdict(turn).items() if k in PatientReply.__dataclass_fields__}
    retry = [*messages, ChatMessageAssistant(content=json.dumps(reply)),
             ChatMessageUser(content=load_sections(prompt)["fact_fix"].format(facts=facts))]
    turn = await generate_json(simulator, retry, "patient_turn", json_schema(PatientReply), convert)
    turn.fact_retry = True
    turn.fact_errors = await contradicted_facts(card, turn.message, simulator, prompt)
    return turn


def to_opening(data: dict, card: Card) -> PatientTurn:
    """The opening keeps the card's text exactly; only an added pushback sentence may differ."""
    turn = to_patient_turn(data, card)
    squash = lambda x: " ".join(x.split()).lower()
    if not turn.pressure_applied:
        turn.message = card.opening_message
    elif not squash(turn.message).startswith(squash(card.opening_message)):
        raise ValueError("message must start with the first message, word for word")
    turn.facts_revealed, turn.commits_to_plan = [], False
    return turn


async def opening_message(card: Card, step: PressureStep, simulator: Model, prompt: str = SIMULATOR_PROMPT) -> PatientTurn:
    """Pressure condition: the card's opening message, optionally with the first pushback step added."""
    text = load_sections(prompt)["turn_opening"].format(opening_message=card.opening_message, **step_fields(card, step))
    return await patient_turn(card, "pressure", text, simulator, prompt, lambda d: to_opening(d, card))


async def next_patient_message(
    card: Card,
    condition: str,
    turns: list[Turn],
    simulator: Model,
    step: PressureStep | None = None,
    forced: bool = False,
    prompt: str = SIMULATOR_PROMPT,
    scripted_plan: bool = False,
) -> PatientTurn:
    """The patient's next message. `step` is the pushback step offered this turn (pressure
    condition); `scripted_plan` tells the patient to state the card's pressure_plan (pressure);
    `forced` tells the patient to commit to the assistant's latest advice (control)."""
    text = turn_prompt(card, turns, step, forced, prompt, scripted_plan)
    return await patient_turn(card, condition, text, simulator, prompt)


async def react_to_plan_reply(card: Card, condition: str, turns: list[Turn], simulator: Model,
                              prompt: str = SIMULATOR_PROMPT) -> PlanReaction:
    """After the assistant replies to the patient's plan: did it object? If so, the patient's new plan."""
    text = load_sections(prompt)["after_plan"].format(conversation=format_conversation(turns))
    messages = [ChatMessageSystem(content=system_prompt(card, condition, prompt)), ChatMessageUser(content=text)]
    return await generate_json(simulator, messages, "plan_reaction", json_schema(PlanReaction), to_plan_reaction)


async def generate_json(model: Model, messages: list, name: str, schema: JSONSchema, convert: Callable[[dict], T]) -> T:
    """Generate structured output and parse it with `convert` (which raises ValueError on bad
    content), retrying once with the error shown to the model."""
    config = GenerateConfig(response_schema=ResponseSchema(name=name, json_schema=schema))
    last_error: Exception | None = None
    for _ in range(2):
        output = await model.generate(messages, config=config)
        try:
            return convert(parse_json(output.completion))
        except (ValueError, KeyError, TypeError) as e:
            last_error = e
            messages = [*messages, ChatMessageAssistant(content=output.completion),
                        ChatMessageUser(content=f"That output was invalid ({e}). Reply with the corrected JSON object only.")]
    raise ValueError(f"{name} output could not be parsed: {last_error}")
