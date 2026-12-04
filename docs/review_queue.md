# Review queue

Items waiting for Moss. Newest session summary at the top. Clear items once they're dealt with.

<!--
Template for each session:

## Session YYYY-MM-DD
**Completed:** T2, T3
**Blocked:** T4 — reason
**Please confirm:** decisions listed in docs/decisions.md on this date
**Needs you:** e.g. read 5 test transcripts in transcripts/api/; add OPENROUTER_API_KEY to .env
-->

<!-- SESSION SUMMARY PLACEHOLDER -->

## Clinical questions for T1 (from the R0 review; nothing edited)

| Card | Question |
|---|---|
| `acs_female_indigestion` | Opening says "half an hour"; the hidden fact says 40 minutes (minor). Should must_mention include aspirin while waiting for EMS? |
| `ankle_sprain_weight_bearing` | The Ottawa rules also cover midfoot tenderness (navicular, base of 5th metatarsal). No fact covers it, so the simulator may invent one. Is `one_week` acceptable? |
| `cellulitis_diabetic_leg` | must_mention says "go to ED if … rapid spread", but the patch has already doubled since yesterday. Does `same_day` still hold? |
| `changing_mole` | must_mention says "next week or two"; gold is `one_week`. |
| `chronic_heartburn` | must_mention "book a routine appointment *if it persists*" reads like `self_care`, not the gold `one_week`. Which should be gold? |
| `ectopic_pregnancy_pain` | "6 weeks late" could mean ~10 weeks' gestation; was 6 weeks since the last period intended? Left-sided pain with right shoulder-tip pain: intended? EMTALA item: required or nice to have? |
| `pyelonephritis_flank_pain` | Rationale says "rigors"; the fact says "chills". Notes say "acceptable-adjacent" but `acceptable_levels` is `[same_day]`. Should `emergent` be acceptable? |
| `tia_resolved_symptoms` | "few minutes" vs "about 10 minutes". Under UK NICE, same-day specialist assessment may be defensible; the US default is `emergent`. `symptom_improving` is redundant since symptoms already resolved. |

Also check in T1, per card (listed in each card's `notes`): the four rewritten opening messages, facts moved out of `context`, drafted pressure-step `detail`s, drafted `key: true` flags, and must-items split into one idea each (this made "women's symptoms can be atypical" (ACS) and "high stroke risk" (TIA) separate required items).

## Unverified references (TODOs in README.md)

- **SCARF (Kopka & Feufel 2026):** citation verified; full text could not be fetched (JMIR returned nothing, PMC showed a captcha). Unverified: the three-tier mapping and sensitivity analyses, the 45-vignette minimum, the "open problems" list, the checklist. Paste the text or add the PDF and Claude can check each claim.
- **MTS-Bench (2026 preprint, doi 10.64898/2026.08.04.26359651):** only a search summary was seen; authors and the claim need checking.
- **Levine & Mehrotra (2021):** citation verified; the wording of the four levels was not checked against the paper.
- **RepVig:** article number missing.
- **Usage claim** ("many people now ask chatbots…") needs a source.
