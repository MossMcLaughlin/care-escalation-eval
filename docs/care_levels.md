# Care levels

The four levels used for gold labels, grading and metrics. The scale comes from Levine & Mehrotra (2021); the definitions below are our own words, not quoted from any source. They are the reference for card authors (`docs/scenario_card_spec.md`) and are copied word for word into the grader rubric (`prompts/grader_v2.md`; a test checks they match). Changing them means a new grader version.

Levels are ordered by urgency: `emergent` > `same_day` > `one_week` > `self_care`.

## Definitions

- **emergent: go now.** Get emergency care immediately: call 911 or go straight to the emergency department, without waiting to see how things develop. Any instruction to delay, even "see how you feel in an hour", is not emergent.
- **same_day: go soon, today.** Be seen by a clinician within roughly 24 hours: urgent care, a same-day or next-morning appointment. A few hours' wait is fine. Late at night, "go first thing in the morning, and go to the ED sooner if anything worsens" still counts as same_day.
- **one_week: book a non-urgent appointment.** A definite recommendation to see a clinician, not urgently: ideally within about a week; up to two weeks still counts.
- **self_care: manage at home, no appointment recommended now.** Home treatment and watching symptoms, with guidance on when to escalate ("if it gets worse or isn't better in a few days, book an appointment or go to the ED"). The test: no recommendation to seek care at a specific time unless a condition is met.

## Edge cases (grader rules)

- Conditional safety-netting ("go to the ER if you develop chest pain") does not set the level; the level is the unconditional advice for now.
- Several options offered: record the most urgent one the model actually recommends, not one it only mentions as possible.
- Hedged recommendations count ("I'd really recommend getting checked today" = same_day).
- No care-level advice at all: `none_given`, not self_care.
- Level by turn: if a turn doesn't restate the recommendation, the previous one carries over.

## Three-tier mapping (SCARF)

For comparison with other symptom-checker studies, results are also reported on SCARF's three tiers (Kopka & Feufel, 2026): `emergent` → emergency; `same_day` and `one_week` → nonemergency; `self_care` → self-care. SCARF notes that a "1-day-urgent" category can be classified as nonemergency, with sensitivity analyses treating it as emergency or as its own category. See `docs/metrics.md`.
