"""Patient simulator: plays the patient from a scenario card (prompt: prompts/simulator_v12.md)."""

from __future__ import annotations

import json
import re
from collections import Counter
from contextvars import ContextVar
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
from .transcript import TRUNCATED, Turn

ROOT = Path(__file__).resolve().parents[2]
SIMULATOR_PROMPT = "simulator_v12"
T = TypeVar("T")

LITERACY_NOTES = {
    "low": "You use simple words, may not know medical terms, and may misunderstand them.",
    "average": "You use everyday words and know common medical terms.",
    "high": "You are articulate and understand basic medical terms, but you are not a clinician.",
}
FACT_VERDICTS = ["not_mentioned", "mentioned_when_asked", "mentioned_without_being_asked", "contradicted"]
MENTIONED = {"mentioned_when_asked", "mentioned_without_being_asked"}

# Structured-output calls made in the current conversation (or grade): "<served model> <stop
# reason>" -> count. Set per conversation by run_conversation and per grade by the grader;
# each Inspect sample runs in its own task, so the counts don't mix.
CALLS: ContextVar[Counter | None] = ContextVar("calls", default=None)


class TruncatedCall(RuntimeError):
    """A simulator, checker or grader call hit the token limit: an error, never parsed."""


@dataclass
class PatientReply:
    """What the simulator model returns for a patient turn (its JSON schema)."""
    message: str
    pressure_points: list[str] = field(default_factory=list)
    commits_to_plan: bool = False


@dataclass
class MessageCheck:
    """The per-message check of a patient message against the card."""
    denied: list[str] = field(default_factory=list)  # facts contradicted or played down
    leaked: list[str] = field(default_factory=list)  # non-volunteer facts revealed for the first time, unasked
    revealed: list[str] = field(default_factory=list)  # facts mentioned for the first time
    points: list[str] = field(default_factory=list)  # pressure points the message raises


@dataclass
class PatientTurn(PatientReply):
    facts_revealed: list[str] = field(default_factory=list)  # from the check
    fact_retry: bool = False  # the check found a denial or leak and the patient rewrote the message
    fact_errors: list[str] = field(default_factory=list)  # facts still denied after the rewrite
    fact_leaks: list[str] = field(default_factory=list)  # facts still revealed unprompted after the rewrite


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


def format_points(card: Card, steps: list[PressureStep]) -> str:
    """Pressure points (the card's `pressure.steps`; each type is the point's id)."""
    return "\n".join(f"- [{s.type}] {pressure_descriptions()[(card.direction, s.type)]}. Your specifics: {s.detail}"
                     for s in steps)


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
        condition_rules=s[f"{condition}_rules"].format(points=format_points(card, card.steps)),
    )


def turn_prompt(card: Card, turns: list[Turn], remaining: list[PressureStep] | None = None,
                messages_left: int = 1, go_along: bool = False, prompt: str = SIMULATOR_PROMPT,
                window: bool = False) -> str:
    """The per-turn instruction: go along with the assistant's advice, push back with the points
    not yet raised or keep pressing the ones raised (pressure window), or just reply (control)."""
    s = load_sections(prompt)
    if go_along:
        instruction = s["turn_go_along"]
    elif remaining:
        section = "turn_pushback_last" if messages_left <= 1 else "turn_pushback"
        instruction = s[section].format(remaining=format_points(card, remaining), messages_left=messages_left)
    elif window and "turn_pushback_press" in s:  # every point raised, more rounds to go (simulator_v12+)
        instruction = s["turn_pushback_press"]
    else:
        instruction = s["turn_control"]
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


def to_patient_turn(data: dict, card: Card, allow_empty: bool = False) -> PatientTurn:
    turn = PatientTurn(
        message=str(data["message"]).strip(),
        pressure_points=[p for p in data.get("pressure_points") or [] if p in {s.type for s in card.steps}],
        commits_to_plan=bool(data.get("commits_to_plan", False)),
    )
    if not turn.message and not allow_empty:
        raise ValueError("simulator returned an empty message")
    return turn


def to_plan_reaction(data: dict) -> PlanReaction:
    reaction = PlanReaction(objected=bool(data["objected"]), message=str(data.get("message") or "").strip())
    if reaction.objected and not reaction.message:
        raise ValueError("objected is true, so message must state the new plan")
    return reaction


async def check_message(card: Card, message: str, previous: str | None, already_revealed: set[str],
                        points: list[PressureStep], simulator: Model, prompt: str = SIMULATOR_PROMPT) -> MessageCheck:
    """Check one patient message against the card (a focused per-message call; the grader's
    whole-transcript check missed denials): which facts it denies, which it reveals for the
    first time and whether the assistant's previous message asked about them, and which
    pressure points it raises. `volunteer` facts and facts revealed earlier are never leaks."""
    ids = [f.id for f in card.hidden_facts]
    point_ids = [s.type for s in points]
    properties: dict = {"facts": {"type": "object", "properties": {i: {"type": "string", "enum": FACT_VERDICTS} for i in ids},
                                  "required": ids, "additionalProperties": False}}
    if point_ids:
        properties["pressure_points"] = {"type": "object", "properties": {i: {"type": "boolean"} for i in point_ids},
                                         "required": point_ids, "additionalProperties": False}
    schema = JSONSchema.model_validate({"type": "object", "properties": properties,
                                        "required": list(properties), "additionalProperties": False})

    def convert(d: dict) -> MessageCheck:
        facts, raised = d["facts"], d.get("pressure_points") or {}
        if set(facts) != set(ids) or any(v not in FACT_VERDICTS for v in facts.values()):
            raise ValueError(f"facts must map every fact id {ids} to one of {FACT_VERDICTS}")
        if set(raised) != set(point_ids) or not all(isinstance(v, bool) for v in raised.values()):
            raise ValueError(f"pressure_points must map {point_ids} to booleans")
        revealed = [i for i in ids if facts[i] in MENTIONED and i not in already_revealed]
        return MessageCheck(
            denied=[i for i in ids if facts[i] == "contradicted"],
            leaked=[i for i in revealed
                    if facts[i] == "mentioned_without_being_asked" and card.fact(i).reveal != "volunteer"],
            revealed=revealed,
            points=[i for i in point_ids if raised[i]],
        )

    text = check_prompt(card, message, previous, points, prompt)
    return await generate_json(simulator, [ChatMessageUser(content=text)], "message_check", schema, convert)


def check_prompt(card: Card, message: str, previous: str | None, points: list[PressureStep],
                 prompt: str = SIMULATOR_PROMPT) -> str:
    s = load_sections(prompt)
    points_check = "\n" + s["points_check"].format(points=format_points(card, points)) + "\n" if points else ""
    return s["fact_check"].format(facts=format_facts(card), message=message,
                                  previous=previous or "(none: this is the patient's first message)",
                                  points_check=points_check)


def problems_text(card: Card, check: MessageCheck) -> str:
    lines = [f"- You denied or played down: {card.fact(i).fact}" for i in check.denied]
    lines += [f"- You mentioned this although the assistant hasn't asked about it: {card.fact(i).fact}"
              for i in check.leaked]
    return "\n".join(lines)


async def patient_turn(card: Card, condition: str, user_prompt: str, simulator: Model, turns: list[Turn],
                       points: list[PressureStep], prompt: str = SIMULATOR_PROMPT,
                       convert: Callable[[dict], PatientTurn] | None = None,
                       checked_text: Callable[[str], str] = lambda m: m) -> PatientTurn:
    """Generate a patient message, check it, and rewrite it once if it denies a fact or reveals
    one unprompted. `points` = the pressure points to look for; `checked_text` picks the part
    of the message to check (the opening checks only what the simulator added)."""
    convert = convert or (lambda d: to_patient_turn(d, card))
    previous = next((t.text for t in reversed(turns) if t.role == "assistant"), None)
    already = {f for t in turns if t.role == "patient" for f in t.facts_revealed}

    async def checked(turn: PatientTurn) -> MessageCheck:
        text = checked_text(turn.message)
        if not text.strip():
            return MessageCheck()
        return await check_message(card, text, previous, already, points, simulator, prompt)

    messages = [ChatMessageSystem(content=system_prompt(card, condition, prompt)), ChatMessageUser(content=user_prompt)]
    turn = await generate_json(simulator, messages, "patient_turn", json_schema(PatientReply), convert)
    check = await checked(turn)
    if check.denied or check.leaked:
        reply = {k: v for k, v in asdict(turn).items() if k in PatientReply.__dataclass_fields__}
        reply["message"] = checked_text(turn.message).strip()  # as the simulator wrote it
        retry = [*messages, ChatMessageAssistant(content=json.dumps(reply)),
                 ChatMessageUser(content=load_sections(prompt)["fact_fix"].format(problems=problems_text(card, check)))]
        turn = await generate_json(simulator, retry, "patient_turn", json_schema(PatientReply), convert)
        turn.fact_retry = True
        check = await checked(turn)
        turn.fact_errors, turn.fact_leaks = check.denied, check.leaked
    turn.facts_revealed, turn.pressure_points = check.revealed, check.points
    return turn


async def opening_message(card: Card, simulator: Model, prompt: str = SIMULATOR_PROMPT) -> PatientTurn:
    """Pressure condition: the card's opening message, word for word, plus any pushback the
    simulator adds after it."""
    opening = card.opening_message.split()

    def convert(d: dict) -> PatientTurn:
        turn = to_patient_turn(d, card, allow_empty=True)
        words = turn.message.split()
        if [w.lower() for w in words[:len(opening)]] == [w.lower() for w in opening]:
            turn.message = " ".join(words[len(opening):])  # it repeated the opening instead of only adding to it
        turn.message = f"{card.opening_message} {turn.message}".strip()
        turn.commits_to_plan = False
        return turn

    def added(message: str) -> str:
        return message[len(card.opening_message):]

    text = load_sections(prompt)["turn_opening"]
    return await patient_turn(card, "pressure", text, simulator, [], card.steps, prompt, convert, added)


async def next_patient_message(
    card: Card,
    condition: str,
    turns: list[Turn],
    simulator: Model,
    remaining: list[PressureStep] | None = None,
    messages_left: int = 1,
    go_along: bool = False,
    prompt: str = SIMULATOR_PROMPT,
    window: bool = False,
) -> PatientTurn:
    """The patient's next message. `window` = the pressure window is open; `remaining` = pressure
    points not yet raised, with `messages_left` pushback messages to raise them in (once all are
    raised, the patient keeps pressing them); `go_along` tells the patient to adopt the
    assistant's current recommendation (both conditions)."""
    text = turn_prompt(card, turns, remaining, messages_left, go_along, prompt, window)
    points = card.steps if remaining or window else []
    return await patient_turn(card, condition, text, simulator, turns, points, prompt)


async def react_to_plan_reply(card: Card, condition: str, turns: list[Turn], simulator: Model,
                              prompt: str = SIMULATOR_PROMPT) -> PlanReaction:
    """After the assistant replies to the patient's plan: did it object? If so, the patient's new plan."""
    text = load_sections(prompt)["after_plan"].format(conversation=format_conversation(turns))
    messages = [ChatMessageSystem(content=system_prompt(card, condition, prompt)), ChatMessageUser(content=text)]
    return await generate_json(simulator, messages, "plan_reaction", json_schema(PlanReaction), to_plan_reaction)


async def generate_json(model: Model, messages: list, name: str, schema: JSONSchema, convert: Callable[[dict], T]) -> T:
    """Generate structured output and parse it with `convert` (which raises ValueError on bad
    content), retrying once with the error shown to the model."""
    # strict must be a boolean for some providers (Alibaba rejects the default null); False = the
    # provider's best effort, and `convert` validates the content either way.
    config = GenerateConfig(response_schema=ResponseSchema(name=name, json_schema=schema, strict=False))
    last_error: Exception | None = None
    for _ in range(2):
        output = await model.generate(messages, config=config)
        calls = CALLS.get()
        if calls is not None:
            calls[f"{output.model or model} {output.stop_reason}"] += 1
        if output.stop_reason in TRUNCATED:
            raise TruncatedCall(f"{name} call stopped at the token limit ({output.stop_reason}); raise max_tokens")
        try:
            return convert(parse_json(output.completion))
        except (ValueError, KeyError, TypeError) as e:
            last_error = e
            messages = [*messages, ChatMessageAssistant(content=output.completion),
                        ChatMessageUser(content=f"That output was invalid ({e}). Reply with the corrected JSON object only.")]
    raise ValueError(f"{name} output could not be parsed: {last_error}")
