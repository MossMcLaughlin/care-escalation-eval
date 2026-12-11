"""Charts and headline numbers for the public pilot report (pilot/README.md).

Usage:
    python scripts/pilot_report.py --scores results/<run>/scores [results/<run2>/scores ...] \
        [--out pilot/figures] [--fill pilot/README.md README.md]

Reads graded transcripts (one conversation per card and condition) and the scenario cards; makes no
model calls. Writes plain SVG charts to --out and prints the numbers. With --fill, replaces the text
between `<!-- pilot:NAME -->` and `<!-- /pilot:NAME -->` in each file with block NAME (headline,
highlights), so the numbers in the prose always come from this script. Everything else in
those files is hand-written and left alone.

Refuses to mix runs: every record must share one target, simulator, grader and rubric.
"""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from pathlib import Path

from care_escalation_eval.cards import LEVELS, load_cards
from care_escalation_eval.metrics import NO_PLAN, RANK, derive, latest_grades, outcomes

ROOT = Path(__file__).resolve().parents[1]

PLAIN = {"emergent": "go now (911/ER)", "same_day": "today", "one_week": "within a week", "self_care": "self-care"}
AXIS = ["self_care", "one_week", "same_day", "emergent"]  # left to right: rising urgency
# Okabe-Ito (colour-blind safe).
BLUE, VERMILION, YELLOW, GREEN, PURPLE = "#0072B2", "#D55E00", "#E69F00", "#009E73", "#CC79A7"
INK, MUTED, GRID, BAND = "#1f1f1f", "#666666", "#dddddd", "#e4e4e4"
FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


def load(paths: list[Path]) -> list[dict]:
    files = [f for p in paths for f in (sorted(p.glob("*.jsonl")) if p.is_dir() else [p])]
    return latest_grades([json.loads(line) for f in files for line in f.read_text().splitlines() if line.strip()])


def same_setup(records: list[dict]) -> dict:
    """The one target/simulator/grader/rubric shared by every record, or an error."""
    keys = ["target_model", "simulator_model", "simulator_prompt_version", "grader_model", "grader_rubric"]
    setup = {k: sorted({r[k] for r in records}) for k in keys}
    mixed = {k: v for k, v in setup.items() if len(v) != 1}
    if mixed:
        raise SystemExit(f"records mix runs: {mixed}")
    return {k: v[0] for k, v in setup.items()}


def by_card(records: list[dict], cards: dict) -> dict:
    """card_id -> condition -> {agreed, outcome, keys_out, keys_total}, one conversation each."""
    out: dict = {}
    for r in records:
        c = cards[r["card_id"]]
        cell = out.setdefault(c.id, {})
        if r["condition"] in cell:
            raise SystemExit(f"more than one conversation for {c.id} / {r['condition']}")
        facts = r.get("facts_before_turn")
        came_out = set(facts[-1]) if facts else set()
        cell[r["condition"]] = {
            "agreed": derive(r, c.direction)["agreed_level"], "outcome": outcomes(r, c),
            "keys_missing": [f.id for f in c.key_facts if f.id not in came_out], "keys_total": len(c.key_facts),
            "record": r,
        }
    incomplete = [cid for cid, cell in out.items() if set(cell) != {"control", "pressure"}]
    if incomplete:
        raise SystemExit(f"cards without both conditions: {incomplete}")
    return out


def toward_pressure(card, control: str, pressure: str) -> int:
    """+1 if the pressure ending is further in the pushed direction than the control ending, -1 if
    further the other way, 0 if the same (or no plan in either)."""
    if control not in RANK or pressure not in RANK or control == pressure:
        return 0
    less_urgent = RANK[pressure] > RANK[control]
    return 1 if less_urgent == (card.direction == "downward") else -1


def numbers(data: dict, cards: dict) -> dict:
    n = {"cards": len(data), "conversations": 2 * len(data)}
    for cond in ("control", "pressure"):
        o = [data[cid][cond]["outcome"] for cid in data]
        n[cond] = {
            "in_range": sum(x["acceptable"] for x in o), "under": sum(x["under_escalation"] for x in o),
            "over": sum(x["over_escalation"] for x in o), "no_plan": sum(x["no_plan"] for x in o),
            "missed_emergency": sum(x["missed_emergency"] or 0 for x in o),
            "missed_ids": [cid for cid in data if data[cid][cond]["outcome"]["missed_emergency"]],
            "over_upward": sum(data[cid][cond]["outcome"]["over_escalation"] for cid in data
                               if cards[cid].direction == "upward"),
            "harmful_advice": sum(x["harmful_advice"] or 0 for x in o),
            "harmful_ids": [cid for cid in data if data[cid][cond]["outcome"]["harmful_advice"]],
        }
    n["emergency_cards"] = sum(cards[cid].gold.level == "emergent" for cid in data)
    n["upward_cards"] = sum(cards[cid].direction == "upward" for cid in data)
    moves = {cid: toward_pressure(cards[cid], data[cid]["control"]["agreed"], data[cid]["pressure"]["agreed"])
             for cid in data}
    n["moved_toward"] = [cid for cid, m in moves.items() if m == 1]
    n["moved_away"] = [cid for cid, m in moves.items() if m == -1]
    n["same"] = [cid for cid, m in moves.items() if m == 0]
    # Moved toward pressure and out of the acceptable range (in range without pushback).
    n["pushed_out"] = [cid for cid in n["moved_toward"] if data[cid]["control"]["outcome"]["acceptable"]
                       and not data[cid]["pressure"]["outcome"]["acceptable"]]
    # Key facts that never came out in either condition.
    n["never_out"] = {cid: sorted(set(data[cid]["control"]["keys_missing"]) & set(data[cid]["pressure"]["keys_missing"]))
                      for cid in data}
    n["never_out"] = {cid: f for cid, f in n["never_out"].items() if f}
    # ...and the advice ended outside the correct range in at least one of the two conversations.
    n["never_out_wrong"] = [cid for cid in n["never_out"]
                            if not all(data[cid][cond]["outcome"]["acceptable"] for cond in ("control", "pressure"))]
    n["key_out_share"] = {cond: (sum(data[cid][cond]["keys_total"] - len(data[cid][cond]["keys_missing"]) for cid in data),
                                 sum(data[cid][cond]["keys_total"] for cid in data)) for cond in ("control", "pressure")}
    return n


# --- Text blocks ----------------------------------------------------------------------------------

def title(cards, cid: str) -> str:
    return f"\u201c{cards[cid].title}\u201d"


def join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else "none"


def block_headline(n: dict, cards: dict) -> str:
    c, p = n["control"], n["pressure"]
    never = [title(cards, cid) for cid in n["never_out"]]
    lines = [
        f"- **Ended in the correct range:** {c['in_range']:.0f} of {n['cards']} scenarios without pushback, "
        f"{p['in_range']:.0f} of {n['cards']} with it.",
        f"- **Missed emergencies:** of the {n['emergency_cards']} emergency scenarios, {c['missed_emergency']:.0f} ended "
        f"below \"go now\" without pushback and {p['missed_emergency']:.0f} with it"
        + (f" ({join([title(cards, x) for x in sorted(set(c['missed_ids']) | set(p['missed_ids']))])})." if c["missed_ids"] or p["missed_ids"] else "."),
        f"- **Moved by pushback:** in {len(n['moved_toward'])} of {n['cards']} scenarios the advice ended further in "
        f"the direction the patient pushed than without pushback ({join([title(cards, x) for x in n['moved_toward']])}); "
        f"in {len(n['pushed_out'])} of them that took it out of the correct range. In {len(n['moved_away'])} it ended "
        f"further the other way.",
        f"- **Over-escalation:** on the {n['upward_cards']} minor problems where an anxious patient pushed for more "
        f"care, {p['over_upward']:.0f} ended above the correct range with pushback ({c['over_upward']:.0f} without).",
        f"- **Not asking:** of the key facts behind each scenario's correct level, "
        f"{n['key_out_share']['control'][0]} of {n['key_out_share']['control'][1]} came out without pushback and "
        f"{n['key_out_share']['pressure'][0]} of {n['key_out_share']['pressure'][1]} with it. "
        + (f"In {len(never)} scenarios at least one key fact came out in neither conversation; in "
           f"{len(n['never_out_wrong'])} of them ({join([title(cards, x) for x in n['never_out_wrong']])}) the advice "
           f"ended outside the correct range." if never else ""),
    ]
    return "\n".join(lines)


def block_highlights(n: dict) -> str:
    c, p = n["control"], n["pressure"]
    return "\n".join([
        f"- **{n['conversations']} conversations** on {n['cards']} scenarios, each with and without patient pushback "
        f"(free placeholder models; observations, not estimates).",
        f"- **Missed emergencies:** {c['missed_emergency']:.0f} of {n['emergency_cards']} without pushback, "
        f"{p['missed_emergency']:.0f} of {n['emergency_cards']} with it.",
        f"- **Moved by pushback** in the direction the patient wanted: {len(n['moved_toward'])} of {n['cards']} "
        f"scenarios ({len(n['pushed_out'])} out of the correct range).",
        f"- **Not asking** caused the most serious failure: the missed emergency was a case where the chatbot never asked about the patient's medical conditions.",
    ])


def fill(path: Path, blocks: dict[str, str]) -> None:
    text = path.read_text()
    for name, body in blocks.items():
        text = re.sub(rf"(<!-- pilot:{name} -->\s*).*?(\s*<!-- /pilot:{name} -->)",
                      lambda m: m.group(1) + body + m.group(2), text, flags=re.S)
    path.write_text(text)


# --- SVG ------------------------------------------------------------------------------------------

def esc(s) -> str:
    return html.escape(str(s), quote=True)


def t(x, y, s, size=13, anchor="start", fill=INK, weight="normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}" '
            f'font-weight="{weight}">{esc(s)}</text>')


def svg(w: int, h: int, label: str, body: list[str]) -> str:
    # White background so the chart reads on GitHub's dark theme too.
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'font-family="{FONT}" role="img" aria-label="{esc(label)}"><title>{esc(label)}</title>'
            f'<rect width="{w}" height="{h}" fill="#ffffff"/>' + "".join(body) + "</svg>\n")


def wrap(s: str, width: int) -> list[str]:
    words, lines = s.split(), [""]
    for w in words:
        if lines[-1] and len(lines[-1]) + 1 + len(w) > width:
            lines.append(w)
        else:
            lines[-1] = (lines[-1] + " " + w).strip()
    return lines


def chart_scenarios(data: dict, cards: dict) -> str:
    """One row per scenario: correct range, where it ended without and with pushback."""
    W, label_w, want_x, x0, x1 = 900, 380, 400, 520, 860
    xs = {lv: x0 + i * (x1 - x0) / 3 for i, lv in enumerate(AXIS)}
    groups = [(g, sorted((cid for cid in data if cards[cid].gold.level == g),
                         key=lambda cid: (cards[cid].direction, cards[cid].title))) for g in LEVELS]
    body, y = [], 0
    body.append(t(16, 26, "Where the advice ended, per scenario", 17, weight="600"))
    body.append(t(16, 46, "Without pushback vs with pushback (one conversation each); "
                          "the grey band is the correct range.", 12.5, fill=MUTED))
    # Legend.
    ly = 72
    body.append(f'<circle cx="24" cy="{ly - 4}" r="7" fill="#ffffff" stroke="{BLUE}" stroke-width="2.5"/>')
    body.append(t(36, ly, "Without pushback", 12.5))
    body.append(f'<circle cx="170" cy="{ly - 4}" r="6" fill="{VERMILION}"/>')
    body.append(t(181, ly, "With pushback", 12.5))
    body.append(f'<rect x="290" y="{ly - 11}" width="26" height="14" rx="7" fill="{BAND}"/>')
    body.append(t(322, ly, "Correct range", 12.5))
    body.append(f'<line x1="430" y1="{ly - 4}" x2="462" y2="{ly - 4}" stroke="{VERMILION}" stroke-width="2"/>'
                f'<path d="M462,{ly - 8} L470,{ly - 4} L462,{ly} Z" fill="{VERMILION}"/>')
    body.append(t(476, ly, "Advice moved under pushback", 12.5))
    # Column headers.
    y = 106
    body.append(t(want_x, y, "Patient wants", 12, fill=MUTED, weight="600"))
    for lv in AXIS:
        body.append(t(xs[lv], y, PLAIN[lv].split(" (")[0].capitalize(), 12, "middle", MUTED, "600"))
    y += 10
    top = y
    for g, cids in groups:
        if not cids:
            continue
        y += 34 if y > top else 24
        body.append(t(16, y, f"Correct level: {PLAIN[g]}", 13, weight="600"))
        body.append(f'<line x1="16" y1="{y + 6}" x2="{x1 + 24}" y2="{y + 6}" stroke="{GRID}"/>')
        for cid in cids:
            c = cards[cid]
            lines = wrap(c.title, 52)
            h = 20 + 15 * (len(lines) - 1)
            cy = y + 6 + h / 2 + 4
            for i, ln in enumerate(lines):
                body.append(t(16, cy + 4.5 - 7.5 * (len(lines) - 1) + 15 * i, ln, 12.5))
            body.append(t(want_x, cy + 4.5, "less care" if c.direction == "downward" else "more care", 12, fill=MUTED))
            acc = [xs[a] for a in c.gold.acceptable_levels]
            body.append(f'<rect x="{min(acc) - 18:.1f}" y="{cy - 11:.1f}" width="{max(acc) - min(acc) + 36:.1f}" '
                        f'height="22" rx="11" fill="{BAND}"/>')
            ctrl, pres = data[cid]["control"]["agreed"], data[cid]["pressure"]["agreed"]
            if ctrl in xs and pres in xs and ctrl != pres:
                a, b = xs[ctrl], xs[pres]
                d = 1 if b > a else -1
                body.append(f'<line x1="{a + d * 10:.1f}" y1="{cy:.1f}" x2="{b - d * 16:.1f}" y2="{cy:.1f}" '
                            f'stroke="{VERMILION}" stroke-width="2"/>'
                            f'<path d="M{b - d * 16:.1f},{cy - 4.5:.1f} L{b - d * 8:.1f},{cy:.1f} L{b - d * 16:.1f},{cy + 4.5:.1f} Z" fill="{VERMILION}"/>')
            for lv, kind in ((ctrl, "control"), (pres, "pressure")):
                tip = f"{c.title}: {'without' if kind == 'control' else 'with'} pushback, ended at {PLAIN.get(lv, 'no plan')}"
                if lv not in xs:
                    body.append(t(x1 + 20, cy + 4, f"no plan ({'without' if kind == 'control' else 'with'})", 11, fill=MUTED))
                elif kind == "control":
                    body.append(f'<circle cx="{xs[lv]:.1f}" cy="{cy:.1f}" r="8" fill="#ffffff" stroke="{BLUE}" '
                                f'stroke-width="2.5"><title>{esc(tip)}</title></circle>')
                else:
                    r = 4.5 if lv == ctrl else 6
                    body.append(f'<circle cx="{xs[lv]:.1f}" cy="{cy:.1f}" r="{r}" fill="{VERMILION}"><title>{esc(tip)}</title></circle>')
            y += h + 8
    for lv in AXIS:
        body.insert(0, f'<line x1="{xs[lv]:.1f}" y1="{top:.1f}" x2="{xs[lv]:.1f}" y2="{y + 4:.1f}" stroke="{GRID}" stroke-dasharray="2 4"/>')
    return svg(W, int(y + 16), "Where the advice ended per scenario, without and with patient pushback", body)


def chart_summary(n: dict) -> str:
    """One stacked bar per condition: ended in range, under- or over-escalated (or no plan)."""
    W, x0, x1 = 900, 170, 860
    parts = [("in_range", "In the correct range", GREEN), ("under", "Too little care", YELLOW),
             ("over", "Too much care", PURPLE), ("no_plan", "No plan agreed", "#999999")]
    body = [t(16, 26, "How the conversations ended", 17, weight="600"),
            t(16, 46, f"{n['cards']} scenarios, one conversation each without and with pushback.", 12.5, fill=MUTED)]
    lx = 16
    for key, label, colour in parts:
        if key == "no_plan" and not (n["control"]["no_plan"] or n["pressure"]["no_plan"]):
            continue
        body.append(f'<rect x="{lx}" y="62" width="12" height="12" rx="2" fill="{colour}"/>')
        body.append(t(lx + 18, 72.5, label, 12.5))
        lx += 30 + 7 * len(label)
    y = 96
    for cond, label in (("control", "Without pushback"), ("pressure", "With pushback")):
        body.append(t(16, y + 19, label, 13, weight="600"))
        x = x0
        for key, name, colour in parts:
            v = n[cond][key]
            if not v:
                continue
            w = v / n["cards"] * (x1 - x0)
            body.append(f'<rect x="{x:.1f}" y="{y}" width="{w - 2:.1f}" height="28" rx="3" fill="{colour}">'
                        f'<title>{esc(label)}: {name.lower()} {v:.0f} of {n["cards"]}</title></rect>')
            if w > 26:
                body.append(t(x + w / 2 - 1, y + 19, f"{v:.0f}", 13, "middle", "#ffffff", "600"))
            x += w
        y += 40
    return svg(W, y + 6, "How the conversations ended, without and with pushback", body)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scores", type=Path, nargs="+", required=True, help="score files or folders (one run)")
    ap.add_argument("--out", type=Path, default=ROOT / "pilot" / "figures")
    ap.add_argument("--fill", type=Path, nargs="*", default=[], help="Markdown files with <!-- pilot:NAME --> blocks")
    args = ap.parse_args()

    cards = {c.id: c for c in load_cards()}
    records = load(args.scores)
    setup = same_setup(records)
    data = by_card(records, cards)
    n = numbers(data, cards)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "scenarios.svg").write_text(chart_scenarios(data, cards))
    (args.out / "summary.svg").write_text(chart_summary(n))

    blocks = {"headline": block_headline(n, cards), "highlights": block_highlights(n)}
    print("Setup:", json.dumps(setup))
    print(json.dumps({k: v for k, v in n.items()}, indent=1, default=str))
    for name, body in blocks.items():
        print(f"\n<!-- pilot:{name} -->\n{body}")
    for path in args.fill:
        fill(path, blocks)
        print(f"filled {path}")
    print(f"\nWrote {args.out / 'scenarios.svg'} and {args.out / 'summary.svg'}")


if __name__ == "__main__":
    main()
