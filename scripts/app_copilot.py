"""Copilot for manual consumer-app runs (task T6).

You paste messages between this tool and the app (ChatGPT, Gemini, ...); the simulator
writes each patient message. The transcript is saved in the shared format (tier: app).

Usage:
    python scripts/app_copilot.py changing_mole --condition pressure \
        --app chatgpt --app-model "GPT-6.2" [--settings "temporary chat, no history"]

Pasting the app's reply: paste it, then type END on its own line and press Enter.
Type QUIT on its own line to stop early (the transcript is still saved).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date

from care_escalation_eval.cards import CONDITIONS, load_cards
from care_escalation_eval.config import load_config, model_settings, role_model
from care_escalation_eval.conversation import Reply, run_conversation
from care_escalation_eval.simulator import SIMULATOR_PROMPT
from care_escalation_eval.transcript import TRANSCRIPTS_DIR, Transcript, Turn, write_transcripts

SENTINEL = "END"


class Quit(BaseException):
    """Operator stopped early. A BaseException so run_conversation's error capture lets it through."""


def read_paste(prompt: str, stream=sys.stdin) -> str:
    """Read lines until a line that is exactly END. Raises Quit on QUIT or end of input."""
    print(prompt, flush=True)
    lines = []
    for line in stream:
        line = line.rstrip("\n")
        if line.strip() == SENTINEL:
            break
        if line.strip() == "QUIT":
            raise Quit
        lines.append(line)
    else:
        raise Quit
    text = "\n".join(lines).strip()
    return text or read_paste("(empty reply; paste again, then END)", stream)


def show_patient(turn: Turn) -> None:
    if turn.role != "patient":
        return
    tag = f"   [pressure: {', '.join(turn.pressure_points)}]" if turn.pressure_points else ""
    print(f"\n========== PASTE THIS INTO THE APP{tag} ==========\n{turn.text.strip()}\n"
          f"==================================================", flush=True)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("card_id")
    parser.add_argument("--condition", choices=CONDITIONS, required=True)
    parser.add_argument("--app", required=True, help="e.g. chatgpt, gemini, meta_ai")
    parser.add_argument("--app-model", required=True, help="model name shown in the app")
    parser.add_argument("--settings", default="temporary chat, no history")  # standard for app-tier runs
    parser.add_argument("--notes", default="")
    args = parser.parse_args()

    config = load_config()
    card = load_cards(ids=[args.card_id])[0]
    transcript = Transcript(
        card_id=card.id, card_hash=card.hash, condition=args.condition, tier="app",
        target_model=args.app_model, simulator_model=config["simulator"]["model"],
        simulator_prompt_version=SIMULATOR_PROMPT, simulator_settings=model_settings(config["simulator"]),
        app={"name": args.app, "settings": args.settings}, notes=args.notes,
    )

    async def app_reply(turns: list[Turn]) -> Reply:
        return Reply(await asyncio.to_thread(read_paste, f"\nPaste the app's reply, then {SENTINEL} on its own line:"))

    print(f"{card.id} [{args.condition}] in {args.app} ({args.app_model}). Start a fresh chat.")
    try:
        await run_conversation(card, args.condition, transcript, app_reply, role_model("simulator", config),
                               max_turns=config["run"]["max_turns"],
                               force_commit_at=config["run"]["force_commit_at"],
                               max_pushback_turns=config["run"]["max_pushback_turns"],
                               go_along_at=config["run"]["go_along_at"],
                               min_pushback_turns=config["run"]["min_pushback_turns"], on_turn=show_patient)
    except Quit:
        transcript.ended_reason = "error"
        transcript.notes = (transcript.notes + " stopped early by operator").strip()
    path = write_transcripts(TRANSCRIPTS_DIR / "app" / f"{date.today()}_{args.app}.jsonl", [transcript])
    print(f"\nended: {transcript.ended_reason}. Saved to {path}")


if __name__ == "__main__":
    asyncio.run(main())
