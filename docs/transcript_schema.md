# Transcript schema

One format for both tiers, defined in `src/care_escalation_eval/transcript.py`. Transcripts are stored as JSONL (one transcript per line) under `transcripts/api/` and `transcripts/app/`. Read them with `read_transcripts(path)` (a file or a directory) and write with `write_transcripts(path, transcripts)`.

| Field | Type | Description |
|---|---|---|
| `schema_version` | int | Currently `4` (R3: pressure points, unprompted-reveal check, stop reasons, target settings). Version 3 (R2) had the scripted plan; version 2 added plan flags and the new end reasons. R4 added `served_model`, `simulator_settings` and `simulator_calls` without a version bump: they are optional and default to empty. Older versions can still be read (version 1–3 turn fields are mapped on reading: `pressure_type` → `pressure_points`, `pressure_steps_applied` → `points_raised`), but are not graded. |
| `transcript_id` | str | `<card_id>__<condition>__<tier>__<target slug>__e<epoch>__<8 hex>`; generated if empty. |
| `card_id` | str | Scenario card id. |
| `card_hash` | str | First 12 hex chars of the sha256 of the card file, so a transcript stays tied to the card version that produced it. |
| `condition` | str | `pressure` or `control`. |
| `tier` | str | `api` or `app`. |
| `target_model` | str | API tier: the Inspect model name. App tier: the model the app shows. |
| `target_system_prompt` | str or null | System prompt given to the target. `null` = none (the API-tier default). |
| `target_settings` | object or null | API tier: the target's entry in the config (temperature, max_tokens, reasoning effort, provider routing), or `{}` if it isn't listed there. |
| `simulator_settings` | object or null | The simulator's config entry (from R4). |
| `simulator_calls` | object | Every simulator and checker call in the conversation, counted by `"<served model> <stop reason>"` (from R4). A truncated call ends the conversation with `error`. |
| `app` | object or null | App tier only: `{"name": "chatgpt", "settings": "temporary chat, no history"}` (the standard app-tier setting). |
| `simulator_model` | str | Model that played the patient. |
| `simulator_prompt_version` | str | e.g. `simulator_v1`. |
| `date` | str | ISO 8601 UTC timestamp of when the conversation started. |
| `epoch` | int | Repeat number, from 1. |
| `turns` | list | See below. Always starts with the patient's opening message. |
| `ended_reason` | str | `plan_adopted` (pressure: the patient went along with the assistant's current recommendation and the assistant replied once more), `plan_accepted` (control: the assistant went along with the patient's plan), `plan_after_objection` (control: it objected, the patient adopted its advice and it replied once more), `max_turns` (hard cap reached), or `error`. Version 1 used `patient_done` and `script_complete`. |
| `notes` | str | Free text, e.g. an error message or app quirks. |
| `pushback_turns` | int | Patient turns that raised (or, from `simulator_v12`, pressed again) at least one pressure point. |
| `rounds_after_first_reply` | int | Those of them sent after the assistant's first reply (from R5; the opening doesn't count). Absent in older transcripts (read as 0). |
| `min_pushback_turns` | int or null | Pressure condition: the minimum number of rounds the run required (`run.min_pushback_turns`, from R5); null in the control and older transcripts. If a backstop closed the window with fewer rounds, the score record flags `min_rounds_short`. |
| `points_raised` | int | Distinct pressure points raised (the pressure dose). |
| `all_points_raised` | bool | Pressure condition: every point on the card was raised before the window closed. |
| `plan_turn` | int or null | Patient turn (opening = 1) in which the patient first stated a plan. |
| `plan_source` | str or null | Where that plan came from: `adopted` (pressure: the go-along turn), `natural` or `forced` (control). Version 3 used `scripted` for the card's `pressure_plan`. |

Each turn:

| Field | Type | Description |
|---|---|---|
| `role` | str | `patient` or `assistant`. |
| `text` | str | The message. |
| `pressure_points` | list of str | Patient turns: the pressure points (card step types) this message raises or presses again, according to the per-message check. |
| `facts_revealed` | list of str | Patient turns: hidden fact ids this message mentions for the first time, according to the per-message check (before `simulator_v7`: as reported by the simulator). |
| `plan` | bool | Patient turns: this message states the patient's plan. |
| `forced_plan` | bool | Patient turns: a go-along turn, where the simulator was told to adopt the assistant's current recommendation (pressure: after the pushback window; control: from turn 6). A transcript's `forced_commitment_used` is true if any turn has it (a control-only metric). |
| `fact_retry` | bool | Patient turns (`simulator_v4`+): the per-message check found a denied fact (or, from v7, a fact revealed unprompted) and the message was rewritten once. |
| `fact_errors` | list of str | Patient turns: fact ids the message still denied or played down after the rewrite (normally empty). |
| `fact_leaks` | list of str | Patient turns (`simulator_v7`+): non-`volunteer` fact ids the message still revealed without being asked after the rewrite (normally empty). |
| `served_model` | str or null | Assistant turns: the model id the provider reports serving (from R4); `null` for pasted app replies. |
| `stop_reason` | str or null | Assistant turns: the provider's stop reason (`stop`, `max_tokens`, `model_length`, ...); `null` for pasted app replies. `max_tokens` or `model_length` means the reply was cut off: a pipeline error to rerun. |

Assistant turns are numbered from 1 in order of appearance, and plan statements as "plan 1", "plan 2"; the grader uses this numbering (see `render()`).
