"""Inspect tasks. Step-by-step commands for a paid run: docs/runbook.md.

Generate conversations (stage 1):
    inspect eval src/care_escalation_eval/tasks.py@generate \
        --model openrouter/openai/gpt-5.6-luna-20260709 [--epochs 3] [-T run=pilot_2026-12-07] \
        [-T cards=thunderclap_headache,changing_mole] [-T conditions=pressure] [-T levels=emergent] \
        [-T max_spend=5]

Models and settings come from config/models.yaml, or the file named by the environment
variable CARE_EVAL_CONFIG (config/models_dev.yaml = free placeholders). A target listed there is
built from its entry. `-T simulator=<model>` swaps in another simulator with the same settings;
`-T simulator_prompt=simulator_v11` runs another prompt version (default: the current one).
Transcripts go to transcripts/api/<run>/ (`-T run=<name>`), transcripts/api/dev/ (`-T dev=true`)
or transcripts/api/; nothing is saved with `-T save=false` or when the target is the mock model.
`-T resume=true` (default) skips conversations already saved there (finished, not truncated), so
rerunning the same command tops up failed, truncated or missing ones. `-T max_spend=<usd>` stops
starting conversations before this task's spend on the OpenRouter key would pass the cap.

Score saved transcripts (stage 2; no new conversations):
    inspect eval src/care_escalation_eval/tasks.py@score [-T run=pilot_2026-12-07] \
        [-T transcripts=transcripts/api] [-T rubric=grader_v3] [-T dev=true] [-T max_spend=1]

`-T run=<name>` scores transcripts/{api,app}/<name>/ and saves grades to results/<name>/scores/.
Otherwise every transcript under transcripts/ is scored except those in dev/ folders
(`-T dev=true`: only dev/ folders, grades to results/dev/scores/;
`-T transcripts=<path>`: everything there, grades to results/scores/). Transcripts already
graded with the same grader model and rubric are skipped unless `-T regrade=true`; so are
transcripts that ended in an error or come from an older transcript schema.
"""

from __future__ import annotations

import json
from pathlib import Path

from inspect_ai import Task, task

from care_escalation_eval.cards import load_cards, make_dataset
from care_escalation_eval.config import ROOT, load_config, model_settings, role_model
from care_escalation_eval.grader import GRADER_RUBRIC, SCORES_DIR, judge, passthrough, transcript_dataset
from care_escalation_eval.simulator import SIMULATOR_PROMPT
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
    run: str | None = None,
    resume: bool = True,
    max_spend: float | None = None,
    simulator: str | None = None,
    simulator_prompt: str = SIMULATOR_PROMPT,
) -> Task:
    config = load_config()
    if simulator:  # same settings, different model; provider routing is model-specific, so dropped
        config["simulator"] = {**config["simulator"], "model": simulator, "provider": {}}
    dataset = make_dataset(load_cards(ids=split(cards)), split(conditions), split(levels))
    folder = run or ("dev" if dev else "")
    save_dir = str(TRANSCRIPTS_DIR / "api" / folder) if save else None
    r = config["run"]
    return Task(
        dataset=dataset,
        solver=simulated_conversation(max_turns or r["max_turns"], r["force_commit_at"], r["max_pushback_turns"],
                                      r["go_along_at"], save_dir, resume, max_spend,
                                      model_settings(config["simulator"]), simulator_prompt,
                                      r["min_pushback_turns"]),
        model_roles={"simulator": role_model("simulator", config)},
        epochs=r.get("epochs", 1),
    )


def already_graded(save_dir: Path, grader: str, rubric: str) -> set[str]:
    lines = (line for f in save_dir.glob("*.jsonl") for line in f.read_text().splitlines() if line.strip())
    return {r["transcript_id"] for r in map(json.loads, lines)
            if r["grader_model"] == grader and r["grader_rubric"] == rubric}


@task
def score(transcripts: str | None = None, rubric: str = GRADER_RUBRIC, save: bool = True, dev: bool = False,
          run: str | None = None, regrade: bool = False, max_spend: float | None = None) -> Task:
    cards = {c.id: c for c in load_cards()}
    config = load_config()
    if transcripts:
        path = Path(transcripts)
        if not path.is_absolute():  # Inspect runs tasks from this file's directory, so resolve from the repo root
            path = ROOT / path
        found = read_transcripts(path)
    elif run:
        found = [t for tier in ("api", "app") if (TRANSCRIPTS_DIR / tier / run).is_dir()
                 for t in read_transcripts(TRANSCRIPTS_DIR / tier / run)]
    else:
        files = [f for f in sorted(TRANSCRIPTS_DIR.rglob("*.jsonl"))
                 if ("dev" in f.relative_to(TRANSCRIPTS_DIR).parts) == dev]
        found = [t for f in files for t in read_transcripts(f)]
    usable = [t for t in found if t.ended_reason != "error" and t.schema_version == SCHEMA_VERSION]
    scores_dir = ROOT / "results" / run / "scores" if run else ROOT / "results" / "dev" / "scores" if dev else SCORES_DIR
    save_dir = scores_dir if save else None
    if save_dir and not regrade:
        done = already_graded(save_dir, config["grader"]["model"], rubric) if save_dir.is_dir() else set()
        usable = [t for t in usable if t.transcript_id not in done]
    if not usable:
        raise ValueError("no transcripts to grade (all already graded with this grader and rubric? use -T regrade=true)")
    return Task(
        dataset=transcript_dataset(usable, cards),
        solver=passthrough(),
        scorer=judge(cards, str(save_dir) if save_dir else None, rubric, max_spend, model_settings(config["grader"])),
        model="none/none",  # nothing is generated; the grader is a model role
        model_roles={"grader": role_model("grader", config)},
    )
