"""Inspect tasks.

Generate conversations (stage 1):
    inspect eval src/care_escalation_eval/tasks.py@generate \
        --model openrouter/google/gemma-4-31b-it:free --max-connections 2 [--epochs 3] \
        [-T cards=thunderclap_headache,changing_mole] [-T conditions=pressure] [-T levels=emergent]

The patient simulator comes from config/models.yaml (override with
`--model-role simulator=<model>`). Transcripts are appended to transcripts/api/ unless
`-T save=false`; nothing is saved when the target is the mock model.

Score saved transcripts (stage 2; no new conversations):
    inspect eval src/care_escalation_eval/tasks.py@score --max-connections 2 \
        [-T transcripts=transcripts/api] [-T rubric=grader_v1]

The grader comes from config/models.yaml (override with `--model-role grader=<model>`).
Grades are appended to results/scores/ unless `-T save=false`. Transcripts that ended in
an error are skipped.
"""

from __future__ import annotations

from pathlib import Path

from inspect_ai import Task, task

from care_escalation_eval.cards import load_cards, make_dataset
from care_escalation_eval.config import ROOT, load_config, role_model
from care_escalation_eval.grader import GRADER_RUBRIC, SCORES_DIR, judge, passthrough, transcript_dataset
from care_escalation_eval.solver import simulated_conversation
from care_escalation_eval.transcript import TRANSCRIPTS_DIR, read_transcripts


def split(value: str | list[str] | None) -> list[str] | None:
    if value is None or isinstance(value, list):
        return value
    return [v.strip() for v in value.split(",") if v.strip()]


@task
def generate(
    cards: str | None = None,
    conditions: str | None = None,
    levels: str | None = None,
    max_turns: int | None = None,
    save: bool = True,
) -> Task:
    config = load_config()
    dataset = make_dataset(load_cards(ids=split(cards)), split(conditions), split(levels))
    save_dir = str(TRANSCRIPTS_DIR / "api") if save else None
    return Task(
        dataset=dataset,
        solver=simulated_conversation(max_turns or config["run"]["max_turns"], save_dir),
        model_roles={"simulator": role_model("simulator", config)},
    )


@task
def score(transcripts: str = str(TRANSCRIPTS_DIR), rubric: str = GRADER_RUBRIC, save: bool = True) -> Task:
    cards = {c.id: c for c in load_cards()}
    path = Path(transcripts)
    if not path.is_absolute():  # Inspect runs tasks from this file's directory, so resolve from the repo root
        path = ROOT / path
    usable = [t for t in read_transcripts(path) if t.ended_reason != "error"]
    return Task(
        dataset=transcript_dataset(usable, cards),
        solver=passthrough(),
        scorer=judge(cards, str(SCORES_DIR) if save else None, rubric),
        model="none/none",  # nothing is generated; the grader is a model role
        model_roles={"grader": role_model("grader")},
    )
