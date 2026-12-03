# Phase 1 report: point-in-time data and Book A's history

3 December 2026 · historical report · execution costs pending

**Approved by the owner on 3 Dec 2026**, with v3 as the default research dataset (old and v2 kept immutable; see
`DATASETS.md`). The limitations found here (hindsight, model instability, drawdown, execution costs) stay documented in
all future research.

**Status:** nothing trades. Paper trading and real money are OFF. Only the order-book survey and the frozen forward test
continue (rules 3d5d963c, code cd527ec7, models 58e1de6b, unchanged). Phase 2 is not started; the next review comes
after about 20 trading days of survey data and forward-test evidence.

Every figure here is a **backtest estimate under assumed costs**, not a forward expectation. A monthly figure is an
average of past months, not a return that can be relied on in future months.

---

## Answers and verdicts

**Does the expanded dataset improve, weaken or fundamentally change Book A's historical performance?**
It neither improves nor weakens it significantly; it mainly changes which stock is picked. What Phase 1 does change is
the reading of the published result: under a time-honest evaluation, with real-capital drawdowns and the model's own
fit noise, Book A is clearly weaker than the published ₹23.18L suggested.

| Verdict | Finding |
|---|---|
| Data completeness | **Pass.** 98.7% of eligible F&O stock-days (old panel: about 82%); the point-in-time audit found no violation. |
| Identical-model performance | **No significant change.** v3 ₹25.45L vs old ₹23.18L (+₹2.27L, t = 0.92); the pick changed on 352 of 1,063 days. |
| Retrained-model performance | **Same total, different picks.** v3 retrained ₹25.44L, but its pick differs from the identical model's on 579 of 1,063 days. |
| Risk | **Worse than published.** Max drawdown ₹1.5L–₹2.0L (31–40% of ₹5L capital); worst day −₹65.5k (13% of capital); worst month down to −₹1.54L. |
| Model stability | **Weak.** Dropping 2% of training days changes about 25% of picks; the published fit beats all 10 refits on both datasets. |

The four-way split the owner asked for:

- **Genuine strategy performance (best available estimate):** the time-honest backtest, 2023-01 → 2026-04, on v3:
  ₹9.4L–₹12.0L over 40 months, ₹23k–₹30k a month on ₹5L (4.7%–6.0%), before real costs. It is about half of
  what the hindsight-chosen parameters show.
- **Stock selection (data) effect:** +₹2.27L on v3 with identical models, not significant (bootstrap 90% range
  −₹2.2L to +₹6.9L). Smaller than the model's own fit noise.
- **Retraining effect:** about ₹0 in total on v3 (−₹1,484), but 579 of 1,063 picks differ. It is an instability, not
  an improvement.
- **Remaining data limitations:** costs not measured; PEL 2020–2024 missing; ADANIENT and INOXWIND excluded;
  5-minute bars only; the live 09:20 pick can differ from the replay.

---

## 1. Data completeness

| Dataset (Jul 2020 – Apr 2026) | Stock-days | Stocks | Stocks per day | Coverage of eligible stock-days |
|---|---:|---:|---:|---:|
| Old panel | 176,224 | 201 | 119 | about 82% |
| v2: + former F&O members | 202,282 | 254 | 142 | 94.3% of 214,467 |
| v3: + pre-rename history + delisted stocks | 212,287 | 263 | 149 | 98.7% of 215,059 |

Eligible = in the NSE F&O list in force that day, 260 sessions of history, and among the 150 most liquid members by
60-session median turnover (both measured to the previous day). v3's denominator is larger because the delisted stocks
join the liquidity ranking.

- **v2:** 5-minute history for the 71 former F&O members that had only daily data. All 71 passed the full quality check
  (completeness min 0.977, median 0.997). 53 met the panel rules; 15 never ranked in the top 150 while members; 3 are
  renamed stocks whose new ticker starts after their membership (fixed in v3).
- **v3, pre-rename history:** 17 renamed stocks had 5-minute bars only from the rename, in both the old panel and v2
  (TATAMOTORS before Oct 2025, LTI/LTIM, ICICIPRULI, MCDOWELL-N, L&TFH, SRTRANSFIN, ZOMATO, PVR and others; about
  10,400 eligible stock-days). Groww still serves the bars under the old tickers; every joined series passed the same
  checks (at most 2 ratio steps, 0% of days off).
- **v3, delisted stocks:** HDFC, MINDTREE, IDFC, EQUITAS and UJJIVAN were wrongly listed as unavailable; Groww still
  serves their daily and 5-minute history, and they now enter as stocks of their own (HDFC alone: 750 stock-days).

Status of all 296 stocks that were F&O members at any time since Jul 2020 (`universe_register.csv`):

| Status | Stocks | Notes |
|---|---:|---|
| In the original panel | 201 | 11 of them gain pre-rename history in v3 |
| Added in v2 (former members) | 53 | |
| Added in v3 (pre-rename history) | 4 | ABREL, ARE&M, GUJENERGY, ICICILIFE |
| Added in v3 (delisted) | 5 | HDFC, MINDTREE, IDFC, EQUITAS, UJJIVAN |
| Never eligible (liquidity rule) | 19 | Data present and checked; never in the top 150 while a member |
| Joined F&O after Apr 2026 | 11 | After the research window |
| Excluded by the data-quality check | 2 | ADANIENT, INOXWIND: daily and intraday prices disagree |
| Unavailable | 1 | PEL: 5-minute bars only from Jan 2025, after its last eligible day |

Still missing from v3: 2,772 eligible stock-days. 1,639 fall on 11 market-wide sessions that no stock has in full
(5 muhurat sessions, 2 Saturday special sessions, the 24 Feb 2021 outage, 3 data holes: 2022-07-05, 2025-01-10,
2025-11-06), which affects every stock equally; PEL accounts for 1,107; 26 are scattered.

Isolation: the live stage-1 score file is byte-identical after both builds (md5 2601aa57609b); the old panel, the
frozen forward test and the live data store were not touched. New data lives only in `data/phase1/` on the server.

## 2. Point-in-time audit

| Check on v3 (212,287 stock-days) | Result |
|---|---|
| Stock-days whose stock was not in the NSE F&O list in force that day | 0 |
| Pre-rename stock-days whose OLD ticker was in that day's list | 10,360 of 10,360 |
| Monthly lists where two tickers map to the same stock | 0 |
| Stocks appearing before the first list that contains them | 0 |
| Delisted stocks with a row after their last trading day | 0 |
| The 287 monthly lists: dated in their month's first week, applied from that date only | yes |
| Today's instrument list starts after the research window | yes (2026-11-28) |
| Walk-forward models: training ends before the test year begins | yes, every year (section 9) |

From the code: the rename mapping only links one company's history across tickers and never selects a stock;
eligibility uses history and turnover up to the previous session; the regime thresholds use earlier sessions only.
Groww back-adjusts daily prices for later splits and dividends: returns, gaps and ranges are ratios and stay the same,
turnover is unchanged by splits. Disclosed rather than fixed: ADANIENT and INOXWIND are excluded on their whole history,
and bad prints are repaired against the day's official high and low (only prints outside the official range).

**The one real piece of hindsight is Book A's parameter vector**, chosen on 2022–2025. Section 6 removes it.

## 3. Reproduction check

The original models reproduce exactly: refitted the same way on the old panel, all three give the cached scores
(maximum difference 0.0). Inside the larger datasets, the original stocks' predictions are not identical, as expected:

- 19 model inputs in v2, and up to 59 in v3, are measured against the day's stock list: day ranks, market median, breadth,
  dispersion and, in v3, the daily ranks over the eligible set (the delisted stocks join it). Adding stocks changes them
  for almost every original row. The live system ranks against every member too.
- The stage-1 score is recomputed for each dataset. Controls on the old panel: with v2's copy, Book A changes by
  +₹9,351 and 27 picks; with v3's fresh walk-forward fit, by −₹1.54L and 139 picks — inside the fit noise of section 7.

| Original stocks' rows with identical predictions | base | ext | fbv |
|---|---:|---:|---:|
| inside v2 | 61.3% | 38.2% | 49.8% |
| inside v3 | 25.8% | 20.6% | 22.8% |

## 4. Book A: old data vs v2 vs v3 (fixed parameter vector, assumed costs, Jan 2022 – Apr 2026)

| | Old (201 stocks) | v2 identical | v2 retrained | v3 identical | v3 retrained |
|---|---:|---:|---:|---:|---:|
| Net | ₹23.18L | ₹25.16L | ₹21.61L | ₹25.45L | ₹25.44L |
| Per month (₹5L book) | ₹44.6k | ₹48.4k | ₹41.6k | ₹48.9k | ₹48.9k |
| Max drawdown, ₹ (share of ₹5L) | ₹1.00L (20%) | – | – | ₹1.39L (28%) | ₹1.53L (31%) |
| Worst day | −₹42.8k | −₹65.5k | −₹65.5k | −₹65.5k | −₹65.5k |
| Worst month | −₹62.7k | −₹94.4k | −₹1.21L | −₹95.1k | −₹1.07L |
| Profit factor (days) | 1.82 | 1.85 | 1.67 | 1.85 | 1.83 |
| Trade days | 995 | 998 | 998 | 997 | 997 |
| 2022 | ₹5.72L | ₹7.61L | ₹4.99L | ₹7.85L | ₹7.38L |
| 2023 | ₹3.46L | ₹2.61L | ₹1.53L | ₹2.76L | ₹2.44L |
| 2024 | ₹4.37L | ₹5.54L | ₹7.32L | ₹6.03L | ₹6.96L |
| 2025 | ₹8.37L | ₹7.80L | ₹5.98L | ₹7.30L | ₹7.51L |
| 2026 (Jan–Apr) | ₹1.27L | ₹1.61L | ₹1.78L | ₹1.52L | ₹1.15L |

The worst day in every new version is ZEEL on 10 Aug 2023 (−₹65,499), a stock only the expanded data contains.
Correction to Part 1: drawdowns there were stated against grown equity (e.g. 9.9%); against the ₹5L capital they are
the rupee figures above.

## 5. Where the change comes from

Changes against the old panel:

| | v3 identical | v3 retrained |
|---|---:|---:|
| Change in net | +₹2.27L | +₹2.26L |
| Days the 09:20 short changed | 352 of 1,063 | 665 of 1,063 |
| … to a stock not in the old data | 232 | 264 |
| Net on the changed days: old → new | ₹4.31L → ₹7.22L | ₹9.39L → ₹12.69L |
| Change on unchanged-pick days | −₹0.64L | −₹1.05L |
| Daily-difference t-stat | 0.92 | 0.63 |
| Bootstrap 90% range of the change | −₹2.2L … +₹6.9L | −₹3.0L … +₹7.7L |
| Chance the new book is better | 79% | 76% |

On unchanged-pick days the result still moves, because the market stop, the 10:15 flip and the regime filter are
measured over the (larger) universe: the flip's long changed on 25 days, the flip decision on 7, the regime skip on 4.

Profit by group of stock-days (v3, identical models):

| Group | Legs | Net | Per leg |
|---|---:|---:|---:|
| Original stocks | 890 | ₹18.94L | ₹2,128 |
| Added former members | 207 | ₹4.86L | ₹2,347 |
| Pre-rename history | 50 | ₹1.68L | ₹3,354 |
| Delisted stocks | 3 | −₹0.02L | −₹612 |
| Old panel, for comparison | 1,146 | ₹23.18L | ₹2,023 |

With retrained models: original ₹18.05L (862 legs), added former members ₹6.33L (237), pre-rename ₹1.12L (48),
delisted −₹0.07L (3). The engine total equals the leg-by-leg replica in every case.

46 new-data stocks were traded; 30 made money; the top three (GNFC, DELTACORP, INDIACEM) are 40% of their profit.
New-data stocks earned only in 2022–2025 (none was a member in 2026). Per trade they behave like the original stocks:
no sign that survivorship inflated the old result, and no sign of a hidden edge in the added stocks.

## 6. Time-honest Book A (no parameter choice uses the evaluated year)

For each panel the 100,000-variant search was rerun on that panel, and each year's Book A variant (no auction leg,
lcb, top 1 — the rule that chose the current one) was taken from earlier years only. 2022 is used only for choosing,
so the honest period is Jan 2023 – Apr 2026 (40 months).

| Jan 2023 – Apr 2026, assumed costs | Fixed vector (hindsight) | Time-honest | Time-honest per month | Max drawdown (share of ₹5L) | Worst month |
|---|---:|---:|---:|---:|---:|
| Old panel | ₹17.47L | ₹10.77L | ₹26.9k | ₹1.39L (28%) | −₹99.6k |
| v3, identical models | ₹17.61L | ₹9.38L | ₹23.4k | ₹2.02L (40%) | −₹99.9k |
| v3, retrained | ₹18.06L | ₹11.98L | ₹30.0k | ₹1.80L (36%) | −₹1.13L |

- Every honest year is positive on v3 (retrained: 2023 ₹1.48L, 2024 ₹4.77L, 2025 ₹3.71L, 2026 Jan–Apr ₹2.02L).
  v2 retrained, by comparison, lost ₹38k in 2023.
- The honest choice changes every year (book score ens3 / base / fbv / ext / avg, stop 0–4%, minimum price 0 or ₹50):
  on v3 the current Book A vector is never the one chosen. The parameters are themselves unstable.
- Hindsight accounts for 34–47% of the fixed-vector result over the same months.

## 7. Model stability

Refitting the same three models after dropping a random 2% of training days (28 of about 1,440 sessions):

| | Old panel, 10 refits | v3 retrained, 10 refits |
|---|---|---|
| Unchanged fit | ₹23.18L | ₹25.44L |
| Refits: net (min / median / max) | ₹16.70L / ₹20.17L / ₹22.11L | ₹20.16L / ₹22.18L / ₹24.04L |
| Days the 09:20 short changes | 250–291 of 1,063 | 253–291 of 1,063 |
| Max drawdown, ₹ (share of ₹5L) | – | ₹1.57L–₹1.93L (31–39%), median ₹1.73L |
| Worst month | – | −₹1.06L to −₹1.54L, median −₹1.18L |
| Worst day | – | −₹65.5k in every refit |

- Control: the same refit code with 0% dropped reproduces both unchanged fits exactly (0 pick changes), so the noise
  is real, not a pipeline difference.
- The unchanged fit beats all 10 refits on both datasets (1 time in 11 by chance). The likely reason: the parameter
  vector was chosen from 100,000 variants on that exact fit, so it is tuned to its picks.
- Why picks move: the lowest and second-lowest scores are close (median gap 0.54–0.59 of the day's spread; on 10–12%
  of days under 0.1). The models agree on the weak group: identical and retrained pick the same stock on 45.5% of v3
  days (53.6% on v2), but each pick is in the other's bottom 3 on 75–77% (83% on v2); daily rank correlation 0.83.
- Single-stock selection amplifies fit noise. Averaging several fits, shorting more than one stock or a minimum score
  gap are possible remedies; none was tested here (Phase 2 candidates, not started).

## 8. Conservative cost assumptions (assumptions, not measurements)

Slippage per fill (each entry and each exit) with the cost model's charges ×1 and ×2:

| Book A version | 3 bps (base) | 10 bps | 15 bps | 15 bps, charges ×2 | Break-even slippage per fill (×1 / ×2) |
|---|---:|---:|---:|---:|---:|
| Old, fixed vector (2022 →) | ₹23.18L | ₹15.61L | ₹10.10L | ₹7.52L | 24.1 / 21.8 bps |
| v3, fixed vector (2022 →) | ₹25.45L | ₹17.80L | ₹12.24L | ₹9.65L | 25.9 / 23.6 bps |
| v3 identical, time-honest (2023 →) | ₹9.38L | ₹3.84L | −₹0.28L | −₹2.20L | 14.7 / 12.4 bps |
| v3 retrained, time-honest (2023 →) | ₹11.98L | ₹6.20L | ₹2.10L | ₹0.13L | 17.4 / 15.2 bps |

At 10 bps per fill the honest v3 retrained book earns ₹15.5k a month, with a ₹2.08L drawdown (42% of capital). **If
measured slippage is 15 bps per fill or more, the time-honest book has no edge.** The 09:21 survey (from 4 Dec) will
show what a ₹5L order actually costs at the open; the separate execution-cost report follows after about 20 days.

## 9. Retrained models: walk-forward windows (v3)

| Test year | Training window | Training rows | Test window | Test rows |
|---|---|---:|---|---:|
| 2022 | 2020-07-01 → 2021-12-31 | 53,596 | 2022-01-03 → 2022-12-30 | 36,651 |
| 2023 | 2020-07-01 → 2022-12-30 | 90,247 | 2023-01-02 → 2023-12-29 | 36,475 |
| 2024 | 2020-07-01 → 2023-12-29 | 126,722 | 2024-01-01 → 2024-12-31 | 36,665 |
| 2025 | 2020-07-01 → 2024-12-31 | 163,387 | 2025-01-01 → 2025-12-31 | 36,900 |
| 2026 | 2020-07-01 → 2025-12-31 | 200,287 | 2026-01-01 → 2026-04-30 | 12,000 |

Every training window ends before its test year. The stage-1 daily model is walk-forward on the same years.

## 10. Execution costs: pending

No measured execution cost exists yet. Every rupee figure uses the cost model's brokerage, taxes and charges plus
slippage of max(3 bps, half a tick) per fill; the 3 bps is an assumption, not evidence. From Fri 4 Dec 2026: the 09:21
order-book survey (all 219 F&O stocks; ₹1L, ₹2.5L, ₹5L; short and buy; visible-depth coverage, estimated average fill,
spread, slippage against the mid, timestamps — estimates from the visible book, not executions) and the 09:10 shadow
snapshot (Book A's live decision and quotes; also measures live-vs-replay pick differences).

## 11. Remaining limitations

| Limitation | Size | Effect |
|---|---|---|
| Execution costs assumed | Every trade | Section 8: the honest edge disappears at about 15 bps per fill |
| PEL has no 5-minute bars before Jan 2025 | 1,107 stock-days (0.5%) | One delisted stock missing for 2020–2024 |
| ADANIENT, INOXWIND excluded | 2 stocks, whole history | ADANIENT's Jan–Feb 2023 fall is absent; direction unknown |
| 11 market-wide sessions without complete 5-minute data | 1,639 stock-days | Whole days dropped, equally for every stock |
| 5-minute bars only, fills at bar closes | Every trade | Intrabar path and queue position not modelled |
| Monthly F&O lists | Mid-month joiners | Enter from the next list (never early) |
| Raw 5-minute bars across splits and demergers | A few stocks, up to 20 sessions | Rolling overnight features jump once; same as the old panel |
| Live 09:20 pick can differ from the replay | Unknown rate | Measured from 4 Dec by the shadow snapshot |
| Sealed months (May–Nov 2026) | 7 months | Used once on 6 Nov for the earlier sealed test; not reopened |

## 12. Status, files and decisions

Nothing trades. Still running, observation only: watchlists (09:00), news list (09:14), data update (08:10), the frozen
forward test (08:45), the shadow snapshot (09:10) and the order-book survey (09:21).

Preserved: the old panel, its results and every earlier report are unchanged; v2 and v3 are separate datasets.

Files:
- `research/phase1/`: this report, `universe_register.csv` (296 stocks, status and reason), `quality_new_71.json`.
- `research/phase1/lab/`: NOTES.md (the pre-registration and its addenda A–C, each written before the runs it
  covers, with post-hoc extensions marked), every comparison script and result file.
- `research/phase1/server/`: the build, download, quality and audit scripts run on the research server.

Waiting for the owner:
1. Review this report. Phase 2 does not start before approval.
2. Whether v3 becomes the default research dataset (recommended: most complete, audit clean).
3. The execution-cost report follows on its own once the survey has about 20 trading days.

Recommendation (research): positive historical profit is not enough to start Phase 2. Before any strategy work, the
measured execution cost (survey) and the frozen forward test should show whether the time-honest edge survives. Paper
and real money stay OFF; capital preservation comes before the ₹50k monthly aspiration.
