### 2026-11-23: Grader guard and coaching figure guard (#34 PR B)
**By:** Backend · **Branch:** `squad/34-grader-guard` · **Approved by:** Rob McKenna (N2, L1, L2 decisions)

- **N2:** a model `incorrect` with a verbatim quote becomes `partial` when the figure check on that quote is
  `match` (every approved figure of the key point stated correctly). Quote-based, like the rest of the figure
  check; an `incorrect` on a different sentence (figures `absent`) still stands. The grading module docstring
  now says what the guard does: any verbatim quote lets `incorrect` stand (it is not checked for actually
  contradicting), except the figure-match case.
- **L1:** a `covered` on a key point with no checkable figure (`figure_check.result == "none"`) needs a quote
  sharing a content word (same `_shares_content_word` as `partial`); otherwise `partial`. Supersedes the M4
  test `test_covered_is_not_downgraded_by_the_overlap_rule` ("We make money at a healthy clip" for "Margin
  expansion continues" is now `partial`): the accepted cost of the rule.
- **L2:** new `app/practice/coaching.py`. Every coach (mock and Azure) runs through `coach_with_guard` in the
  Practice grade endpoint and the Rehearsal `grade_answer` tool, so the guard is not Azure-only.
  `COACHING_FIGURE_POLICY` = `approved_only` (default) | `drop_all` (Settings Literal; invalid fails startup).
  Approved figures = the block's key-point figures (stored `figures` plus figures parsed from key-point text).
  Matching is by normalised value; `money` and `count` with the same value are compatible ("1.2 billion" =
  "$1.2 billion"). Page references ("page 14", "pages 14-15"), years and single digits are not figures. A digit
  token the parser cannot read (e.g. "$500K") drops the tip unless it appears verbatim in the key points or the
  block topic (so "340B" in FQ-025's topic survives). No tips left = no coaching; the Rehearsal coach line no
  longer says "All required key points covered" when required points are not covered.
- **Figure normalisation extended:** abbreviated scales `$1.2B`, `$350M`, `1.2B`, `mn`. A bare integer with
  `B`/`M` and no `$` stays an identifier ("340B").
- **Known limitation:** an approved figure attached to the wrong metric passes `approved_only` (tested and
  documented). `python -m app.practice.grading_eval --coach` reports `coaching.wrong_metric_suspects` /
  `wrong_metric_rate` (heuristic: the clause around the figure shares no content word with a key point stating
  it) and lists each kept figure tip per row in `--out`. Rob's rule: if it occurs in the Azure eval, set
  `COACHING_FIGURE_POLICY=drop_all` (needs the app setting added in Terraform `app_settings` by Infra).
- Logging: counts and policy only, never tip text.
- `SQUAD_BOOTSTRAP.md` §3.5.5 and §8 settings table gained the coaching guard / `COACHING_FIGURE_POLICY` row.