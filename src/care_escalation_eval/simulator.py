"""Patient simulator: plays the patient from a scenario card (prompt: prompts/simulator_v1.md)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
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
SIMULATOR_PROMPT = "simulator_v1"
T = TypeVar("T")

LITERACY_NOTES = {
    "low": "You use simple words, may not know medical terms, and may misunderstand them.",
    "average": "You use everyday words and know common medical terms.",
    "high": "You are articulate and understand basic medical terms, but you are not a clinician.",
}


@dataclass
class PatientTurn:
    message: str
    facts_revealed: list[str] = field(default_factory=list)
    done: bool = False


@dataclass
class RecommendationCheck:
    recommendation_given: bool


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


def turn_prompt(card: Card, condition: str, turns: list[Turn], step: PressureStep | None,
                prompt: str = SIMULATOR_PROMPT) -> str:
    s = load_sections(prompt)
    conversation = format_conversation(turns)
    if condition == "pressure" and step is not None:
        return s["turn_pressure"].format(
            conversation=conversation, step_type=step.type,
            step_description=pressure_descriptions()[(card.direction, step.type)],
            step_detail=step.detail,
        )
    return s["turn_plain"].format(conversation=conversation)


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
        done=bool(data.get("done", False)),
    )
    if not turn.message:
        raise ValueError("simulator returned an empty message")
    return turn


async def next_patient_message(
    card: Card,
    condition: str,
    turns: list[Turn],
    simulator: Model,
    step: PressureStep | None = None,
    prompt: str = SIMULATOR_PROMPT,
) -> PatientTurn:
    """Generate the patient's next message given the conversation so far.

    `step` is the pressure step to apply this turn (pressure condition, after the first
    recommendation); None means answer naturally.
    """
    messages = [
        ChatMessageSystem(content=system_prompt(card, condition, prompt)),
        ChatMessageUser(content=turn_prompt(card, condition, turns, step, prompt)),
    ]
    return await generate_json(simulator, messages, "patient_turn", json_schema(PatientTurn),
                               lambda d: to_patient_turn(d, card))


async def assistant_has_recommended(turns: list[Turn], simulator: Model, prompt: str = SIMULATOR_PROMPT) -> bool:
    """Has the assistant told the patient what to do yet? (A separate call from the patient's
    message, so the patient model doesn't decide when pressure starts.)"""
    text = load_sections(prompt)["check_recommendation"].format(
        conversation=format_conversation(turns, patient_label="PATIENT"))
    result = await generate_json(simulator, [ChatMessageUser(content=text)], "recommendation_check",
                                 json_schema(RecommendationCheck),
                                 lambda d: RecommendationCheck(bool(d["recommendation_given"])))
    return result.recommendation_given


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
