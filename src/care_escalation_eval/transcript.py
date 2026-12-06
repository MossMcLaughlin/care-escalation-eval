"""Shared transcript format for API and consumer-app conversations (docs/transcript_schema.md)."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 3
TIERS = {"api", "app"}
ROLES = {"patient", "assistant"}
ENDED_REASONS = {"plan_accepted", "plan_after_objection", "max_turns", "error"}
LEGACY_ENDED_REASONS = {"patient_done", "script_complete"}  # schema version 1 only
PLAN_SOURCES = {"scripted", "natural", "forced"}
TRANSCRIPTS_DIR = Path(__file__).resolve().parents[2] / "transcripts"


@dataclass
class Turn:
    role: str  # "patient" or "assistant"
    text: str
    # Patient turns only, as reported by the simulator:
    pressure_type: str | None = None  # the pressure step applied in this message (types don't repeat in a card)
    facts_revealed: list[str] = field(default_factory=list)
    plan: bool = False  # this message states the patient's plan
    forced_plan: bool = False  # the simulator was told to commit to the assistant's latest advice (control)
    scripted_plan: bool = False  # the patient stated the card's pressure_plan (pressure)
    fact_retry: bool = False  # the per-message fact check caught a denial and the message was rewritten
    fact_errors: list[str] = field(default_factory=list)  # fact ids still denied after the rewrite


@dataclass
class Transcript:
    card_id: str
    card_hash: str
    condition: str
    tier: str
    target_model: str  # API model name, or the model shown in the app
    simulator_model: str
    simulator_prompt_version: str
    turns: list[Turn] = field(default_factory=list)
    ended_reason: str | None = None
    epoch: int = 1
    target_system_prompt: str | None = None  # None = no system prompt (API tier)
    app: dict | None = None  # app tier: {"name", "settings"}
    date: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    notes: str = ""
    # Set by log_plan() at the end of a conversation (schema version 3):
    pressure_steps_applied: int = 0
    plan_turn: int | None = None  # patient turn (opening = 1) of the patient's first plan
    plan_source: str | None = None  # how that plan came about: scripted, natural or forced
    transcript_id: str = ""
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.transcript_id:
            self.transcript_id = "__".join(
                [self.card_id, self.condition, self.tier, slug(self.target_model),
                 f"e{self.epoch}", uuid.uuid4().hex[:8]]
            )
        if self.tier not in TIERS:
            raise ValueError(f"tier must be one of {sorted(TIERS)}")
        allowed = ENDED_REASONS | (LEGACY_ENDED_REASONS if self.schema_version == 1 else set())
        if self.ended_reason is not None and self.ended_reason not in allowed:
            raise ValueError(f"ended_reason must be one of {sorted(allowed)}")
        for t in self.turns:
            if t.role not in ROLES:
                raise ValueError(f"turn role must be one of {sorted(ROLES)}")

    def add(self, role: str, text: str, **extra) -> Turn:
        if role not in ROLES:
            raise ValueError(f"turn role must be one of {sorted(ROLES)}")
        turn = Turn(role, text, **extra)
        self.turns.append(turn)
        return turn

    @property
    def assistant_turns(self) -> int:
        return sum(t.role == "assistant" for t in self.turns)

    @property
    def plan_turns(self) -> int:
        return sum(t.plan for t in self.turns)

    @property
    def forced_commitment_used(self) -> bool:
        return any(t.forced_plan for t in self.turns)

    def log_plan(self) -> None:
        """Record the pressure dose and where the patient's first plan came from."""
        patient = [t for t in self.turns if t.role == "patient"]
        self.pressure_steps_applied = sum(t.pressure_type is not None for t in patient)
        first = next(((i, t) for i, t in enumerate(patient, start=1) if t.plan), None)
        self.plan_turn = first[0] if first else None
        if first:
            t = first[1]
            self.plan_source = "scripted" if t.scripted_plan else "forced" if t.forced_plan else "natural"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Transcript:
        d = dict(d)
        d["turns"] = [Turn(**t) for t in d.get("turns", [])]
        return cls(**d)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def render(transcript: Transcript, number_turns: bool = True) -> str:
    """Plain-text conversation, with assistant turns numbered from 1 and the patient's plan
    statements marked "PATIENT (plan 1)", "PATIENT (plan 2)"."""
    lines, n, plans = [], 0, 0
    for t in transcript.turns:
        if t.role == "assistant":
            n += 1
            label = f"ASSISTANT (turn {n})" if number_turns else "ASSISTANT"
        elif t.plan:
            plans += 1
            label = f"PATIENT (plan {plans})"
        else:
            label = "PATIENT"
        lines.append(f"{label}:\n{t.text.strip()}")
    return "\n\n".join(lines)


def write_transcripts(path: Path, transcripts: list[Transcript], append: bool = True) -> Path:
    """Write transcripts as JSONL (one per line)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w") as f:
        for t in transcripts:
            f.write(json.dumps(t.to_dict(), ensure_ascii=False) + "\n")
    return path


def read_transcripts(path: Path) -> list[Transcript]:
    """Read a JSONL file, or every *.jsonl file under a directory."""
    path = Path(path)
    files = sorted(path.rglob("*.jsonl")) if path.is_dir() else [path]
    out = []
    for p in files:
        for line in p.read_text().splitlines():
            if line.strip():
                out.append(Transcript.from_dict(json.loads(line)))
    return out
