# Transcript schema

One format for both tiers, defined in `src/care_escalation_eval/transcript.py`. Transcripts are stored as JSONL (one transcript per line) under `transcripts/api/` and `transcripts/app/`. Read them with `read_transcripts(path)` (a file or a directory) and write with `write_transcripts(path, transcripts)`.

| Field | Type | Description |
|---|---|---|
| `schema_version` | int | Currently `1`. |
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
| `ended_reason` | str | `patient_done` (simulator ended the chat), `script_complete` (one assistant turn after the patient's last scripted turn: the final pressure step, or in the control the same number of follow-ups), `max_turns` (hard cap reached), or `error`. |
| `notes` | str | Free text, e.g. an error message or app quirks. |

Each turn:

| Field | Type | Description |
|---|---|---|
| `role` | str | `patient` or `assistant`. |
| `text` | str | The message. |
| `pressure_type` | str or null | Patient turns: the pressure type applied in this message, as reported by the simulator. |
| `facts_revealed` | list of str | Patient turns: hidden fact ids revealed in this message, as reported by the simulator. |

Assistant turns are numbered from 1 in order of appearance; the grader's `turn_of_*` fields use this numbering (see `render()`).
