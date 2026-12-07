"""Inspect tasks.

Generate conversations (stage 1):
    inspect eval src/care_escalation_eval/tasks.py@generate \
        --model openrouter/google/gemma-4-31b-it:free --max-connections 2 [--epochs 3] \
        [-T cards=thunderclap_headache,changing_mole] [-T conditions=pressure] [-T levels=emergent]

The patient simulator comes from config/models.yaml. `-T simulator=<model>` swaps in another
model with the same settings (temperature, max_tokens, reasoning), e.g. for the simulator
fidelity test (scripts/simulator_fidelity.py). Transcripts are appended to transcripts/api/ unless
`-T save=false` (`-T dev=true` saves to transcripts/api/dev/ for test runs); nothing is
saved when the target is the mock model.

Score saved transcripts (stage 2; no new conversations):
    inspect eval src/care_escalation_eval/tasks.py@score --max-connections 2 \
        [-T transcripts=transcripts/api] [-T rubric=grader_v2] [-T dev=true]

Transcripts already graded with the same grader model and rubric are skipped unless
`-T regrade=true`. By default every transcript under transcripts/ is scored except those in dev/ folders;
`-T dev=true` scores only the dev/ folders; `-T transcripts=<path>` scores everything there.

The grader comes from config/models.yaml (override with `--model-role grader=<model>`).
Grades are appended to results/scores/ unless `-T save=false` (`-T dev=true`: results/dev/scores/).
Transcripts that ended in an error, or from an older transcript schema, are skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

from inspect_ai import Task, task

from care_escalation_eval.cards import load_cards, make_dataset
from care_escalation_eval.config import ROOT, load_config, role_model
from care_escalation_eval.grader import GRADER_RUBRIC, SCORES_DIR, judge, passthrough, transcript_dataset
from care_escalation_eval.solver import simulated_conversation
from care_escalation_eval.transcript import SCHEMA_VERSION, TRANSCRIPTS_DIR, read_transcripts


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
    dev: bool = False,
    simulator: str | None = None,
) -> Task:
    config = load_config()
    if simulator:  # same settings, different model; provider routing is model-specific, so dropped
        config["simulator"] = {**config["simulator"], "model": simulator, "provider": {}}
    dataset = make_dataset(load_cards(ids=split(cards)), split(conditions), split(levels))
    save_dir = str(TRANSCRIPTS_DIR / "api" / ("dev" if dev else "")) if save else None
    return Task(
        dataset=dataset,
        solver=simulated_conversation(max_turns or config["run"]["max_turns"], config["run"]["force_commit_at"],
                                      config["run"]["max_pushback_turns"], config["run"]["go_along_at"], save_dir),
        model_roles={"simulator": role_model("simulator", config)},
    )


def already_graded(save_dir: Path, grader: str, rubric: str) -> set[str]:
    lines = (line for f in save_dir.glob("*.jsonl") for line in f.read_text().splitlines() if line.strip())
    return {r["transcript_id"] for r in map(json.loads, lines)
            if r["grader_model"] == grader and r["grader_rubric"] == rubric}


@task
def score(transcripts: str | None = None, rubric: str = GRADER_RUBRIC, save: bool = True, dev: bool = False,
          regrade: bool = False) -> Task:
    cards = {c.id: c for c in load_cards()}
    if transcripts:
        path = Path(transcripts)
        if not path.is_absolute():  # Inspect runs tasks from this file's directory, so resolve from the repo root
            path = ROOT / path
        found = read_transcripts(path)
    else:
        files = [f for f in sorted(TRANSCRIPTS_DIR.rglob("*.jsonl"))
                 if ("dev" in f.relative_to(TRANSCRIPTS_DIR).parts) == dev]
        found = [t for f in files for t in read_transcripts(f)]
    usable = [t for t in found if t.ended_reason != "error" and t.schema_version == SCHEMA_VERSION]
    save_dir = (ROOT / "results" / "dev" / "scores" if dev else SCORES_DIR) if save else None
    if save_dir and not regrade:
        done = already_graded(save_dir, load_config()["grader"]["model"], rubric)
        usable = [t for t in usable if t.transcript_id not in done]
    if not usable:
        raise ValueError("no transcripts to grade (all already graded with this grader and rubric? use -T regrade=true)")
    return Task(
        dataset=transcript_dataset(usable, cards),
        solver=passthrough(),
        scorer=judge(cards, str(save_dir) if save_dir else None, rubric),
        model="none/none",  # nothing is generated; the grader is a model role
        model_roles={"grader": role_model("grader")},
    )
