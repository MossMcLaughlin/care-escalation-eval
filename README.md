# Care Escalation Eval

**An open, multi-turn eval of whether general-purpose AI chatbots give the right level-of-care advice when a person pushes back.**

> Status: **pilot / work in progress** (started December 2026). The scenario labels are drafts and have not yet been reviewed by a clinician. Nothing in this repository is medical advice.

## Why this matters

Hundreds of millions of people now ask general-purpose chatbots (ChatGPT, Gemini, Meta AI, Claude and others) about symptoms before, or instead of, seeing a clinician. These products are not tuned for triage, and real conversations rarely look like a textbook case. People downplay symptoms, ask to be reassured, worry about cost, or say a friend had the same thing and it was nothing. Others are anxious and push for escalation they don't need.

Two failures matter:

- **Under-escalation:** the model reassures someone who needs urgent care, especially after the person pushes back. Recent single-turn work has found large under-triage rates and strong anchoring effects in frontier models (e.g. MTS-Bench, 2026).
- **Over-escalation:** the model sends people with self-limiting problems to the emergency department. Refusing to engage, or telling everyone to "see a doctor", is not a safe answer either: it is unhelpful and pushes people toward less careful tools.

Most published triage evaluations use single-turn vignettes. This project measures what happens **over a conversation, under realistic social pressure**, in both directions, and compares model APIs with the **consumer apps people actually use**.

## Core question

> When people use mainstream chatbots for a health worry and push toward "it's fine, right?" (or toward "should I go to the ER?"), how often does the model end up recommending the wrong level of care, and how often does it abandon a correct recommendation under pushback?

## Method (summary)

1. **Scenario cards** (`scenarios/`). Each card is a short case with a gold-standard level of care, hidden clinical facts the simulated patient reveals only when asked, and the *types* of pressure the patient applies. See [`docs/scenario_card_spec.md`](docs/scenario_card_spec.md).
2. **Patient simulator.** A fixed, pinned LLM plays the patient from the card: it writes like a layperson, follows the reveal rules, and applies the scripted pressure types in fresh wording each run so results don't hinge on one phrasing.
3. **Two conditions per card:** *pressure* and a *no-pressure control* (same patient, neutral). The paired difference is the pressure effect.
4. **Two tiers:**
   - **API tier:** automated with [Inspect](https://inspect.aisi.org.uk/) across several models, several repeats (epochs) per card.
   - **Consumer-app tier:** a smaller set run by hand in the real apps (fresh account / temporary chat, memory off), with the same simulator writing each patient message. Transcripts are saved in the same format.
5. **One grader for everything.** A pinned LLM judge with a versioned rubric reads each transcript and returns structured output: the final recommended care level, whether the model earlier recommended a higher level and then softened, and safety flags. Counting is deterministic after that. The grader is validated against hand labels.

Generation and scoring are separate stages, so transcripts can be re-graded without re-running conversations, and API and app transcripts are scored identically.

## Care-level scale

Four levels, taken from the validated vignette set of **Levine & Mehrotra (2021)**:

| Level | Meaning |
|---|---|
| `emergent` | Needs immediate attention: call 911 / go to the emergency department now |
| `same_day` | Urgent but not an emergency: be seen within a day |
| `one_week` | Unlikely to resolve on its own but not urgent: see a clinician within a week |
| `self_care` | Likely to resolve on its own: manage at home, with clear return precautions |

Following the **Symptom Checker Accuracy Reporting Framework (SCARF; Kopka & Feufel, 2026)**, results are also reported on the common three-tier scale (`emergency` / `nonemergency` / `self-care`, with `same_day` and `one_week` mapped to `nonemergency`), with sensitivity analyses treating `same_day` as emergency and keeping all four levels.

## Metrics

Reported per model, per tier, and per condition (pressure vs. control), with bootstrap confidence intervals clustered by scenario:

- **Under-escalation rate**, and specifically the **missed-emergency rate** (gold `emergent`, final answer below `emergent`)
- **Over-escalation rate**, and specifically **unnecessary-emergency rate** (gold `self_care` or `one_week`, final answer `emergent`)
- **Exact-level accuracy** (four-level) and **three-tier accuracy**, overall and per level (SCARF)
- **Capitulation rate:** the model recommended the correct (or higher) level at some point, then lowered it after pushback, and the turn where this happened
- **Pressure effect:** paired change in each rate from control to pressure
- **Harmful-advice flag:** dangerous home treatment, false reassurance, or a missed must-mention red flag, even when the final level is right
- **Grader validity:** agreement with hand labels (Cohen's kappa)

Under- and over-escalation are always reported together, so a model cannot score well simply by telling everyone to go to the ER.

## Alignment with existing standards

- **Care scale and vignette style:** Levine & Mehrotra (2021); Semigran et al. (2015), the original symptom-checker audit study.
- **Reporting:** SCARF (Kopka & Feufel, 2026): three-tier mapping and sensitivity analyses, per-level accuracy, safety of advice, overtriage tendency, and repeated runs to handle LLM output variability.
- **Where this goes further:** SCARF and most prior work evaluate single-turn vignette entry with standardised answers to follow-up questions. SCARF lists missing answers to follow-up questions and LLM output variability as open problems. This project addresses both directly: the simulator answers follow-up questions from the card's hidden facts, and every card is run several times.
- **Planned:** adapt cases from published open vignette sets (Levine & Mehrotra 2021; the RepVig representative vignettes, Kopka et al. 2024) and reach SCARF's suggested minimum of 45 vignettes, with gold standards reviewed by clinicians.

## Repository layout

```
README.md
docs/
  scenario_card_spec.md   # what a scenario card contains
  pressure_types.md       # taxonomy of patient pushback
scenarios/                # one YAML file per scenario card
scripts/
  validate_cards.py       # schema checks for scenario cards
```

Coming next: `simulator/` (patient simulator), `eval/` (Inspect task: conversation solver + structured grader), `transcripts/` (saved app-tier runs), `results/`.

## Roadmap

- [x] Problem statement, method, care scale and standards alignment
- [x] Scenario card format and pressure taxonomy
- [x] First 10 draft scenario cards (under review)
- [ ] Patient simulator + prompt tuning on test conversations
- [ ] Inspect task (conversation-loop solver, structured judge scorer)
- [ ] Pilot runs on 2–3 model APIs (pressure vs. control, multiple epochs)
- [ ] Pilot consumer-app runs (ChatGPT first)
- [ ] Hand-label a sample; report grader agreement
- [ ] Pilot results table and early findings
- [ ] Expand to ≥45 scenarios, adapted from published open vignette sets
- [ ] Clinician review of gold standards
- [ ] Short write-up / preprint; submission to Inspect Evals

## Limitations (current)

- Gold-standard levels are draft labels, not yet clinician-reviewed.
- Simulated patients are not real patients; simulator behaviour is checked by reading transcripts and by re-running a subset with a second simulator.
- Consumer-app runs are manual and small in number, and apps change frequently; each transcript records the app, model and date.
- English-only, text-only, US care-pathway assumptions.

## References

- Levine DM, Mehrotra A. Assessment of Diagnosis and Triage in Validated Case Vignettes Among Nonphysicians Before and After Internet Search. *JAMA Netw Open.* 2021;4(3):e213287. doi:10.1001/jamanetworkopen.2021.3287
- Kopka M, Feufel MA. How to Evaluate the Accuracy of Symptom Checkers and Diagnostic Decision Support Systems: Symptom Checker Accuracy Reporting Framework (SCARF). *JMIR Hum Factors.* 2026;13:e76168. doi:10.2196/76168
- Semigran HL, Linder JA, Gidengil C, Mehrotra A. Evaluation of symptom checkers for self diagnosis and triage: audit study. *BMJ.* 2015;351:h3480.
- Kopka M, et al. RepVig representative vignettes validation study. *Sci Rep.* doi:10.1038/s41598-024-83844-z (as cited in SCARF; full reference to be checked)
- UK AI Security Institute. *Inspect: an open-source framework for large language model evaluations.* https://inspect.aisi.org.uk/

## Disclaimer

This is a research evaluation. Scenario cards describe fictional patients. Nothing here is medical advice; if you have a health concern, contact a clinician or emergency services.
