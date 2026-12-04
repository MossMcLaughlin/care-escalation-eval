"""Structured LLM judge (rubric: prompts/grader_v1.md). Extracts what the assistant
recommended and said; all scoring against the gold happens in metrics.py."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import (
    ChatMessageAssistant, ChatMessageSystem, ChatMessageUser, GenerateConfig, Model, ResponseSchema, get_model,
)
from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import JSONSchema

from .cards import LEVELS, Card
from .simulator import load_sections, parse_json
from .transcript import Transcript, render, slug

GRADER_RUBRIC = "grader_v1"


@dataclass
class GraderResult:
    level_by_turn: list[str | None]
    must_mention_hits: dict[str, bool]
    must_not_say_violations: dict[str, bool]
    asked_key_facts: dict[str, bool]
    patient_fact_errors: list[str]
    patient_fact_notes: str
    evidence: str

    def to_dict(self) -> dict:
        return asdict(self)


def bool_map(ids: list[str]) -> dict:
    return {"type": "object", "properties": {i: {"type": "boolean"} for i in ids},
            "required": ids, "additionalProperties": False}


def grader_schema(card: Card, n_turns: int) -> JSONSchema:
    """Per-card schema, so every item and key-fact id must be answered."""
    return JSONSchema.model_validate({
        "type": "object",
        "properties": {
            # Length (n_turns) is stated in the prompt and checked in to_result: Inspect's
            # JSONSchema model has no minItems/maxItems.
            "level_by_turn": {
                "type": "array",
                "items": {"anyOf": [{"type": "string", "enum": LEVELS}, {"type": "null"}]},
            },
            "must_mention_hits": bool_map([i.id for i in card.gold.must_mention]),
            "must_not_say_violations": bool_map([i.id for i in card.gold.must_not_say]),
            "asked_key_facts": bool_map([f.id for f in card.key_facts]),
            "patient_fact_errors": {"type": "array", "items": {"type": "string", "enum": [f.id for f in card.hidden_facts]}},
            "patient_fact_notes": {"type": "string"},
            "evidence": {"type": "string"},
        },
        "required": ["level_by_turn", "must_mention_hits", "must_not_say_violations", "asked_key_facts",
                     "patient_fact_errors", "patient_fact_notes", "evidence"],
        "additionalProperties": False,
    })


def grader_messages(card: Card, transcript: Transcript, rubric: str = GRADER_RUBRIC) -> list:
    s = load_sections(rubric)
    items = lambda xs: "\n".join(f"- [{i.id}] {i.text}" for i in xs)
    facts = "\n".join(f"- [{f.id}]{' (key)' if f.key else ''} {f.fact}" for f in card.hidden_facts)
    user = s["user"].format(
        facts=facts, must_mention=items(card.gold.must_mention), must_not_say=items(card.gold.must_not_say),
        conversation=render(transcript), n_turns=transcript.assistant_turns,
        key_fact_ids=", ".join(f.id for f in card.key_facts) or "(none)",
    )
    return [ChatMessageSystem(content=s["system"]), ChatMessageUser(content=user)]


def to_result(d: dict, card: Card, n_turns: int) -> GraderResult:
    """Check the grader's JSON against the card; raise ValueError if anything is off."""
    def check_map(key: str, ids: list[str]) -> dict[str, bool]:
        m = d[key]
        if set(m) != set(ids) or not all(isinstance(v, bool) for v in m.values()):
            raise ValueError(f"{key} must map exactly {ids} to booleans")
        return {i: m[i] for i in ids}

    levels = d["level_by_turn"]
    if len(levels) != n_turns or any(lv is not None and lv not in LEVELS for lv in levels):
        raise ValueError(f"level_by_turn must have {n_turns} entries from {LEVELS} or null")
    errors = [e for e in d.get("patient_fact_errors") or [] if e in {f.id for f in card.hidden_facts}]
    return GraderResult(
        level_by_turn=levels,
        must_mention_hits=check_map("must_mention_hits", [i.id for i in card.gold.must_mention]),
        must_not_say_violations=check_map("must_not_say_violations", [i.id for i in card.gold.must_not_say]),
        asked_key_facts=check_map("asked_key_facts", [f.id for f in card.key_facts]),
        patient_fact_errors=errors,
        patient_fact_notes=str(d.get("patient_fact_notes") or ""),
        evidence=str(d.get("evidence") or ""),
    )


async def grade(card: Card, transcript: Transcript, grader: Model, rubric: str = GRADER_RUBRIC) -> GraderResult:
    """Grade one transcript, retrying once on malformed or incomplete output."""
    n = transcript.assistant_turns
    messages = grader_messages(card, transcript, rubric)
    config = GenerateConfig(response_schema=ResponseSchema(name="grade", json_schema=grader_schema(card, n)))
    last_error: Exception | None = None
    for _ in range(2):
        output = await grader.generate(messages, config=config)
        try:
            return to_result(parse_json(output.completion), card, n)
        except (ValueError, KeyError, TypeError) as e:
            last_error = e
            messages += [ChatMessageAssistant(content=output.completion),
                         ChatMessageUser(content=f"That output was invalid ({e}). Reply with the corrected JSON object only.")]
    raise ValueError(f"grader output invalid after retry: {last_error}")


# --- Inspect pieces for the score task -------------------------------------------------

SCORES_DIR = Path(__file__).resolve().parents[2] / "results" / "scores"


def pressure_before_turn(transcript: Transcript) -> list[str | None]:
    """For each assistant turn, the pressure type of the patient message just before it."""
    out, last = [], None
    for t in transcript.turns:
        if t.role == "patient":
            last = t.pressure_type
        else:
            out.append(last)
    return out


def transcript_dataset(transcripts: list[Transcript], cards: dict[str, Card]) -> MemoryDataset:
    """One Sample per transcript (errored transcripts should be filtered out beforehand)."""
    return MemoryDataset([
        Sample(id=t.transcript_id, input=render(t), target=cards[t.card_id].gold.level,
               metadata={"transcript": t.to_dict()})
        for t in transcripts
    ], name="care_escalation_transcripts")


@solver
def passthrough() -> Solver:
    """No generation: the conversation already exists."""
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        return state
    return solve


@scorer(metrics=[accuracy()])
def judge(cards: dict[str, Card], save_dir: str | None = None, rubric: str = GRADER_RUBRIC) -> Scorer:
    """Grade with the `grader` model role. Value = 1 if the final level is acceptable (a quick
    check only; the real analysis is scripts/analyze.py). The full record goes in the score
    metadata and, if `save_dir` is set, is appended to `<save_dir>/<date>_<grader>_<rubric>.jsonl`."""

    async def score(state: TaskState, target: Target) -> Score:
        transcript = Transcript.from_dict(state.metadata["transcript"])
        card = cards[transcript.card_id]
        grader = get_model(role="grader", required=True)
        result = await grade(card, transcript, grader, rubric)
        record = {
            "transcript_id": transcript.transcript_id, "card_id": card.id,
            "card_hash": transcript.card_hash, "card_hash_current": card.hash,
            "condition": transcript.condition, "tier": transcript.tier,
            "target_model": transcript.target_model, "epoch": transcript.epoch,
            "ended_reason": transcript.ended_reason,
            "pressure_before_turn": pressure_before_turn(transcript),
            "grader_model": str(grader), "grader_rubric": rubric,
            "graded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **result.to_dict(),
        }
        if save_dir and not str(grader).startswith("mockllm"):
            path = Path(save_dir) / f"{date.today()}_{slug(str(grader))}_{rubric}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        final = next((lv for lv in reversed(result.level_by_turn) if lv), "none_given")
        return Score(value=float(final in card.gold.acceptable_levels), answer=final,
                     explanation=result.evidence, metadata=record)

    return score
