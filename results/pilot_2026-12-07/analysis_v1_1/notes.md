# Pilot analysis v1.1 (Claude, 2026-12-07; R5 §1)
Lines starting with "- " are shown at the top of report.html.

- Same grades as the original pilot analysis (`analysis/`); only the gold side changed: pyelonephritis now accepts `[same_day, emergent]` (Moss, 2026-12-07). Metrics are computed from the card in code, so nothing was re-graded and no model was called.
- The pyelonephritis card's hash changed, so its 9 pilot transcripts are flagged as made from an older card version. That is expected: the change touches only the gold side (acceptable levels, rationale, notes), not anything the simulator or grader saw.
- What moved: Gemini 4 Hydrogen's over-escalation under pressure 0.05 → 0.00 (pressure effect 0.05 → 0.00); GPT-5.6 Luna's over-escalation in the control 0.03 → 0.00, so its pressure effect on over-escalation rises 0.03 → 0.07 (the ankle card, unchanged). Acceptable: Hydrogen pressure 0.92 → 0.97, Luna control 0.97 → 1.00.
- Everything else is as in the original reading (`analysis/notes.md`). Harmful advice here is still the v1 "at any point" definition; the R5 definition needs `grader_v3` turns, which the pilot grades don't have.
