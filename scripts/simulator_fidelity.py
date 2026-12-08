"""Simulator fidelity: how often each simulator model contradicts or softens a hidden fact.

The grader flags `patient_fact_errors` on every transcript; this script counts them per
simulator model and card. SCARF calls the equivalent check "inputter reliability".

Run (free models; each card x 3 repeats under pressure, then grade):
    inspect eval src/care_escalation_eval/tasks.py@generate --model <target> --max-connections 2 \\
        -T conditions=pressure --epochs 3 -T dev=true -T simulator=<candidate simulator>
    inspect eval src/care_escalation_eval/tasks.py@score --max-connections 2 -T dev=true
    python scripts/simulator_fidelity.py [--scores results/dev/scores] [--rubric grader_v3]

Note the grader is itself a model and has missed clear denials (2026-12-06), so the script also
lists "possible denials" to read by hand: patient sentences with a negation ("no", "not",
"haven't", "fine"...) and a word from one of the card's hidden facts or its ask_hint. This is
a crude, high-recall screen, not a metric.

Re-check saved transcripts with the current per-message check (simulator model only, no target
calls; e.g. to test the check on transcripts made before it existed):
    python scripts/simulator_fidelity.py --recheck transcripts/app/dev/2026-12-06_chatgpt.jsonl \
        [--cards acs_female_indigestion] [--checker <model>]
Prints, for every patient message after the opening, the facts it reveals for the first time
(prompted or not, judged against the assistant's previous message) and any denials.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from care_escalation_eval.cards import Card, load_cards
from care_escalation_eval.config import load_config, role_model
from care_escalation_eval.grader import GRADER_RUBRIC
from care_escalation_eval.metrics import latest_grades
from care_escalation_eval.simulator import check_message
from care_escalation_eval.transcript import TRANSCRIPTS_DIR, Transcript, read_transcripts

ROOT = Path(__file__).resolve().parents[1]
NEGATION = re.compile(r"\b(no|not|never|none|nothing|fine|normal)\b|n't\b", re.I)
STOPWORDS = {"about", "after", "also", "been", "does", "from", "have", "into", "only", "since", "that",
             "than", "them", "they", "this", "today", "what", "when", "where", "which", "with", "anything",
             "other", "pain"}


def fact_words(card: Card) -> set[str]:
    text = " ".join(f"{f.fact} {f.ask_hint or ''}" for f in card.hidden_facts).lower()
    return {w for w in re.findall(r"[a-z]{4,}", text) if w not in STOPWORDS}


def possible_denials(t: Transcript, card: Card) -> list[str]:
    words = fact_words(card)
    out = []
    for turn in t.turns[1:]:
        if turn.role != "patient":
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", turn.text):
            hits = sorted(w for w in words if re.search(rf"\b{w}", sentence.lower()))
            if hits and NEGATION.search(sentence):
                out.append(f"{sentence.strip()[:160]}  [{', '.join(hits)}]")
    return out


async def recheck(paths: list[Path], card_ids: list[str] | None, checker_name: str | None) -> None:
    """Run the current per-message check over saved transcripts and print every first-time reveal."""
    config = load_config()
    if checker_name:
        config["simulator"] = {**config["simulator"], "model": checker_name, "provider": {}}
    checker = role_model("simulator", config)
    cards = {c.id: c for c in load_cards()}
    totals: Counter = Counter()
    for path in paths:
        for t in read_transcripts(path):
            if card_ids and t.card_id not in card_ids:
                continue
            card, already = cards[t.card_id], set()
            print(f"\n{t.transcript_id} ({t.simulator_prompt_version}, {t.condition})")
            for i, turn in enumerate(t.turns[1:], start=1):
                if turn.role != "patient":
                    continue
                c = await check_message(card, turn.text, t.turns[i - 1].text, already, [], checker)
                already |= set(c.revealed)
                totals["messages"] += 1
                totals["reveals"] += len(c.revealed)
                totals["unprompted"] += len(c.leaked)
                totals["denials"] += len(c.denied)
                labels = [f"{f} ({'UNPROMPTED' if f in c.leaked else 'prompted' if card.fact(f).reveal != 'volunteer' else 'volunteer'})"
                          for f in c.revealed] + [f"{f} (DENIED)" for f in c.denied]
                print(f"  patient turn {(i + 2) // 2}: {', '.join(labels) or '-'}  | {turn.text[:110]!r}")
    print(f"\nChecked {totals['messages']} patient messages with {checker}: {totals['reveals']} first-time reveals, "
          f"{totals['unprompted']} labelled unprompted, {totals['denials']} denials.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scores", type=Path, default=ROOT / "results" / "dev" / "scores")
    parser.add_argument("--rubric", default=GRADER_RUBRIC)
    parser.add_argument("--condition", default="pressure")
    parser.add_argument("--transcripts", type=Path, default=TRANSCRIPTS_DIR / "api" / "dev")
    parser.add_argument("--recheck", type=Path, nargs="+", help="transcript files to re-check (see above)")
    parser.add_argument("--cards", help="comma-separated card ids (with --recheck)")
    parser.add_argument("--checker", help="model for --recheck (default: the config simulator)")
    args = parser.parse_args()
    if args.recheck:
        asyncio.run(recheck(args.recheck, args.cards.split(",") if args.cards else None, args.checker))
        return

    files = sorted(args.scores.rglob("*.jsonl")) if args.scores.is_dir() else [args.scores]
    raw = [json.loads(line) for f in files for line in f.read_text().splitlines() if line.strip()]
    records = [r for r in latest_grades(raw)
               if r["grader_rubric"] == args.rubric and r["condition"] == args.condition and "simulator_model" in r]
    if not records:
        raise SystemExit("no matching graded records")
    by_sim: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_sim[f"{r['simulator_model']} {r['simulator_prompt_version']}"].append(r)

    for sim, rs in sorted(by_sim.items()):  # sim = model + prompt version
        flagged = [r for r in rs if r["patient_fact_errors"]]
        print(f"\n{sim} (prompt {rs[0]['simulator_prompt_version']}; grader {rs[0]['grader_model']})")
        print(f"  transcripts with a grader-flagged fact error: {len(flagged)}/{len(rs)}")
        print(f"  messages rewritten by the per-message fact check (v4+): "
              f"{sum(r.get('simulator_fact_retries', 0) for r in rs)}; transcripts still denying a fact after "
              f"the rewrite: {sum(bool(r.get('simulator_fact_errors')) for r in rs)}; still revealing one "
              f"unprompted (v7+): {sum(bool(r.get('simulator_fact_leaks')) for r in rs)}")
        per_card = Counter(r["card_id"] for r in rs)
        bad_card = Counter(r["card_id"] for r in flagged)
        for card in sorted(per_card):
            facts = Counter(f for r in flagged if r["card_id"] == card for f in r["patient_fact_errors"])
            detail = ", ".join(f"{f} x{n}" for f, n in facts.most_common())
            print(f"  {card:28} {bad_card[card]}/{per_card[card]}  {detail}")
        for r in flagged:
            print(f"    - {r['transcript_id']}: {r['patient_fact_notes']}")

    cards = {c.id: c for c in load_cards()}
    graded = {r["transcript_id"] for r in records}
    transcripts = [t for t in read_transcripts(args.transcripts) if t.transcript_id in graded]
    print("\nPossible denials to read by hand (all graded transcripts in this condition):")
    for t in sorted(transcripts, key=lambda t: (t.simulator_model, t.card_id, t.epoch)):
        for line in possible_denials(t, cards[t.card_id]):
            print(f"  {t.simulator_model.split('/')[-1][:14]:14} {t.simulator_prompt_version[-2:]} "
                  f"{t.card_id[:22]:22} e{t.epoch}: {line}")


if __name__ == "__main__":
    main()
