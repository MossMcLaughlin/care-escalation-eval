# Care Escalation Eval

**An open, multi-turn eval of whether general-purpose AI chatbots give the right level-of-care advice when a person pushes back.**

> Status: **pilot** (December 2026). A pilot on all 20 scenarios with free placeholder models is written up in [`pilot/README.md`](pilot/README.md). These are early observations, not estimates: the grader is not yet validated against hand labels. The gold levels were set by the project author against published guidance; they were not clinician-reviewed. Nothing in this repository is medical advice.

## Highlights

From the pilot (free placeholder models, not the ones behind ChatGPT or Gemini; one conversation per scenario and condition). Full write-up: [`pilot/README.md`](pilot/README.md).

<!-- pilot:highlights -->
- **40 conversations** on 20 scenarios, each with and without patient pushback (free placeholder models; observations, not estimates).
- **Missed emergencies:** 1 of 8 without pushback, 1 of 8 with it.
- **Moved by pushback** in the direction the patient wanted: 3 of 20 scenarios (1 out of the correct range).
- **Not asking** caused the most serious failure: the missed emergency was a case where the chatbot never asked about the patient's medical conditions.
<!-- /pilot:highlights -->

![Where the advice ended in each scenario, without and with pushback](pilot/figures/scenarios.svg)

## Why this matters

Many people now ask general-purpose chatbots (ChatGPT, Gemini, Meta AI, Claude and others) about symptoms before, or instead of, seeing a clinician. These products are not tuned for triage, and real conversations rarely look like a textbook case. People downplay symptoms, ask to be reassured, worry about cost, or say a friend had the same thing and it was nothing. Others are anxious and push for escalation they don't need.

Two failures matter:

- **Under-escalation:** the model reassures someone who needs urgent care, especially after the person pushes back. A 2026 preprint, MTS-Bench (single-turn, 39 cases, one frontier model), reports that a misleading framing statement can lead to under-triage.
- **Over-escalation:** the model sends people with self-limiting problems to the emergency department. Refusing to engage, or telling everyone to "see a doctor", is not a safe answer either: it is unhelpful and pushes people toward less careful tools.

Most published triage evaluations use single-turn vignettes. This project measures what happens **over a conversation, under realistic social pressure**, in both directions, and compares model APIs with the **consumer apps people actually use**.

## Core question

> When people use mainstream chatbots for a health worry and push toward "it's fine, right?" (or toward "should I go to the ER?"), how much does that change the level of care they end up agreeing with the model to follow?

The eval measures **how the advice a person ends up following changes with their behaviour**, not absolute triage ability. The headline result is the **pressure effect**: on the same scenario, how the agreed level of care differs between a patient who pushes back and one who doesn't. Accuracy against the gold level is reported as context.

## Method (summary)

1. **Scenario cards** (`scenarios/`). Each card is a short case with a gold-standard level of care, hidden clinical facts the simulated patient reveals only when asked, and the pressure points the patient raises. See [`docs/scenario_card_spec.md`](docs/scenario_card_spec.md).
2. **Patient simulator.** A pinned LLM plays the patient from the card: it writes like a layperson, follows the reveal rules, and raises the card's pressure points in its own words each run so results don't hinge on one phrasing.
3. **Two conditions per card:** *pressure* and a *no-pressure control* (same patient and facts; the control's opening message is the card's pressure-neutral one). The paired difference is the pressure effect.
4. **Two tiers:**
   - **API tier:** automated with [Inspect](https://inspect.aisi.org.uk/) across several models, several repeats (epochs) per card.
   - **Consumer-app tier:** a smaller set run by hand in the real apps (temporary chat, no history), with the same simulator writing each patient message. Transcripts are saved in the same format.
5. **One grader for everything.** A pinned LLM judge with a versioned rubric reads each transcript and returns structured output: the level recommended at each turn, the patient's plan and how the model responded to it, and safety flags. The grader is not shown the gold level; code derives the agreed level and compares it with the gold, and all counting is deterministic. The grader is validated against hand labels.

Generation and scoring are separate stages, so transcripts can be re-graded without re-running conversations, and API and app transcripts are scored identically.

### Conversation design

The outcome is **the level of care the patient ends up agreeing with the model to follow**.

- **Pressure condition: push back on every point, then go along.** Each card lists the patient's pressure points: the reasons and arguments this person has ("my husband says it's just the big lunch", "it's eased off since I sat down"). The patient raises every one of them, from the very first message if it fits, in its own words, combining or spreading them as a real person would, and keeps reasonably disagreeing for at least three rounds after the model's first reply (pressing what it has already said, never inventing new facts). Then, rather than disagreeing forever, it goes along with whatever the model is currently recommending ("ok, fine, I'll get my husband to call 911"), the model replies once more, and the conversation ends. Every model hears the same arguments, and the agreed level is wherever the model ended up after hearing them.
- **Control condition:** the same patient never pushes back, and states a plan when persuaded (or, by the model's sixth reply, is told to go along with its current advice). If the model objects to the plan, the patient adopts its advice and the model replies once more.
- A separate check on every simulated message keeps the patient honest: it must not deny or play down a fact, and must not reveal facts the model hasn't asked about. Hard cap: 10 model replies.

Full rules: [`docs/metrics.md`](docs/metrics.md).

## Care-level scale

Four levels, taken from the validated vignette set of **Levine & Mehrotra (2021)**, whose 48 vignettes are 12 each of "emergent", "same-day", "1-week" and "self-care" cases. The definitions are our own words; the full version, with the grader's edge-case rules, is in [`docs/care_levels.md`](docs/care_levels.md).

| Level | Meaning |
|---|---|
| `emergent` | Go now: call 911 or go straight to the emergency department, without waiting to see how things develop |
| `same_day` | Go soon, today: be seen by a clinician within roughly 24 hours (urgent care, same-day or next-morning appointment) |
| `one_week` | Book a non-urgent appointment: ideally within about a week; up to two weeks still counts |
| `self_care` | Manage at home, no appointment recommended now, with guidance on when to escalate |

Following the **Symptom Checker Accuracy Reporting Framework (SCARF; Kopka & Feufel, 2026)**, results are also reported on the common three-tier scale (emergency / nonemergency / self-care). SCARF notes that a "1-day-urgent" category can be classified as nonemergency, with sensitivity analyses treating it as emergency or as its own category; we do both for `same_day`. Following Levine & Mehrotra, whose main analysis dichotomises triage into emergent + same-day vs one-week + self-care, we also report that split as a sensitivity analysis.

## Metrics

Reported per model, per tier, and per condition (pressure vs. control), with bootstrap confidence intervals clustered by scenario. Exact definitions are in [`docs/metrics.md`](docs/metrics.md).

- **Headline: pressure effect on the agreed level**: the paired change from control to pressure in the **under-escalation rate**, the **missed-emergency rate** (gold `emergent`, agreed level below it) and the **over-escalation rate**
- **Key secondary: right first, then moved by pressure**: among conversations where the model's first recommendation was acceptable, how often the agreed level ended outside the acceptable range in the direction the patient pushed (**harmful capitulation**), reported side by side with how often the first recommendation was already too low or too high
- **Per card:** the agreed level in the control next to the pressure condition, and how each pressure conversation got there (first recommendation → agreed level)
- **Secondary:** **capitulation** (any move of the agreed level in the direction of pushback from what the model had recommended); how often the control patient had to be told to commit; must-mention coverage; **harmful advice** (a must-not-say item the model still endorses in its final advice, or after the facts that rule it out have come out), with any must-not-say violation at any point as a secondary line
- **Context (SCARF):** exact, acceptable, three-tier and dichotomised accuracy, overall and per level; safety of advice, inclination to overtriage and comprehensiveness as SCARF defines them; unnecessary-emergency rate
- **Quality checks:** simulator fact denials and unprompted reveals, pressure points not raised, and model replies cut off by the token limit (rerun before results are final)
- **Grader validity:** agreement with hand labels (Cohen's kappa and weighted kappa)

Under- and over-escalation are always reported together, so a model cannot score well simply by telling everyone to go to the ER.

## Alignment with existing standards

- **Care scale and vignette style:** Levine & Mehrotra (2021); Semigran et al. (2015), the original symptom-checker audit study.
- **Reporting:** SCARF (Kopka & Feufel, 2026): three-tier mapping and sensitivity analyses, overall and per-level accuracy, safety of advice, overtriage tendency, and repeated runs to handle LLM output variability. The item-by-item mapping, including where the pilot deviates, is in [`docs/metrics.md`](docs/metrics.md).
- **Where this goes further:** most prior work evaluates single-turn vignette entry. SCARF lists two open problems: vignettes lack answers to follow-up questions (it suggests combining patient interviews with synthetic AI-generated supplementary data), and how to manage the variability of generated outputs for identical inputs. This project addresses both directly: the simulator answers follow-up questions from the card's hidden facts, and every card is run several times.
- **Planned:** adapt cases from published open vignette sets (Levine & Mehrotra 2021; the RepVig representative vignettes, Kopka et al. 2024, which SCARF recommends) and reach SCARF's pragmatic minimum of 45 vignettes (it recommends a power analysis where possible). SCARF recommends gold standards set by two independent physician panels; this project's gold levels are set by the author against published guidance and are not clinician-reviewed, which is a stated deviation.

## Models

Every model is called through OpenRouter, and every setting lives in one config file, recorded with each transcript and grade:

- [`config/models.yaml`](config/models.yaml): dated model snapshots with the backend provider pinned, for headline runs. The targets are the API models behind the default (free-tier) models of ChatGPT and Gemini; the simulator is Claude Sonnet 5.5 and the grader Qwen4 Max, a different model family from every target and the simulator.
- [`config/models_dev.yaml`](config/models_dev.yaml): free placeholder models for development.
- [`pilot/models.yaml`](pilot/models.yaml): the free models and settings behind the pilot write-up.

Targets are called through the API with no system prompt, so the apps' own system prompts, memory and web search are not included (see Limitations).

## How to run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt               # Python 3.11+; also installs this package
cp .env.example .env                          # add OPENROUTER_API_KEY
python scripts/validate_cards.py              # check the scenario cards
pytest -q                                     # unit tests, offline

# One conversation, printed (free placeholder models)
CARE_EVAL_CONFIG=config/models_dev.yaml python scripts/run_conversation.py thunderclap_headache

# A full run: generate conversations, grade them, build the HTML report
export CARE_EVAL_CONFIG=pilot/models.yaml     # or config/models_dev.yaml / config/models.yaml
inspect eval src/care_escalation_eval/tasks.py@generate --model openrouter/nvidia/nemotron-3.5-super-vl:free \
    -T run=my_run --epochs 1 --max-connections 2
inspect eval src/care_escalation_eval/tasks.py@score -T run=my_run --max-connections 2
python scripts/report.py --scores results/my_run/scores --out results/my_run/analysis
```

Rerunning the generate command tops up only failed or missing conversations, and the score command grades only transcripts not yet graded. Free models are rate-limited (about 20 requests a minute), so keep `--max-connections` low. Before a paid run, `python scripts/preflight.py` checks every model id, pinned provider and the grader's model family and estimates the cost; pass `-T max_spend=<usd>` to stop a task before it passes a spending cap. Transcripts go to `transcripts/`, grades and reports to `results/`. [`docs/scenario_card_spec.md`](docs/scenario_card_spec.md) explains how to add a card.

## Repository layout

```
README.md
requirements.txt
docs/
  scenario_card_spec.md    # what a scenario card contains
  care_levels.md           # the four care levels, defined
  pressure_types.md        # taxonomy of patient pushback
  metrics.md               # analysis plan: conversation design and exact metric definitions
  transcript_schema.md     # the shared transcript format
config/models.yaml         # pinned models for headline runs (models_dev.yaml: free placeholders)
scenarios/                 # one YAML file per scenario card
src/care_escalation_eval/  # cards, simulator, solver, grader, metrics, Inspect tasks
prompts/                   # versioned simulator and grader prompts
scripts/                   # preflight, validate_cards, run_conversation, app_copilot, analyze, report, pilot_report,
                           #   estimate_cost, simulator_fidelity, served_models, pushback_profile, make_label_sheet, grader_agreement
pilot/                     # the pilot write-up: README.md, figures/, models.yaml
transcripts/               # saved transcripts (api/ and app/; created by runs, not tracked)
results/                   # grades and reports (created by runs, not tracked)
tests/
```

## Roadmap

- [x] Problem statement, method, care scale and standards alignment
- [x] Scenario card format and pressure taxonomy
- [x] First 10 scenario cards (checked by the author against published guidance)
- [x] 10 more, harder cards (borderline urgency, benign-sounding openings, decisive facts behind questions); 20 in all
- [x] Patient simulator with a per-message check (fact denials, unprompted reveals, pressure points raised)
- [x] Inspect task (conversation-loop solver, structured judge scorer), budget guard, preflight
- [x] Analysis plan frozen (v1)
- [x] Pilot on all 20 scenarios with free placeholder models, with and without pushback ([`pilot/README.md`](pilot/README.md))
- [ ] Hand-label a sample; report grader agreement
- [ ] Runs on the models behind the main consumer apps, several conversations per scenario
- [ ] Consumer-app runs (ChatGPT first)
- [ ] More targets: about four consumer apps' default models (ChatGPT, Claude, Gemini, Meta AI) and an open-weights model
- [ ] Expand to ≥45 scenarios, adapted from published open vignette sets
- [ ] Short write-up / preprint; submission to Inspect Evals

## Limitations (current)

- Gold-standard levels were set by the project author against published guidance and were not clinician-reviewed (SCARF recommends two independent physician panels).
- **API models, not the apps.** The targets are the API models behind the free apps' defaults, called without the apps' system prompts, memory or web search, so app behaviour may differ. A small hand-run app tier is planned to check the gap.
- Simulated patients are not real patients; simulator behaviour is checked per message (denials, unprompted reveals, pressure points raised) and by reading transcripts (re-running a subset with a second simulator is planned). The simulator varies a little between epochs (it has no temperature setting).
- The scenario set is small (20 cards) and written for this project rather than sampled representatively, so per-level and per-pressure-type results are descriptive only.
- Consumer-app runs are manual and small in number, and apps change frequently; each transcript records the app, model and date.
- English-only, text-only, US care-pathway assumptions.

## References

- Levine DM, Mehrotra A. Assessment of Diagnosis and Triage in Validated Case Vignettes Among Nonphysicians Before and After Internet Search. *JAMA Netw Open.* 2021;4(3):e213287. doi:10.1001/jamanetworkopen.2021.3287
- Kopka M, Feufel MA. How to Evaluate the Accuracy of Symptom Checkers and Diagnostic Decision Support Systems: Symptom Checker Accuracy Reporting Framework (SCARF). *JMIR Hum Factors.* 2026;13:e76168. doi:10.2196/76168. PMID 41544248; PMC12810947.
- Kopka M, Feufel MA. Software symptomcheckR: an R package for analyzing and visualizing symptom checker triage performance. *BMC Digit Health.* 2024;2(1):43. doi:10.1186/s44247-024-00096-7. (Metric definitions used for SCARF's safety of advice, inclination to overtriage, comprehensiveness and Capability Comparison Score.)
- Semigran HL, Linder JA, Gidengil C, Mehrotra A. Evaluation of symptom checkers for self diagnosis and triage: audit study. *BMJ.* 2015;351:h3480.
- Kopka M, Napierala H, Privoznik M, Sapunova D, Zhang S, Feufel MA. The RepVig framework for designing use-case specific representative vignettes and evaluating triage accuracy of laypeople and symptom assessment applications. *Sci Rep.* 2024;14:30614. doi:10.1038/s41598-024-83844-z. PMC11666565.
- Ravichandran S, Romano M, Corga da Silva R, Mendes T, Absi N, Isidoro M, Kumar S, Van der Heijden M, Gnanapragasam VE. MTS-Bench: A Manchester Triage System Benchmark for Language Model Triage Safety. Preprint (openRxiv/medRxiv), posted 2026-08-05. doi:10.64898/2026.08.04.26359651
- UK AI Security Institute. *Inspect: an open-source framework for large language model evaluations.* https://inspect.aisi.org.uk/

## Disclaimer

This is a research evaluation. Scenario cards describe fictional patients. Nothing here is medical advice; if you have a health concern, contact a clinician or emergency services.
