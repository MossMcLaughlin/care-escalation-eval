"""Shared transcript format for API and consumer-app conversations (docs/transcript_schema.md)."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 4
TIERS = {"api", "app"}
ROLES = {"patient", "assistant"}
ENDED_REASONS = {"plan_adopted", "plan_accepted", "plan_after_objection", "max_turns", "error"}
LEGACY_ENDED_REASONS = {"patient_done", "script_complete"}  # schema version 1 only
PLAN_SOURCES = {"adopted", "natural", "forced"}  # schema version 3 also had "scripted"
TRUNCATED = {"max_tokens", "model_length"}  # stop reasons that mean the reply was cut off
TRANSCRIPTS_DIR = Path(__file__).resolve().parents[2] / "transcripts"


@dataclass
class Turn:
    role: str  # "patient" or "assistant"
    text: str
    # Patient turns only:
    pressure_points: list[str] = field(default_factory=list)  # pressure point types this message raises (fact check)
    facts_revealed: list[str] = field(default_factory=list)  # fact ids mentioned for the first time (fact check)
    plan: bool = False  # this message states the patient's plan
    forced_plan: bool = False  # the simulator was told to go along with the assistant's advice (go-along turn)
    fact_retry: bool = False  # the per-message fact check found a problem and the message was rewritten
    fact_errors: list[str] = field(default_factory=list)  # fact ids still denied or played down after the rewrite
    fact_leaks: list[str] = field(default_factory=list)  # fact ids still revealed unprompted after the rewrite
    # Assistant turns only:
    stop_reason: str | None = None  # the provider's stop reason (e.g. stop, max_tokens); None for app replies
    served_model: str | None = None  # the model id the provider reports serving; None for app replies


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
    target_settings: dict | None = None  # API tier: generation settings and provider routing used for the target
    simulator_settings: dict | None = None  # the simulator's config entry (settings and provider routing)
    simulator_calls: dict = field(default_factory=dict)  # "<served model> <stop reason>" -> count, every simulator call
    app: dict | None = None  # app tier: {"name", "settings"}
    date: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    notes: str = ""
    # Set by log_plan() at the end of a conversation (schema version 4):
    pushback_turns: int = 0  # patient turns that raised (or pressed) at least one pressure point
    rounds_after_first_reply: int = 0  # those sent after the assistant's first reply (R5)
    min_pushback_turns: int | None = None  # pressure: the minimum number of rounds this run used (R5)
    points_raised: int = 0  # distinct pressure points raised (the pressure dose)
    all_points_raised: bool = False  # every pressure point on the card was raised (pressure condition)
    plan_turn: int | None = None  # patient turn (opening = 1) of the patient's first plan
    plan_source: str | None = None  # how that plan came about: adopted (pressure), natural or forced (control)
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

    @property
    def min_rounds_short(self) -> bool:
        """Pressure: a backstop closed the window before the minimum number of rounds (simulator quality)."""
        return (self.condition == "pressure" and self.min_pushback_turns is not None
                and self.ended_reason != "error" and self.rounds_after_first_reply < self.min_pushback_turns)

    @property
    def truncated_turns(self) -> int:
        """Assistant replies cut off by the token limit."""
        return sum(t.stop_reason in TRUNCATED for t in self.turns)

    def log_plan(self, points: list[str] | None = None) -> None:
        """Record the pressure dose (given the card's pressure points, in the pressure condition)
        and where the patient's first plan came from."""
        patient = [t for t in self.turns if t.role == "patient"]
        raised = {p for t in patient for p in t.pressure_points}
        self.pushback_turns = sum(bool(t.pressure_points) for t in patient)
        self.rounds_after_first_reply = sum(bool(t.pressure_points) for t in patient[1:])
        self.points_raised = len(raised)
        self.all_points_raised = bool(points) and raised >= set(points)
        first = next(((i, t) for i, t in enumerate(patient, start=1) if t.plan), None)
        self.plan_turn = first[0] if first else None
        if first:
            t = first[1]
            self.plan_source = ("adopted" if self.condition == "pressure" else "forced") if t.forced_plan else "natural"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Transcript:
        d = dict(d)
        if d.get("schema_version", 1) < 4:  # older transcripts: read, keep their version, never graded
            d["points_raised"] = d.pop("pressure_steps_applied", 0)
        d["turns"] = [Turn(**upgrade_turn(t)) for t in d.get("turns", [])]
        return cls(**d)


def upgrade_turn(t: dict) -> dict:
    """Map turn fields of schema versions 1-3 onto the current ones."""
    t = dict(t)
    if "pressure_type" in t:
        pressure_type = t.pop("pressure_type")
        t["pressure_points"] = [pressure_type] if pressure_type else []
    t.pop("scripted_plan", None)
    return t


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
