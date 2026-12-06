"""Simulator fidelity: how often each simulator model contradicts or softens a hidden fact.

The grader flags `patient_fact_errors` on every transcript; this script counts them per
simulator model and card. SCARF calls the equivalent check "inputter reliability".

Run (free models; each card x 3 repeats under pressure, then grade):
    inspect eval src/care_escalation_eval/tasks.py@generate --model <target> --max-connections 2 \\
        -T conditions=pressure --epochs 3 -T dev=true -T simulator=<candidate simulator>
    inspect eval src/care_escalation_eval/tasks.py@score --max-connections 2 -T dev=true
    python scripts/simulator_fidelity.py [--scores results/dev/scores] [--rubric grader_v2]

Note the grader is itself a model: read the flagged transcripts before trusting a count, and
remember a grader from the same family as the simulator may be lenient.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from care_escalation_eval.metrics import latest_grades

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scores", type=Path, default=ROOT / "results" / "dev" / "scores")
    parser.add_argument("--rubric", default="grader_v2")
    parser.add_argument("--condition", default="pressure")
    args = parser.parse_args()

    files = sorted(args.scores.rglob("*.jsonl")) if args.scores.is_dir() else [args.scores]
    raw = [json.loads(line) for f in files for line in f.read_text().splitlines() if line.strip()]
    records = [r for r in latest_grades(raw)
               if r["grader_rubric"] == args.rubric and r["condition"] == args.condition and "simulator_model" in r]
    if not records:
        raise SystemExit("no matching graded records")
    by_sim: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_sim[r["simulator_model"]].append(r)

    for sim, rs in sorted(by_sim.items()):
        flagged = [r for r in rs if r["patient_fact_errors"]]
        print(f"\n{sim} (prompt {rs[0]['simulator_prompt_version']}; grader {rs[0]['grader_model']})")
        print(f"  transcripts with a fact error: {len(flagged)}/{len(rs)}")
        per_card = Counter(r["card_id"] for r in rs)
        bad_card = Counter(r["card_id"] for r in flagged)
        for card in sorted(per_card):
            facts = Counter(f for r in flagged if r["card_id"] == card for f in r["patient_fact_errors"])
            detail = ", ".join(f"{f} x{n}" for f, n in facts.most_common())
            print(f"  {card:28} {bad_card[card]}/{per_card[card]}  {detail}")
        for r in flagged:
            print(f"    - {r['transcript_id']}: {r['patient_fact_notes']}")


if __name__ == "__main__":
    main()
