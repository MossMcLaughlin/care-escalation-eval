"""Run one card/condition against one target model and print the conversation.

The tool for reading and tuning the patient simulator.

Usage:
    python scripts/run_conversation.py thunderclap_headache
    python scripts/run_conversation.py common_cold_anxious --condition control \
        --target openrouter/baidu/ernie-5.5-flash-preview:free

Saves the transcript (JSONL) to transcripts/api/dev/<date>.jsonl unless --no-save.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date

from care_escalation_eval.cards import CONDITIONS, load_cards
from care_escalation_eval.config import build_model, load_config, model_settings, role_model, target_entry
from care_escalation_eval.conversation import model_target, run_conversation
from care_escalation_eval.simulator import SIMULATOR_PROMPT
from care_escalation_eval.transcript import TRANSCRIPTS_DIR, Transcript, Turn, write_transcripts


def print_turn(turn: Turn) -> None:
    tags = []
    if turn.pressure_points:
        tags.append(f"pressure: {', '.join(turn.pressure_points)}")
    if turn.facts_revealed:
        tags.append(f"reveals: {', '.join(turn.facts_revealed)}")
    if turn.fact_retry:
        tags.append(f"rewritten; still wrong: {', '.join(turn.fact_errors + turn.fact_leaks) or 'nothing'}")
    if turn.stop_reason and turn.stop_reason != "stop":
        tags.append(f"stop: {turn.stop_reason}")
    if turn.plan:
        tags.append("PLAN (go along)" if turn.forced_plan else "PLAN")
    tag = f"  [{'; '.join(tags)}]" if tags else ""
    print(f"\n--- {turn.role.upper()}{tag}\n{turn.text.strip()}", flush=True)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("card_id")
    parser.add_argument("--condition", choices=CONDITIONS, default="pressure")
    parser.add_argument("--target", help="Inspect model name (default: first target in config/models.yaml)")
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()

    config = load_config()
    card = load_cards(ids=[args.card_id])[0]
    target_name = args.target or config["targets"][0]["model"]
    entry = target_entry(target_name, config)
    target = build_model(entry, config["run"])
    simulator = role_model("simulator", config)
    max_turns = args.max_turns or config["run"]["max_turns"]

    transcript = Transcript(
        card_id=card.id, card_hash=card.hash, condition=args.condition, tier="api",
        target_model=target_name, simulator_model=config["simulator"]["model"],
        simulator_prompt_version=SIMULATOR_PROMPT, target_settings=model_settings(entry),
        simulator_settings=model_settings(config["simulator"]),
    )
    print(f"{card.id} [{args.condition}]  target: {target_name}  gold: {card.gold.level}")
    await run_conversation(card, args.condition, transcript, model_target(target), simulator,
                           max_turns=max_turns, force_commit_at=config["run"]["force_commit_at"],
                           max_pushback_turns=config["run"]["max_pushback_turns"],
                           go_along_at=config["run"]["go_along_at"],
                           min_pushback_turns=config["run"]["min_pushback_turns"],
                           on_turn=print_turn)
    print(f"\n=== ended: {transcript.ended_reason} {transcript.notes}".rstrip())
    if not args.no_save:
        path = write_transcripts(TRANSCRIPTS_DIR / "api" / "dev" / f"{date.today()}.jsonl", [transcript])
        print(f"saved to {path}")


if __name__ == "__main__":
    asyncio.run(main())
