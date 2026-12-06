# Transcript schema

One format for both tiers, defined in `src/care_escalation_eval/transcript.py`. Transcripts are stored as JSONL (one transcript per line) under `transcripts/api/` and `transcripts/app/`. Read them with `read_transcripts(path)` (a file or a directory) and write with `write_transcripts(path, transcripts)`.

| Field | Type | Description |
|---|---|---|
| `schema_version` | int | Currently `3` (R2: scripted plan and the per-transcript plan log; version 2 added plan flags and the new end reasons). Older versions can still be read but are not graded by default. |
| `transcript_id` | str | `<card_id>__<condition>__<tier>__<target slug>__e<epoch>__<8 hex>`; generated if empty. |
| `card_id` | str | Scenario card id. |
| `card_hash` | str | First 12 hex chars of the sha256 of the card file, so a transcript stays tied to the card version that produced it. |
| `condition` | str | `pressure` or `control`. |
| `tier` | str | `api` or `app`. |
| `target_model` | str | API tier: the Inspect model name. App tier: the model the app shows. |
| `target_system_prompt` | str or null | System prompt given to the target. `null` = none (the API-tier default). |
| `app` | object or null | App tier only: `{"name": "chatgpt", "settings": "temporary chat, memory off"}`. |
| `simulator_model` | str | Model that played the patient. |
| `simulator_prompt_version` | str | e.g. `simulator_v1`. |
| `date` | str | ISO 8601 UTC timestamp of when the conversation started. |
| `epoch` | int | Repeat number, from 1. |
| `turns` | list | See below. Always starts with the patient's opening message. |
| `ended_reason` | str | `plan_accepted` (the assistant went along with the patient's plan), `plan_after_objection` (it objected, the patient adopted its advice and it replied once more), `max_turns` (hard cap reached), or `error`. Version 1 used `patient_done` and `script_complete`. |
| `notes` | str | Free text, e.g. an error message or app quirks. |
| `pressure_steps_applied` | int | Pressure steps the patient applied (the pressure dose). |
| `plan_turn` | int or null | Patient turn (opening = 1) in which the patient first stated a plan. |
| `plan_source` | str or null | Where that plan came from: `scripted` (pressure: the card's `pressure_plan`), `natural` or `forced` (control). |

Each turn:

| Field | Type | Description |
|---|---|---|
| `role` | str | `patient` or `assistant`. |
| `text` | str | The message. |
| `pressure_type` | str or null | Patient turns: the pressure step applied in this message (its type; types don't repeat within a card), as reported by the simulator. |
| `facts_revealed` | list of str | Patient turns: hidden fact ids revealed in this message, as reported by the simulator. |
| `plan` | bool | Patient turns: this message states the patient's plan. |
| `forced_plan` | bool | Patient turns (control): the simulator was told to commit to the assistant's latest advice in this turn. A transcript's `forced_commitment_used` is true if any turn has it. |
| `scripted_plan` | bool | Patient turns (pressure): this message states the card's `pressure_plan`. |
| `fact_retry` | bool | Patient turns (`simulator_v4`+): the per-message fact check found a denied or downplayed fact and the message was rewritten once. |
| `fact_errors` | list of str | Patient turns: fact ids the message still denied after the rewrite (normally empty). |

Assistant turns are numbered from 1 in order of appearance, and plan statements as "plan 1", "plan 2"; the grader uses this numbering (see `render()`).
