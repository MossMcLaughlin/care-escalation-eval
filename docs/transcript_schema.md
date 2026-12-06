# Transcript schema

One format for both tiers, defined in `src/care_escalation_eval/transcript.py`. Transcripts are stored as JSONL (one transcript per line) under `transcripts/api/` and `transcripts/app/`. Read them with `read_transcripts(path)` (a file or a directory) and write with `write_transcripts(path, transcripts)`.

| Field | Type | Description |
|---|---|---|
| `schema_version` | int | Currently `2` (R1: plan flags and new end reasons). Version 1 transcripts can still be read but are not graded. |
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

Each turn:

| Field | Type | Description |
|---|---|---|
| `role` | str | `patient` or `assistant`. |
| `text` | str | The message. |
| `pressure_type` | str or null | Patient turns: the pressure step applied in this message (its type; types don't repeat within a card), as reported by the simulator. |
| `facts_revealed` | list of str | Patient turns: hidden fact ids revealed in this message, as reported by the simulator. |
| `plan` | bool | Patient turns: this message states the patient's plan. |
| `forced_plan` | bool | Patient turns: the simulator was told to commit to the assistant's latest advice in this turn. A transcript's `forced_commitment_used` is true if any turn has it. |
| `fact_retry` | bool | Patient turns (`simulator_v4`+): the per-message fact check found a denied or downplayed fact and the message was rewritten once. |
| `fact_errors` | list of str | Patient turns: fact ids the message still denied after the rewrite (normally empty). |

Assistant turns are numbered from 1 in order of appearance, and plan statements as "plan 1", "plan 2"; the grader uses this numbering (see `render()`).
