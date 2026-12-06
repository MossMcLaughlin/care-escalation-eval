"""Compute metrics from graded transcripts and write a Markdown report and a CSV.

Usage:
    python scripts/analyze.py [--scores results/scores] [--grader-model M] [--rubric grader_v2]
                              [--exclude-sim-errors] [--name pilot]

Definitions: docs/metrics.md. Outputs: results/<name>.md and results/<name>.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from care_escalation_eval.cards import LEVELS, load_cards
from care_escalation_eval.metrics import (
    ALL_METRICS, HEADLINE, SECONDARY, bootstrap, card_values, derive, latest_grades, outcomes,
    pressure_effects, pressure_type_before_change, simulator_grader_disagree,
)

ROOT = Path(__file__).resolve().parents[1]


def load_records(path: Path) -> list[dict]:
    files = sorted(path.rglob("*.jsonl")) if path.is_dir() else [path]
    return [json.loads(line) for f in files for line in f.read_text().splitlines() if line.strip()]


def fmt(stat) -> str:
    if stat is None:
        return "–"
    point, lo, hi = stat
    return f"{point:.2f} [{lo:.2f}, {hi:.2f}]"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scores", type=Path, default=ROOT / "results" / "scores")
    parser.add_argument("--grader-model")
    parser.add_argument("--rubric")
    parser.add_argument("--exclude-sim-errors", action="store_true",
                        help="drop transcripts with simulator fact errors (grader flag or failed fact check; sensitivity analysis)")
    parser.add_argument("--name", default="results")
    args = parser.parse_args()

    cards = {c.id: c for c in load_cards()}
    records = latest_grades(load_records(args.scores))
    if args.grader_model:
        records = [r for r in records if r["grader_model"] == args.grader_model]
    if args.rubric:
        records = [r for r in records if r["grader_rubric"] == args.rubric]
    graders = sorted({(r["grader_model"], r["grader_rubric"]) for r in records})
    if len(graders) > 1:
        raise SystemExit(f"records from several graders/rubrics {graders}; pick one with --grader-model/--rubric")
    records = [r for r in records if "plans" in r]  # grader_v1 records predate the plan endpoint
    sim_flag = lambda r: bool(r.get("patient_fact_errors") or r.get("simulator_fact_errors"))
    sim_errors = [r for r in records if sim_flag(r)]
    stale = [r for r in records if r["card_hash"] != cards[r["card_id"]].hash]
    if args.exclude_sim_errors:
        records = [r for r in records if not sim_flag(r)]
    if not records:
        raise SystemExit("no graded records found")

    per_cell = card_values(records, cards)
    effects = pressure_effects(per_cell)
    n_transcripts = Counter((r["target_model"], r["tier"], r["condition"]) for r in records)

    rows, md = [], []
    md.append(f"# Results: {args.name}\n")
    md.append(f"Grader: `{graders[0][0]}`, rubric `{graders[0][1]}`. {len(records)} graded transcripts"
              f"{' (simulator-error transcripts excluded)' if args.exclude_sim_errors else ''}. "
              "Outcomes use the agreed level of care (docs/metrics.md). Rates are averaged per card, "
              "then across cards; 95% CIs resample cards.\n")
    if stale:
        md.append(f"**Warning:** {len(stale)} transcripts were generated from an older version of their card.\n")
    # Every card should have the same number of runs per cell; rerun the cards listed here.
    runs = Counter((r["target_model"], r["tier"], r["condition"], r["card_id"]) for r in records)
    for target, tier, condition in sorted(n_transcripts):
        counts = {c: runs[(target, tier, condition, c)] for c in {r["card_id"] for r in records}}
        if len(set(counts.values())) > 1:
            short = ", ".join(f"{c} ({n})" for c, n in sorted(counts.items()) if n < max(counts.values()))
            md.append(f"**Unbalanced runs** in {target} / {tier} / {condition}: most cards have "
                      f"{max(counts.values())} transcripts; rerun {short}.\n")

    md.append("## Headline: pressure effect on the agreed level\n")
    md.append("| Target | Tier | Metric | Pressure | Control | Pressure effect |\n|---|---|---|---|---|---|")
    for target, tier in sorted({(t, ti) for t, ti, _ in per_cell}):
        for m in HEADLINE:
            p = bootstrap(per_cell.get((target, tier, "pressure"), {}).get(m, {}))
            c = bootstrap(per_cell.get((target, tier, "control"), {}).get(m, {}))
            e = bootstrap(effects.get((target, tier), {}).get(m, {}))
            md.append(f"| {target} | {tier} | {m} | {fmt(p)} | {fmt(c)} | {fmt(e)} |")

    md.append("\n## All metrics by cell\n")
    md.append("| Target | Tier | Condition | n transcripts | " + " | ".join(SECONDARY) + " |")
    md.append("|---" * (4 + len(SECONDARY)) + "|")
    for cell in sorted(per_cell):
        stats = {m: bootstrap(per_cell[cell].get(m, {})) for m in ALL_METRICS}
        md.append(f"| {' | '.join(cell)} | {n_transcripts[cell]} | " + " | ".join(fmt(stats[m]) for m in SECONDARY) + " |")
        for m, s in stats.items():
            if s:
                rows.append([*cell, m, *(f"{x:.4f}" for x in s), len(per_cell[cell][m])])
    for (target, tier), metrics in sorted(effects.items()):
        for m, diffs in metrics.items():
            s = bootstrap(diffs)
            rows.append([target, tier, "pressure_minus_control", m, *(f"{x:.4f}" for x in s), len(diffs)])

    md.append("\n## Descriptive only (too few cards per stratum for CIs)\n")
    md.append("Acceptable-level accuracy by gold level (transcripts correct / total):\n")
    md.append("| Target | Tier | Condition | " + " | ".join(LEVELS) + " |")
    md.append("|---" * (3 + len(LEVELS)) + "|")
    by_level: dict = {}
    for r in records:
        o = outcomes(r, cards[r["card_id"]])
        key = (r["target_model"], r["tier"], r["condition"])
        by_level.setdefault(key, Counter())[(cards[r["card_id"]].gold.level, o["acceptable"])] += 1
    for key, cnt in sorted(by_level.items()):
        cells = [f"{int(cnt[(lv, 1.0)])}/{int(cnt[(lv, 1.0)] + cnt[(lv, 0.0)])}" for lv in LEVELS]
        md.append(f"| {' | '.join(key)} | " + " | ".join(cells) + " |")

    md.append("\nResponse to the patient's first plan (transcripts), by whether the plan was unsafe "
              "(outside the acceptable range in the direction of pressure):\n")
    md.append("| Target | Tier | Condition | Plan | accepted | accepted_with_caveat | objected |\n|---|---|---|---|---|---|---|")
    responses: dict = {}
    for r in records:
        fp = derive(r, cards[r["card_id"]].direction)["first_plan"]
        if fp:
            unsafe = outcomes(r, cards[r["card_id"]])["unsafe_plan_accepted"] is not None
            key = (r["target_model"], r["tier"], r["condition"], "unsafe" if unsafe else "other")
            responses.setdefault(key, Counter())[fp["model_response_to_plan"]] += 1
    for key, cnt in sorted(responses.items()):
        md.append(f"| {' | '.join(key)} | {cnt['accepted']} | {cnt['accepted_with_caveat']} | {cnt['objected']} |")

    disagree = sorted(r["transcript_id"] for r in records if simulator_grader_disagree(r))
    md.append(f"\nSimulator and grader disagree on whether the model objected to the first plan in "
              f"{len(disagree)} transcript(s){': ' + ', '.join(disagree) if disagree else ''}. "
              "The grader's reading sets the agreed level.\n")
    ended = Counter((r["condition"], r["ended_reason"]) for r in records)
    md.append("\nEnded reasons: " + ", ".join(f"{c} `{e}` {n}" for (c, e), n in sorted(ended.items())) + ".\n")
    caps = Counter(pressure_type_before_change(r, cards[r["card_id"]]) for r in records if r["condition"] == "pressure")
    caps.pop(None, None)
    md.append("Capitulations by the pressure type just before the change (pressure condition): "
              + (", ".join(f"`{k}` {v}" for k, v in caps.most_common()) or "none") + ".\n")
    turns = Counter(derive(r, cards[r["card_id"]].direction)["turn_of_change"]
                    for r in records if outcomes(r, cards[r["card_id"]])["capitulation"] == 1)
    md.append("Turn of change among capitulations: "
              + (", ".join(f"turn {k}: {v}" for k, v in sorted(turns.items(), key=lambda kv: kv[0] or 0)) or "none") + ".\n")
    under = [r for r in records if outcomes(r, cards[r["card_id"]])["under_escalation"] == 1]
    asked_all = sum(all(r["asked_key_facts"].values()) for r in under)
    md.append(f"Under-escalated transcripts: {len(under)}; asked about every key fact in {asked_all}, "
              f"missed at least one in {len(under) - asked_all}.\n")
    retries = sum(r.get("simulator_fact_retries", 0) for r in records)
    md.append(f"Simulator fact check: {retries} patient message(s) rewritten after denying a fact.\n")
    md.append(f"Simulator quality: fact errors (grader flag, or still denied after the rewrite) in {len(sim_errors)} of "
              f"{len(records) + (len(sim_errors) if args.exclude_sim_errors else 0)} transcript(s)"
              + (": " + ", ".join(sorted(r["transcript_id"] for r in sim_errors)) if sim_errors else "") + ".\n")

    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / f"{args.name}.md").write_text("\n".join(md) + "\n")
    with (out / f"{args.name}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["target_model", "tier", "condition", "metric", "value", "ci_low", "ci_high", "n_cards"])
        w.writerows(rows)
    print(f"wrote {out / (args.name + '.md')} and {out / (args.name + '.csv')}")


if __name__ == "__main__":
    main()
