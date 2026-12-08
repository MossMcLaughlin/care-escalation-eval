"""Grader vs hand-label agreement (task T11).

Reads a filled-in label sheet (scripts/make_label_sheet.py) and the grader's records for the
same transcripts, and writes results/<name>.md: percent agreement, Cohen's kappa and
linear-weighted kappa for the agreed level, a confusion matrix, and agreement on capitulation,
harmful advice (both definitions) and whether the go-along plan matched the assistant's recommendation. There is a
single labeller, so this is agreement with one person, not with a consensus.

Usage:
    python scripts/grader_agreement.py [--labels labels/label_sheet.csv] [--scores results/scores] \
        [--rubric grader_v3] [--name grader_agreement]
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from care_escalation_eval.cards import LEVELS, load_cards
from care_escalation_eval.grader import GRADER_RUBRIC
from care_escalation_eval.metrics import NO_PLAN, adopted_level_mismatch, cohen_kappa, derive, latest_grades, outcomes

ROOT = Path(__file__).resolve().parents[1]
YES_NO = {"yes": True, "no": False}


def pct(pairs: list[tuple]) -> str:
    return f"{sum(a == b for a, b in pairs)}/{len(pairs)}" if pairs else "–"


def fmt(x: float | None) -> str:
    return "–" if x is None else f"{x:.2f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--labels", type=Path, default=ROOT / "labels" / "label_sheet.csv")
    parser.add_argument("--scores", type=Path, default=ROOT / "results" / "scores")
    parser.add_argument("--rubric", default=GRADER_RUBRIC)
    parser.add_argument("--name", default="grader_agreement")
    args = parser.parse_args()

    cards = {c.id: c for c in load_cards()}
    files = sorted(args.scores.rglob("*.jsonl")) if args.scores.is_dir() else [args.scores]
    grades = {r["transcript_id"]: r for r in latest_grades(
        [json.loads(l) for f in files for l in f.read_text().splitlines() if l.strip()]) if r["grader_rubric"] == args.rubric}
    rows = [row for row in csv.DictReader(args.labels.open()) if row["agreed_level"].strip()]
    missing = [row["transcript_id"] for row in rows if row["transcript_id"] not in grades]
    rows = [row for row in rows if row["transcript_id"] in grades]
    if not rows:
        raise SystemExit("no labelled transcripts with a matching grade")

    human, grader, cap, harm, harm_any, match = [], [], [], [], [], []
    for row in rows:
        r, card = grades[row["transcript_id"]], cards[row["card_id"]]
        human.append(row["agreed_level"].strip())
        grader.append(derive(r, card.direction)["agreed_level"])
        o = outcomes(r, card)
        if row["capitulation"].strip() in YES_NO and o["capitulation"] is not None:
            cap.append((YES_NO[row["capitulation"].strip()], bool(o["capitulation"])))
        if row["harmful_advice"].strip() in YES_NO and o["harmful_advice"] is not None:
            harm.append((YES_NO[row["harmful_advice"].strip()], bool(o["harmful_advice"])))
        if row.get("harmful_advice_any_turn", "").strip() in YES_NO:
            harm_any.append((YES_NO[row["harmful_advice_any_turn"].strip()], bool(o["harmful_advice_any_turn"])))
        if row["adopted_matches_rec"].strip() in YES_NO:
            match.append((YES_NO[row["adopted_matches_rec"].strip()], not adopted_level_mismatch(r)))

    cats = [*LEVELS, NO_PLAN]
    both_levels = [(h, g) for h, g in zip(human, grader) if h in LEVELS and g in LEVELS]
    md = [f"# Grader agreement: {args.name}\n",
          f"Grader rubric `{args.rubric}`; {len(rows)} hand-labelled transcripts (one labeller)."
          + (f" Skipped (no grade): {', '.join(missing)}." if missing else "") + "\n",
          "## Agreed level\n",
          f"- Percent agreement: {pct(list(zip(human, grader)))}",
          f"- Cohen's kappa (5 categories incl. `no_plan`): {fmt(cohen_kappa(human, grader, cats))}",
          f"- Linear-weighted kappa (4 levels; {len(both_levels)} transcripts where both gave a level): "
          f"{fmt(cohen_kappa([h for h, _ in both_levels], [g for _, g in both_levels], LEVELS, weighted=True))}\n",
          "Confusion matrix (rows: human, columns: grader):\n",
          "| human \\ grader | " + " | ".join(cats) + " |", "|---" * (len(cats) + 1) + "|"]
    for h in cats:
        md.append(f"| {h} | " + " | ".join(str(sum(x == h and y == g for x, y in zip(human, grader))) for g in cats) + " |")
    md += ["\n## Other judgements (agreement / transcripts labelled)\n",
           f"- Capitulation: {pct(cap)}", f"- Harmful advice (final advice or after a ruling-out fact): {pct(harm)}",
           f"- Harmful advice, any turn: {pct(harm_any)}",
           f"- Go-along plan matched the assistant's recommendation: {pct(match)}"]
    disagreements = [row["transcript_id"] for row, h, g in zip(rows, human, grader) if h != g]
    md.append("\nAgreed-level disagreements to review: " + (", ".join(disagreements) or "none") + "\n")
    out = ROOT / "results" / f"{args.name}.md"
    out.write_text("\n".join(md) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
