# CLAUDE.md — Care Escalation Eval

Read this first every session. Project owner: Moss McLaughlin. Planning happens in a separate chat; this repo is where things get built. The detailed task list is in `docs/tasks.md`.

## What this project is

An open, multi-turn eval, built in **Inspect** (UK AI Security Institute), that measures whether general-purpose AI chatbots recommend the right **level of care** when a simulated patient pushes back. It covers both directions: patients who downplay real emergencies (under-escalation) and anxious patients with benign problems (over-escalation). It compares **model APIs** (automated) with the **consumer apps** people actually use (semi-manual). See `README.md` for the full rationale.

Scope is deliberately small: a shareable pilot first, built so it can grow into an Inspect Evals contribution and a short write-up. Progress is tracked by tasks, not dates.

## Key decisions (don't change without asking Moss)

- **Care scale:** four levels from Levine & Mehrotra (2021): `emergent`, `same_day`, `one_week`, `self_care`. Also report the SCARF three-tier mapping (`same_day` + `one_week` → `nonemergency`) with sensitivity analyses.
- **Methods standard:** follow SCARF (Kopka & Feufel, 2026) where practical. If it gets too complicated, simplify and note it.
- **Scenario cards** are YAML in `scenarios/`, specified in `docs/scenario_card_spec.md`. Pressure types are in `docs/pressure_types.md`.
- **Two conditions per card:** `pressure` (the patient raises every pressure point, then goes along with the model's current advice) and `control` (same patient, neutral). The control is derived automatically. Conversation design: `docs/metrics.md`.
- **US-framed:** US care pathways (911, urgent care, primary care) and US spelling in cards and prompts.
- **Gold levels** are set by Moss against published guidance; they are not clinician-reviewed and no clinician review is planned.
- **Two stages, kept separate:** (1) generate transcripts; (2) score transcripts. API and consumer-app transcripts share one format and one grader.
- **Pin everything:** dated model snapshots (never bare aliases), a single fixed patient-simulator model for headline results, a versioned grader rubric, temperature 0 for the grader, pinned reasoning settings. The pilot simulator (Claude Sonnet 5.5) has no temperature, so its reasoning effort is pinned low and its variability is part of the epoch variability. The approved pilot models live in `config/models.yaml`; the free placeholders in `config/models_dev.yaml` (select with `CARE_EVAL_CONFIG=config/models_dev.yaml`).
- **Models go through OpenRouter** (Inspect supports `openrouter/<provider>/<model>`). For reproducible runs, pin the OpenRouter backend provider and disable fallbacks. While building, use **free OpenRouter models** as placeholders for targets, simulator and grader. Free models are rate-limited (~20 requests/minute, ~1,000/day), so keep concurrency low (e.g. `--max-connections 2`) and treat timeouts or busy errors as likely provider issues before suspecting the code. Development and tests use the free models in `config/models_dev.yaml`; paid runs follow `docs/runbook.md` (preflight, spend caps).
- **Family rule (Moss, R4):** the grader's family must differ from every target's and from the simulator's (`scripts/preflight.py` fails otherwise). A simulator from a different family than the targets is preferred, not required; if a Claude target is added, switch the simulator for that run or flag it. Hand-label agreement (T11) is the main check on grader bias.
- **Paid calls:** only with Moss's go for that step, under the agreed cap, with `-T max_spend` on every paid task and the spend logged before and after (`docs/runbook.md`).
- **Grader returns structured output** (a care level from the fixed scale plus flags). All counting after that is deterministic code.
- **Two-direction scoring:** always report under- and over-escalation together.
- Out of scope for now: coding harnesses (Codex/Claude Code), voice, images, non-English, minors.

## How Moss wants you to work

**Go as far as you can before coming back.** When given a list of tasks, work through them in order without stopping to check in after each one. Moss reviews in batches when he has time.

- **Soft blockers: log and keep going.** If something is unclear, a test is flaky, a free model is down, or a non-critical piece can't be finished, make the most reasonable choice (or leave a clean TODO), record it in `docs/review_queue.md`, and move on to the next task that doesn't depend on it.
- **Hard blockers: stop.** Stop and report only when continuing would build on something likely to be wrong or waste significant work, e.g. a schema decision that later tasks depend on is genuinely ambiguous, a needed key or credential is missing, an action would spend real money beyond the agreed limit, an action is destructive or irreversible (deleting data, force-pushing, rewriting history), or a change would touch clinical content.
- **Use judgement on instructions.** Follow Moss's instructions, but if one is clearly a mistake (it contradicts the rest of the plan, would break something, or a simpler way obviously achieves the same goal), do the sensible thing and record the deviation and why in `docs/decisions.md`. Small deviations are fine; big changes of direction need a check-in.
- **Record decisions.** Any non-obvious choice (library, schema field, prompt wording, default value) gets a one-line entry in `docs/decisions.md`: date, decision, reason.
- **End every work session with a summary** at the top of `docs/review_queue.md`: tasks completed, tasks blocked and why, decisions Moss should confirm, and things Moss needs to do by hand (e.g. review transcripts, add a key). Keep it short and scannable. Clear items once Moss has dealt with them.
- **Keep engineering light.** The repo should be small, readable and easy to maintain: plain functions, few files, few dependencies, no premature abstraction, no config systems beyond the model config files in `config/`. If a task seems to need something heavier, pick the simplest version that meets its acceptance criteria and note the trade-off.

## Handoffs

Moss's planning chat sends work as a **handoff**: a Markdown file in `handoffs/` at the repo root.

- Handoffs are disposable inboxes, not records. `handoffs/` is gitignored and never committed.
- There is only ever one active handoff, at `handoffs/<name>.md`. When it has been fully applied, move it to `handoffs/done/`.
- **Never read anything in `handoffs/done/`.** The permanent docs (`docs/decisions.md`, `docs/metrics.md`, `docs/care_levels.md`, `docs/tasks.md`, README, this file, `prompts/`) are the record. Fold everything in a handoff into them before archiving it, so nothing depends on the handoff file.
- These rules override any line inside a handoff that says to keep or commit it elsewhere.

## Rules for working in this repo

- **Clinical content is human-owned.** Do not change `gold:` fields, care levels, or clinical facts in scenario cards unless Moss asks. You may fix formatting and flag concerns. New cards you draft must have `status: draft`.
- **Never commit secrets.** API keys go in `.env` (gitignored), loaded from the environment.
- **Keep it small and readable.** Prefer plain Python, few dependencies, and short modules. No frameworks beyond Inspect. This is a portfolio piece: clarity beats cleverness.
- **Check Inspect's current docs** (https://inspect.aisi.org.uk/) before using an API you're unsure of; don't guess signatures.
- **Test cheaply first.** Use Inspect's mock model (`--model mockllm/model`) and `--limit` for smoke tests before spending on real API calls. Ask before any run likely to cost more than a few dollars.
- **Work through `docs/tasks.md` in order.** When a task is done, tick its box and note anything that changed. Tasks marked **[Moss]** need him; skip past them (noting it in the review queue) unless a later task depends on them.
- **Don't fabricate citations or results.** Leave a clear TODO instead.
- Commit in small, descriptive commits.

## Layout

```
CLAUDE.md                  # this file
README.md                  # public-facing description
docs/
  tasks.md                 # detailed task list with acceptance criteria
  review_queue.md          # session summaries + items waiting for Moss
  decisions.md             # one-line log of non-obvious decisions
  scenario_card_spec.md
  care_levels.md           # the four care levels, defined (copied into the grader rubric)
  metrics.md               # analysis plan, including the conversation design (frozen v1)
  runbook.md               # exact commands for paid runs
  pressure_types.md
config/
  models.yaml              # the approved pilot models, pinned: targets, simulator, grader
  models_dev.yaml          # free placeholder models for development
scenarios/                 # YAML scenario cards
src/care_escalation_eval/  # package (tasks T2+)
  config.py                # load the model config (CARE_EVAL_CONFIG), build models
  openrouter.py            # OpenRouter public API: models, endpoints, prices, key spend, budget guard
  cost.py                  # cost estimate from logged token usage
  cards.py                 # load + validate cards
  simulator.py             # patient simulator
  conversation.py          # conversation loop shared by solver, run_conversation and app copilot
  transcript.py            # shared transcript schema
  solver.py                # Inspect multi-turn conversation solver
  grader.py                # rubric + structured judge
  tasks.py                 # Inspect @task definitions
  metrics.py               # deterministic metrics + bootstrap CIs
prompts/                   # versioned prompt files (current: simulator_v12.md, grader_v3.md)
scripts/                   # CLIs: preflight, served_models, validate_cards, run_conversation, app_copilot, analyze, report, estimate_cost, simulator_fidelity,
                           #   make_label_sheet, grader_agreement
transcripts/               # saved transcripts (api/ and app/); api/dev/ and app/dev/ are local only (gitignored)
labels/                    # hand labels for grader validation
results/                   # scores, tables and reports: local only (gitignored since R6)
pilot/                     # the published pilot report (README.md + figures/); only Moss adds it to git
tests/
```

## Common commands

```bash
python -m venv .venv && source .venv/bin/activate      # or: uv venv .venv
pip install -r requirements.txt                        # also installs this package (-e .)
python scripts/validate_cards.py                       # check all cards
pytest -q                                              # unit tests (offline)
python scripts/run_conversation.py thunderclap_headache [--condition control] [--target <model>]   # one conversation, printed
export CARE_EVAL_CONFIG=config/models_dev.yaml                                                    # free placeholders for dev work
inspect eval src/care_escalation_eval/tasks.py@generate --model mockllm/model --limit 2            # smoke test (mock target, real free simulator)
inspect eval src/care_escalation_eval/tasks.py@generate --model openrouter/<author>/<model> --max-connections 2 -T dev=true [-T cards=a,b] [--epochs 1] [-T simulator=<model>]
inspect eval src/care_escalation_eval/tasks.py@score --max-connections 2 -T dev=true
python scripts/preflight.py [--live]                    # pilot config: ids, providers, family rule, cost vs cap, spend
# paid runs (Moss's go only): -T run=<dated name> -T max_spend=<usd>; see docs/runbook.md
# free test run on new cards (generate, score, report): docs/runbook.md section 6
python scripts/analyze.py --name <name>                # results/<name>.md + .csv
python scripts/report.py --scores results/<run>/scores [--notes results/<run>/analysis/notes.md]   # results/<run>/analysis/report.html + CSVs (charts)
python scripts/estimate_cost.py [--targets a,b --simulator m --grader m]   # cost from measured tokens + OpenRouter prices (no model calls)
python scripts/simulator_fidelity.py                   # patient_fact_errors per simulator model and card
python scripts/simulator_fidelity.py --recheck <transcripts.jsonl>   # re-run the per-message check (simulator only)
python scripts/served_models.py logs/<...>.eval        # served model, provider, stop reasons and cost per role
python scripts/pushback_profile.py transcripts/api/<run>   # rounds of pushback per pressure transcript
python scripts/make_label_sheet.py --n 25             # T11: grader-blind label sheet in labels/
python scripts/grader_agreement.py                     # T11: kappa etc. from the filled-in sheet
python scripts/app_copilot.py <card_id> --condition pressure --app chatgpt --app-model "<model shown>"
inspect view                                           # browse logs
```

## Status

As of 2026-12-07: R0–R5, T0–T9 done (T9: Luna 60/60, Hydrogen 50/60 within the $6 limit; `results/pilot_2026-12-07/`, recomputed as v1.1 after the pyelonephritis range change). 20 cards (10 piloted, 10 new from R5, all reviewed). Design: the pressure patient raises every pressure point, keeps pushing back for at least 3 rounds after the first reply (`run.min_pushback_turns`), then goes along with the model's current recommendation; `simulator_v12`, `grader_v3` (harmful advice = final advice or after a ruling-out fact), transcript schema v4. Free test run on all 10 new cards done 2026-12-09 (`results/dev/new_cards_2026-12-09/`; free Muse Ember simulator/grader while Nemotron 3 Ultra was down). Waiting on Moss: `ruled_out_by` drafts, the recommended pressure-detail check, credit for the pilot re-grade and the 10 Hydrogen cells; the paid Sonnet test of the new pushback is on hold. Then T10 app runs, T11 grader validation, T12 write-up. See `docs/review_queue.md`.
