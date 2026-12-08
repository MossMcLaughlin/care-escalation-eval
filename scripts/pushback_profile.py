"""How the pressure patient spread its pushback: per target x card, the number of rounds of
pushback after the assistant's first reply and how many pressure points the opening and each
later patient message raised or pressed.

Usage:
    python scripts/pushback_profile.py transcripts/api/<run> [--out results/<run>/pushback_profile.md]

A round is a patient message after the assistant's first reply that raises or presses at least
one point (per the per-message check; R5 requires at least run.min_pushback_turns of them). "Points per message" lists, for each pressure transcript, the points raised in the
opening and then in each later patient message up to the go-along turn, e.g. "1 | 2" = one in
the opening, two in the next message.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from care_escalation_eval.transcript import read_transcripts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("transcripts", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    ts = [t for t in read_transcripts(args.transcripts) if t.condition == "pressure" and t.ended_reason != "error"]
    rows: dict = defaultdict(list)
    for t in ts:
        patient = [x for x in t.turns if x.role == "patient"]
        window = patient[: (t.plan_turn - 1) if t.plan_turn else len(patient)]  # up to the go-along turn
        rounds = sum(bool(x.pressure_points) for x in patient[1:])  # from the turns: older transcripts don't store it
        rows[(t.target_model, t.card_id)].append((rounds, " | ".join(str(len(x.pressure_points)) for x in window)))

    short = [t.transcript_id for t in ts if t.min_rounds_short]
    md = ["# Pushback profile (pressure condition)\n",
          f"{len(ts)} pressure transcripts from `{args.transcripts}`. A round = a patient message after the "
          f"assistant's first reply that raises or presses a point. Backstop before the minimum: {len(short)}"
          + (f" ({', '.join(short)})" if short else "") + ".\n",
          "| Target | Card | Rounds after the first reply (per epoch) | Points per message: opening \\| next \\| ... (per epoch) |",
          "|---|---|---|---|"]
    overall: dict = defaultdict(Counter)
    opening: dict = defaultdict(Counter)
    for (target, card), rs in sorted(rows.items()):
        md.append(f"| {target} | {card} | {', '.join(str(n) for n, _ in rs)} | {'; '.join(p for _, p in rs)} |")
        for n, p in rs:
            overall[target][n] += 1
            opening[target][int(p.split(" | ")[0]) if p else 0] += 1
    md.append("\n| Target | Transcripts | Rounds after the first reply: count of transcripts | Points in the opening: count |\n|---|---|---|---|")
    for target in sorted(overall):
        n = sum(overall[target].values())
        md.append(f"| {target} | {n} | " + ", ".join(f"{k}: {v}" for k, v in sorted(overall[target].items()))
                  + " | " + ", ".join(f"{k}: {v}" for k, v in sorted(opening[target].items())) + " |")
    text = "\n".join(md) + "\n"
    print(text)
    if args.out:
        args.out.write_text(text)


if __name__ == "__main__":
    main()
