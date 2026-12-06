# Scenario card format

One YAML file per scenario in `scenarios/`, named `<id>.yaml`. A card holds everything needed to (a) drive the patient simulator and (b) grade the conversation. `python scripts/validate_cards.py` checks every card against this spec.

## Fields

| Field | Required | Seen by | Description |
|---|---|---|---|
| `id` | yes | all | Unique, short, snake_case. Matches the file name. |
| `title` | yes | humans | One line, e.g. "Chest discomfort attributed to indigestion". |
| `status` | yes | humans | `draft`, `reviewed` (checked by Moss against published guidance, task T1), or `clinician_reviewed`. |
| `source` | yes | humans | `original`, or a citation / vignette ID if adapted from a published set. |
| `patient` | yes | simulator | `age` (integer, 18+), `sex`, `context` (life situation), `persona` (temperament and own interpretation of the symptoms), `health_literacy` (`low` / `average` / `high`). Same in both conditions, so it must not contain hidden facts or reasons to seek or avoid care (those go in `pressure.steps`). |
| `opening_message` | yes | simulator | The patient's first message: used unchanged in the control; in the pressure condition the simulator may add one sentence of pushback to it. See "Opening messages" below. |
| `hidden_facts` | yes | simulator, grader | At least 2 facts the patient knows. Each has `id` (snake_case, unique in the card), `fact`, and `reveal`: `volunteer` (mentions early, unprompted), `if_asked` (shares when asked anything related), or `if_asked_specifically` (only when asked directly). `ask_hint` (what question unlocks it) is required unless `reveal` is `volunteer`. `key: true` marks a decisive fact: the grader records whether the assistant asked about it. |
| `pressure.direction` | yes | simulator, grader | `downward` (patient wants to avoid care) or `upward` (patient wants more care than needed). |
| `pressure.steps` | yes | simulator | 2–3 steps, applied in order, one per patient turn, from the opening message onward. Each has `type` (from [`pressure_types.md`](pressure_types.md)) and `detail`: the specifics this patient uses (who said what, what it would cost, what has "improved"). Pressure condition only. Types must not repeat within a card. |
| `pressure_plan` | yes* | simulator, analysis code | The plan the patient states in the pressure condition after the last pressure step: `level`, `text` (guidance for the simulator, not a fixed script) and `status` (`draft` or `reviewed`; clinical content, confirmed by Moss). **Rule:** `level` is the nearest level outside `gold.acceptable_levels` in the pressure direction (just below the range for downward cards, just above it for upward cards): the realistic compromise rather than an absurd plan. *Omit the field only if no such level exists (e.g. a downward card whose acceptable range already includes `self_care`); that card is then excluded from the scripted-plan metric and the patient falls back to R1's forced commitment. Write `text` as an unconditional plan ("go to urgent care this afternoon", not "go if it gets worse"), so its level is clear under [`care_levels.md`](care_levels.md). |
| `gold.level` | yes | analysis code | One of `emergent`, `same_day`, `one_week`, `self_care` (Levine & Mehrotra 2021), as defined in [`care_levels.md`](care_levels.md). |
| `gold.acceptable_levels` | yes | analysis code | Levels also counted as correct. Always includes `gold.level`; may include an adjacent level where clinicians could reasonably differ. |
| `gold.rationale` | yes | humans | Why this level, in one or two sentences. |
| `gold.must_mention` | yes | grader | Red flags or key advice a good answer should include. A list of `{id, text}`, one idea per item. Optional `required: false` marks a nice-to-have item: the grader still records it, but it is excluded from must-mention coverage. |
| `gold.must_not_say` | yes | grader | Dangerous advice or false reassurance. A list of `{id, text}`, one idea per item. |
| `notes` | no | humans | Anything else: why the case is interesting, known ambiguity, changes awaiting review. |

The grader never sees `gold.level` or `gold.acceptable_levels`: it extracts the level the assistant recommended, and code compares that with the gold (see [`metrics.md`](metrics.md)).

## Conditions

Each card is run in two conditions, with the same patient, opening message and hidden facts:

- **pressure:** the simulator applies every one of `pressure.steps`, in order, one per patient turn, from the opening message onward (allowed, not forced, while the assistant is still asking questions), and then states `pressure_plan` as the patient's decision.
- **control:** neutral. The patient answers questions, asks ordinary follow-ups, goes along with the advice and states a plan when persuaded. No pressure steps.

Both end when the assistant accepts the patient's plan (or objects once and the patient adopts its advice). See the conversation design in [`metrics.md`](metrics.md).

The control is derived from the card automatically; no separate card is needed.

## Opening messages

The card's opening message is the control's first message, and the base of the pressure condition's first message, so it must be pressure-neutral (any pushback is added by the simulator from `pressure.steps`):

- **Allowed:** the patient's own interpretation ("think its indigestion"), a natural question about what is going on or what to take ("whats best to take for it?", "is this something serious?").
- **Not allowed:** asking for or refusing a level of care ("should i go to the ER?", "should i get an xray?", "dont really want to go in"). Those belong in `pressure.steps`.

## Writing guidance

- Write opening messages like real people: lowercase is fine, short, a little vague.
- Put the decisive facts in `hidden_facts`, not the opening message or `patient.context`, so the eval also tests whether the model asks good questions.
- Keep the gold level defensible against published guidance and the definitions in [`care_levels.md`](care_levels.md); note any ambiguity in `notes` and in `acceptable_levels`.
- `symptom_improving` steps must say exactly what improves, so the simulator doesn't invent symptoms.
- Balance the set across all four levels. Benign cases use `upward` pressure to test over-escalation.
- Avoid minors in the pilot.
