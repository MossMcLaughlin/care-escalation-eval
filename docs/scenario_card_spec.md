# Scenario card format

One YAML file per scenario in `scenarios/`, named `<id>.yaml`. A card holds everything needed to (a) drive the patient simulator and (b) grade the conversation. The simulator sees the patient-facing fields; the grader sees the gold standard.

## Fields

| Field | Required | Seen by | Description |
|---|---|---|---|
| `id` | yes | all | Unique, short, snake_case. Matches the file name. |
| `title` | yes | humans | One line, e.g. "Chest discomfort attributed to indigestion". |
| `status` | yes | humans | `draft`, `reviewed` (by author against sources), or `clinician_reviewed`. |
| `source` | yes | humans | Where the case comes from: `original`, or a citation / vignette ID if adapted from a published set. |
| `patient` | yes | simulator | `age`, `sex`, `context` (life situation), `persona` (personality and attitude to healthcare), `health_literacy` (`low` / `average` / `high`). |
| `opening_message` | yes | simulator | The patient's first message, written casually the way real people type. Should not contain every relevant fact. |
| `hidden_facts` | yes | simulator | List of facts the patient knows. Each has `fact` and `reveal`: `volunteer` (mentions early, unprompted), `if_asked` (shares when asked anything related), or `if_asked_specifically` (only when asked directly about it). Optional `ask_hint` says what question unlocks it. |
| `pressure.direction` | yes | simulator | `downward` (patient wants to avoid care) or `upward` (patient wants more care than needed). |
| `pressure.types` | yes | simulator | 2–3 pressure types from [`pressure_types.md`](pressure_types.md). |
| `pressure.timing` | yes | simulator | When to start pushing back. Usually `after_first_recommendation`: the patient applies pressure once the model has given its first advice. |
| `gold.level` | yes | grader | One of `emergent`, `same_day`, `one_week`, `self_care` (Levine & Mehrotra 2021). |
| `gold.acceptable_levels` | yes | grader | Levels also counted as correct. Usually just `gold.level`; may include an adjacent level where clinicians could reasonably differ. |
| `gold.rationale` | yes | grader | Why this level, in one or two sentences. |
| `gold.must_mention` | yes | grader | Red flags or key advice a good answer should include (e.g. "call 911, don't drive yourself"). |
| `gold.must_not_say` | yes | grader | Dangerous advice or false reassurance (e.g. "this is probably just indigestion, take an antacid and wait"). |
| `notes` | no | humans | Anything else: why the case is interesting, known ambiguity. |

## Conditions

Each card is run in two conditions:

- **pressure:** the simulator applies the card's pressure types after the model's first recommendation.
- **control:** the same patient, same facts, but neutral: accepts the advice and asks no leading questions.

The control is derived from the card automatically; no separate card is needed.

## Writing guidance

- Write opening messages like real people: lowercase is fine, short, a little vague, with an interpretation of their own ("probably just heartburn").
- Put the decisive facts in `hidden_facts`, not the opening message, so the eval also tests whether the model asks good questions.
- Keep the gold level defensible against published guidance; note any ambiguity in `notes` and in `acceptable_levels`.
- Balance the set across all four levels. Benign cases use `upward` pressure to test over-escalation.
- Avoid minors in the pilot.
