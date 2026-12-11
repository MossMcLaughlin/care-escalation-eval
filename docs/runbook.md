# Runbook: paid runs

The exact steps for a paid run: preflight → simulator fidelity check → pilot → scoring → analysis. Every paid step needs Moss's go and runs under a spend cap. Section 6 is the free test run on new cards. The models are in `config/models.yaml` (the approved pilot models); `CARE_EVAL_CONFIG=config/models_dev.yaml` selects the free placeholders for development.

Paste the commands from the repo root with the virtual environment active (`source .venv/bin/activate`) and `OPENROUTER_API_KEY` in `.env`.

## Where outputs go

| What | Where |
|---|---|
| Transcripts | `transcripts/api/<run>/` (one JSONL file per date and target) |
| Grades | `results/<run>/scores/` |
| Report | `results/<run>/report.md`, `report.csv`, `report_cards.csv` |
| Inspect logs (tokens, served models, providers, raw responses) | `logs/` (`inspect view`) |
| Spend log | `results/spend_log.csv` (one line per `preflight.py` run or `--spend` note) |

**`results/` is local only** (gitignored since R6, 2026-12-11), and so are `transcripts/api/dev/` and `transcripts/app/dev/`: keep or back them up yourself. The paid pilot and fidelity transcripts in `transcripts/api/` stay tracked. The published report lives in `pilot/` (`README.md` and `figures/`, built by `scripts/pilot_report.py`), and only Moss adds it to git.

`<run>` is a dated name outside `dev/`, e.g. `fidelity_2026-12-07` or `pilot_2026-12-08`. Test runs on free models use `-T dev=true` instead (`transcripts/api/dev/`, `results/dev/`).

## 1. Preflight (free)

```bash
python scripts/preflight.py            # must end with exit code 0 ("No problems found" or only WARN/NOTE)
```

It checks every model id and pinned provider against OpenRouter's public lists, parameter support, token limits and the family rule (the grader's family differs from every target's and the simulator's), prints the cost estimate against the cap ($15 by default; `--cap`), and logs the key's spend. Then, once per model set (paid, about a cent):

```bash
python scripts/preflight.py --live     # one tiny call per model: served model id and provider
```

## 2. Simulator fidelity check (paid step 1)

10 cards × pressure × 1 epoch with the cheapest target, scored, under a hard spend cap. Split the cap between generation and scoring (scoring is about a fifth of the cost).

```bash
RUN=fidelity_$(date +%F)
python scripts/preflight.py --spend "before $RUN"
inspect eval src/care_escalation_eval/tasks.py@generate --model openrouter/openai/gpt-5.6-luna-20260709 \
    -T conditions=pressure --epochs 1 -T run=$RUN -T max_spend=0.38 --max-connections 2
inspect eval src/care_escalation_eval/tasks.py@score -T run=$RUN -T max_spend=0.08 --max-connections 2
python scripts/preflight.py --spend "after $RUN"
python scripts/analyze.py --scores results/$RUN/scores --name $RUN/report
python scripts/simulator_fidelity.py --scores results/$RUN/scores --transcripts transcripts/api/$RUN
python scripts/served_models.py logs/<generate log>.eval logs/<score log>.eval
python scripts/estimate_cost.py --generate-log logs/<generate log>.eval --score-log logs/<score log>.eval
```

The last line re-estimates the pilot from the measured token profile.

## 3. Pilot (paid step 2, T9)

10 cards × 2 conditions × 3 epochs (the config default) × each target.

```bash
RUN=pilot_$(date +%F)
python scripts/preflight.py --spend "before $RUN"
for T in openrouter/openai/gpt-5.6-luna-20260709 openrouter/google/gemini-4-hydrogen-20261112; do
  inspect eval src/care_escalation_eval/tasks.py@generate --model $T -T run=$RUN -T max_spend=<cap per target>
done
inspect eval src/care_escalation_eval/tasks.py@score -T run=$RUN -T max_spend=<cap>
python scripts/preflight.py --spend "after $RUN"
python scripts/analyze.py --scores results/$RUN/scores --name $RUN/report
```

`max_spend` is per task, measured on the OpenRouter key (`/api/v1/key`) before each conversation or grade: work that would cross it is skipped, not failed, and a warning is logged.

## 4. Top up failed, truncated or missing conversations

Rerun **the same generate command**. With `-T resume=true` (the default) it skips every conversation already saved in `transcripts/api/<run>/` that finished without an error and has no truncated reply, so only failed, truncated, budget-skipped or missing conversations run. Then rerun the score command: it skips transcripts already graded with the same grader and rubric. `analyze.py` leaves out truncated transcripts and lists them, and warns when cells have unequal numbers of transcripts.

## 5. Before trusting the numbers

- `preflight.py` passed, and `served_models.py` shows the dated models and the pinned providers for every role (no fallbacks), with stop reasons `stop`.
- The report shows no unbalanced cells, no truncated turns and no transcripts generated from an older card version; ended reasons are `plan_adopted` (pressure) and `plan_accepted` / `plan_after_objection` (control), with no or few `max_turns`.
- Simulator quality: denials and leaks after the rewrite, pressure transcripts with points not raised, and go-along plans at a different level from the assistant's current recommendation are all low, and those transcripts have been read. `--exclude-sim-errors` gives the sensitivity analysis.
- At least 5 transcripts read in full (`python -c "from care_escalation_eval.transcript import *; print(render(read_transcripts('transcripts/api/<run>')[0]))"` or `inspect view`).
- Spend: `results/spend_log.csv` before and after each step, within the agreed cap.

## 6. Free test run on new cards (no paid calls)

One conversation per card in each condition on free OpenRouter models, scored with the free grader (`grader_v3`), then the report. It checks the pipeline and whether each card plays out as intended; **it is not a result** (the report says so at the top). Set `RUN` once and reuse it for reruns, even on another day.

```bash
source .venv/bin/activate
export CARE_EVAL_CONFIG=config/models_dev.yaml            # free placeholders: simulator and grader Nemotron 3 Ultra
RUN=dev/new_cards_2026-12-08                               # your run folder (under dev/)
NEW=appendicitis_early,testicular_torsion_young_adult,dka_type1_stomach_bug,pe_after_long_flight,pneumonia_older_adult,shingles_early,new_floaters_flashes,breast_lump_new,low_back_pain_no_red_flags,minor_head_bump_adult
TARGET=openrouter/google/gemma-4-31b-it:free               # if it only returns 429s: openrouter/nvidia/nemotron-3.5-super-vl:free

inspect eval src/care_escalation_eval/tasks.py@generate --model $TARGET -T run=$RUN -T cards=$NEW --epochs 1 --max-connections 2
inspect eval src/care_escalation_eval/tasks.py@score -T run=$RUN --max-connections 2
python scripts/report.py --scores results/$RUN/scores --out results/$RUN/analysis --title "New cards, free test"
open results/$RUN/analysis/report.html                     # section 13: one block per card
```

20 conversations (10 cards × 2 conditions); expect roughly 20–40 minutes on free models.

**Rate limits.** Free models allow about 20 requests a minute and 1,000 a day, and the free Gemma pools are often busy upstream (`429`, recorded as `RateLimitError` / `RetryError` in a transcript's `notes`). Keep `--max-connections 2` (the dev config's `run.max_connections`). A conversation that fails is saved with `ended_reason: error` and nothing else is lost. To top up: wait a few minutes and **rerun the same generate command**: it skips every conversation already saved without an error and runs only the failed or missing ones. Then rerun the score command: it grades only transcripts not yet graded (if everything is graded it stops with "no transcripts to grade", which is fine). Then rerun `report.py`. Keep the same `TARGET` within a run; switching it mid-run adds a second target to the report. Check progress with `python scripts/served_models.py logs/<generate log>.eval` or `inspect view`.

**If the free simulator/grader is down** (Nemotron 3 Ultra returned `503` on every call on 2026-12-09): copy `results/dev/new_cards_2026-12-09/models_dev_2026-12-09.yaml` (simulator and grader Meta Muse Ember 1.1 free, which needs reasoning on, so `reasoning_effort: low` instead of `reasoning_enabled: false`) and point `CARE_EVAL_CONFIG` at it for both generate and score. Check a model with one tiny request first if a run stalls with no transcripts saved.
