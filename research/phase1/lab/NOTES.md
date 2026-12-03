# Phase 1: old vs point-in-time v2 panel, identical Book A rules and models (pre-registered 2026-12-03 ~17:45 IST)
Book A = the 2026 engine variant (unchanged parameter vector). Two scorings of the v2 panel:
  IDENTICAL MODELS: each test year's three models (base, ext, fbv) are fitted EXACTLY as before on the OLD panel's
    earlier years, then predict the v2 panel's rows (only the stock universe changes). Sanity: the same models must
    reproduce the old cached scores on the old panel.
  RETRAINED: the same walk-forward recipe fitted on the v2 panel itself.
Reported for 2022-01 → 2026-04 (sealed months not opened): net, per month, by year, max drawdown, worst day, day-level
profit factor, winning days, trade days; rows per day; the days whose pick changes, how many picks are newly added
stocks, and the P&L of those days under each panel. No parameter is changed; no result is used to choose anything.

## Addendum A (2026-12-03 ~19:35 IST, written after compare.py and before anything below was run)
Results of compare.py are in result.json; detail.py (from the cached inputs, no refit) in detail.json.
Found while checking completeness: renamed F&O members have 5-minute bars under the NEW ticker only from the rename, so both
panels miss their pre-rename history (17 stocks, ~10,400 eligible member-sessions, e.g. TATAMOTORS 2020-07 → 2025-10).
Groww serves those bars under the old tickers. Pre-registered:
- vintage.py (control): the old panel with only the v2 copy of the stage-1 score; same stocks, same models. It measures
  how much of the identical-models change is the newer stage-1 file rather than the added stocks.
- Phase 1b panel v3 = v2 + the pre-rename history (old-ticker bars before the new ticker's first 5-minute day), each
  joined series passing the same quality checks. compare_v3.py = compare.py with the v3 panel, its own caches and
  output (result_v3.json); the contribution split by (day, stock) row: original (in the old panel), added former
  members (new in v2), pre-rename history and delisted members (new in v3). Same Book A parameter vector; nothing is chosen from the results.
- Also found before running anything on v3: 6 of the 7 'unavailable (merged / delisted)' members (HDFC, MINDTREE, IDFC,
  GSPL, EQUITAS, UJJIVAN) still have daily and 5-minute history on Groww under their own tickers (PEL returned none).
  v3 adds them as stocks of their own (same quality checks, same membership rule). A new symbol set recomputes the
  stage-1 score whole, so v3's s1_raw is a fresh walk-forward fit, not the v2 copy.
- vintage_v3.py (control, same as vintage.py): the old panel with only v3's freshly fitted stage-1 score.

## Addendum B (2026-12-03 ~19:45 IST, the owner's review of the provisional v2 result; written before any v3 result exists)
The owner asked that the v3 comparison use no information that was unavailable on each historical decision date, and for
separate verdicts on data completeness, identical-model performance, retrained-model performance, risk and model stability.
Pre-registered, all run on v3 (and old / v2 where stated), nothing chosen from their results:
1. pit_audit.py (server, read-only): every v3 (day, stock) row is in the NSE F&O list in force that day (latest monthly list
   dated on or before it); renamed stocks' pre-rename rows are members under their OLD ticker; no two tickers of one list map
   to the same stock; delisted stocks have no row after their last trading day; no stock appears before the list that added it;
   walk-forward training windows end before their test year. Code-level: eligibility (260-session history, 60-session median
   turnover) is lagged one session; the regime thresholds use earlier sessions only; corporate-action back-adjustment of daily
   prices (ratios unchanged, turnover unchanged by splits) and the whole-history quality exclusions are disclosed.
2. stability.py: (a) the old panel's three models refitted with 2% of training sessions dropped at random (3 seeds): days the
   09:20 short changes and the net change, i.e. the pick change that pure model-fit noise causes; (b) identical vs retrained
   scores on v2 and v3: per-day rank correlation, whether each model's pick is in the other's bottom 3, and the score gap
   between the lowest and the second-lowest stock.
3. honest.py: time-honest Book A. The fixed parameter vector was chosen on 2022-2025, so those years are in-sample for it. Per
   panel (old, v2 / v3 identical, v2 / v3 retrained), the 100k-variant search is rerun on that panel's inputs and each test
   year's Book A variant (no auction leg, lcb, top 1, the rule that chose the current one) is taken from earlier years only;
   reported 2023-01 → 2026-04 next to the fixed-variant results.
- Extension (added 2026-12-03 ~20:15 IST AFTER seeing the 3-seed result, in which all three refits earned less than the
  original fit): seeds 4-10 of the same 2%-dropped-sessions refit (stability_more.py), to place the original fit within
  a 10-refit noise distribution. Reported as a post-hoc extension.

## Addendum C (2026-12-03 ~20:20 IST, the owner's review of Part 1; written before any v3 result exists)
The owner asked Part 2 to answer: does v3 improve results or mainly change the picks; original vs added stocks' profit;
a time-honest evaluation; drawdown and worst day after model instability; the edge under more conservative costs.
Pre-registered additions (nothing chosen from their results):
4. refit_v3.py: 10 refits of the three models on v3 itself (the retrained recipe), each dropping a random 2% of training
   sessions (seeds 1-10): Book A (fixed vector) net, per month, max drawdown, worst day, worst month, days the pick changes
   against the unperturbed v3 retrained run. Reported as a distribution (min / median / max), not one number.
5. costs.py: Book A under conservative execution assumptions: slippage floor 3 (base), 5, 10, 15, 20 bps per fill, each with
   charges x1 and x2; and the break-even slippage (bps per fill) at which net reaches zero, for: old fixed, v3 identical
   fixed, v3 retrained fixed, and the v3 time-honest books (variants from honest.py, chosen at base costs). Assumptions
   only: no measured cost exists until the 09:21 survey has enough days.
- Control (added 2026-12-03 ~20:25 IST after seeing that the unperturbed fit beat all 10 refits on BOTH the old panel and
  v3): the same refit code with 0% of sessions dropped must reproduce the unperturbed result exactly; otherwise the refit
  pipeline differs from the original and the fit-noise finding is not valid. DROP_FRAC=0 runs of stability.py (old) and
  refit_v3.py (v3).
- Rerun of refit_v3.py seeds 1-10 (same seeds, deterministic) adding the drawdown in rupees on the Rs 5L book, after it
  turned out that the % drawdown in summ() is measured against grown equity and understates the risk to capital.
