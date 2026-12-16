# Paper-trading journal

One entry per live session: what the rule did, what the market did, what we learned. Numbers are on the ₹5 lakh book, after
Groww charges and slippage. A lesson here changes the rules ONLY after it has been tested in the lab (`exp/search`,
walk-forward); the live book trades the tested rule, not yesterday's hindsight.

## Standing lessons

1. **One decider.** Two copies of the 09:20 decision ran concurrently on 19 Nov (session loop + a leftover timer) and
   disagreed. Only `livex-session` decides now. Never install a second decide/flip timer.
2. **Fetch the current session from the range endpoint.** The backtesting endpoint lagged the 09:15 bar by five minutes
   on 19 Nov, so the pick landed at 09:25. Fixed in `live.fetch_today`.
3. **The market stop is a risk control, not a profit rule.** It will sometimes cover a short that would have worked
   (19 Nov PAYTM). It exists because, on days when the average stock is up 0.5%+ by mid-morning, lone shorts are squeezed
   far more often than not. Judge it over months, never on one day.
4. **The 10:15 flip earns its keep on trending mornings** (19 Nov MARUTI +1.85% in five hours). It loses small on
   false starts (17 Nov PNB −₹3,306). Keep both facts in view.
5. **A fixed 0.5% per-stock stop is noise-driven.** 16 Nov: stopped out by a 0.5% wiggle, then the stock fell 2%.
   Book B stays as the live test of that rule; the backtest says it halves the result.
6. **Close picks are fragile.** The top three scores are often within 0.4 z of each other; a different data copy or a
   different first-bar subset flips the pick (18 Nov LAURUSLABS vs KAYNES). One production data source, one decider.
7. **Expectation discipline.** Four green days in a row (+6.1% of the book) is above the 5–6%/month the backtest
   supports. Losing days of −2% to −6% and months of −10% exist in the history; plan for them.

## Sessions

### Mon 16 Nov · Book A +₹8,491 (+1.70%) · Book B −₹2,863
- Short DATAPATTNS 117 × ₹4,255.72 at 09:20 (late replay from the Mac; the decision used only 09:20 data). No flip
  (median stock −0.12% since the open). Covered at 15:15, ₹4,181.25.
- Book B's 0.5% stop (₹4,277) was touched by the 09:30 bar high (₹4,278) before the stock fell 2%.
- Market: flat-to-down morning; the short rule's natural day.

### Tue 17 Nov · Book A +₹9,724 (+1.95%) · Book B +₹10,159
- Short KALYANKJIL 702 × ₹711.54. It fell fast (−3% by 09:40). 10:15 flip fired (strong median since the open): short
  covered at ₹692.66 (+₹13,031), long PNB 3,315 × ₹150.79 → ₹149.86 at 15:15 (−₹3,306).
- Lesson: the flip's cover banked the short's gain; its long leg was a false start. Net still +1.95%.

### Wed 18 Nov · Book A +₹4,059 (+0.81%) · Book B +₹4,059
- Short LAURUSLABS 212 × ₹2,350.29 (replayed from bars after the close). No flip (median −0.30%). Covered 15:15 at
  ₹2,330.10. Stops never touched.
- The server's data copy would have picked KAYNES (−₹176): the two were nearly tied. Lesson 6.

### Thu 19 Nov · Book A +₹8,411 (+1.68%) · Book B +₹4,698 — first fully live server day
- NIFTY +1.2%; the average stock +1.1% from 09:20 (peak +1.28%). A trend-up day.
- Short PAYTM 281 × ₹1,773.27 at 09:20 (decided 09:25: data lag, lesson 2). Market stop fired 09:50 (+0.63%):
  covered at ₹1,774.13, −₹466. PAYTM later fell to ₹1,724 at 15:15; holding would have made about +₹13,800. Lesson 3.
- 10:15 flip: long MARUTI 37 × ₹13,303.99 → ₹13,549.93 at 15:15, +₹8,877. The day's winner. Lesson 4.
- Duplicate decision: a second decide() picked POLICYBZR for Book B; stopped out 09:40, −₹3,624. Lesson 1. Fixed.
- Running: Book A +₹30,700 (+6.14%), 4/4 days positive; Book B +₹16,054 (+3.21%).

### Fri 20 Nov · Book A +₹18,388 (+3.68%) · Book B −₹5,826 — first fully clean live day
- Pick at 09:20:42 (the data-lag fix held), one decider. NIFTY +1.6% (25,368 → 25,785), BANKNIFTY +3.2%: a bank-led
  rally day; the average stock +1.0% from 09:20 by the close.
- Short TATASTEEL 2,860 × ₹174.81. It drifted up; the market stop was not reached by 10:15 (+0.3%), the flip fired
  (median +0.30% since the open) and covered at ₹175.90: −₹3,356.
- Flip long INDUSINDBK 523 × ₹955.69 → ₹997.70 at 15:15 (+4.4%): +₹21,744. The day's winner, second day running
  that the flip leg carried the book on a trending morning.
- Book B: both legs stopped by 0.5% wiggles (TATASTEEL 10:11, INDUSINDBK 10:17, both before the real moves): −₹5,826.
  Lesson 5 again: the tight stop exits exactly where the trend is about to start.
- Week 1: Book A +₹49,088 (+9.8%), 5/5 days; Book B +₹10,228 (+2.0%). Far above the backtest's average week; do not
  extrapolate (lesson 7).

### Mon 23 Nov · skipped (regime: Monday + top-20% NIFTY gap) · ₹0 both books
- NIFTY gapped up to 25,929 and sold off all morning. The skipped pick (TATASTEEL, −4.42) fell 1.8% by 10:00: today the
  filter cost a likely gain. Over 2023–26 the filter leaves the per-month figure unchanged (8.75% vs 8.71%) and cuts the
  worst month from −17.5% to −12.5%; judged over months, not days. Kalyan Jewellers, the #3 short candidate, rose 3.8%.
- Idea from the user (NSE top gainers/losers): on the 500-stock panel, yesterday's top-20 gainers continue +42 bps
  09:20→15:15 the next day (44% win, skewed by big winners); today's top gap-ups fade −20 bps; first-5-min top gainers
  lose −11 bps after 09:20. Worth a proper walk-forward test as a LONG rule; not live.
- Wider universe (Nifty 500, top-500 by turnover): base model K=3 9.38%/month vs 3.14% on the 150 F&O names. Needs
  liquidity slippage, the full rule and leak tests before any change to the live book.

### Wed 25 Nov · Book A: short LAURUSLABS, reversed by the admin at 10:51 (paper)
- Decided 09:20: SHORT LAURUSLABS 210 × ₹2,379.89 (regime: gap top-20% but not Monday, no skip). Market median −0.40% at
  10:15 → no flip. The stock rose against the market (+1.3% by 10:30).
- 10:51 the admin ordered the short reversed into a long of the same stock ("short mathi long switch"). Recorded as
  `admin_reverse` (bar 19, ₹2,414); settle prices the short's exit and an `admin_long` leg from it. Outside the tested
  rule; the day's figure is the admin's, not the rule's.
- Test run the same day (`exp/search/reverse_test.py`, 885 sessions 2023-01..2026-10, live rule as baseline):
  per-stock stop-and-REVERSE into the same stock is the worst variant at every level (0.5%: −3.1%/month dev,
  −4.8% sealed; 1%: +0.3% / +0.5%); reverse into the top gainer is no better out of sample; cover-only is the
  only one close to the rule, and only at 2% (dev 6.95% vs 7.46%, sealed 6.36% vs 8.08%, worst month −10.4% vs
  −18.9%). Lesson 5 holds for reversals too: the short's adverse move is mostly noise, and buying it buys the noise.
- Short-leg record so far: 16 Nov +₹8,491, 17 Nov +₹13,031, 18 Nov +₹4,059, 19 Nov −₹466, 20 Nov −₹3,356,
  25 Nov about −₹7,200 (reversed): 3 wins, 3 losses, net about +₹14,500 on the short legs; +₹30,600 on the flip longs.
- New: Active book (`active.py`, the admin's all-day scan-and-rotate idea, paper) from 10:30; Exit buttons and a
  per-second live strip on the paper page; manual trades through the API.
- Rule change from Thu 26 Nov (the admin's instruction, "short loss ma hoy ane stock upar jay to long ma switch"):
  reversal rule in Book A: at a 5-minute close, short ≥ 2% against AND stock above VWAP AND average stock since 09:20
  ≥ 0 → cover, buy the same stock to 15:15. Chosen as the least costly form of the instruction
  (`exp/search/reverse_cond.py`, 885 sessions): 6.89%/month vs 7.46% plain, worst month −12.5% vs −18.9%, sealed
  7.42% vs 8.08%, fires on 14% of sessions. The 1% / 1.5% / no-condition forms lose 2–4%/month. Today's LAURUSLABS
  case would NOT have triggered it (stock +1.35% against at 10:30 with the market at −0.31%).
- Buttons added to the Live now card: Cover short / Reverse to long (the admin's hand, recorded as `admin_reverse`
  with who=admin; the rule records who=rule).
- Withdrawn the same day, at the admin's request ("Book A tari rite, je add karvanu kidhu e kaadhi nakh"): the 2%
  reversal rule and the Cover / Reverse buttons. Book A runs exactly as tested from 26 Nov. The 25 Nov record stays
  as it happened (admin reversal, admin sell), about −₹9,000.
- 25 Nov settled (re-settled with the admin legs): short LAURUSLABS 2,379.89 → 2,414.72 at 10:51 (admin) −₹7,540;
  admin long 2,414.72 → 2,406.18 at 11:44 (admin) −₹1,992; admin re-short 2,410.78 (11:53) → 2,448.73 at 15:15
  −₹8,081. Book A day −₹17,613 (−3.5%), all three legs the admin's. The stock closed +2.9% on a day the average
  stock was flat: a stock-specific squeeze; the rule's own path (hold to 15:15) would have been about −₹14,500.
  Active book (the admin's scan-and-rotate idea, first day): OFSS −₹308, WOCKPHARMA −₹2,611, MRPL +₹7,374,
  CHENNPETRO +₹14,378 = +₹18,833; manual long LAURUSLABS +₹659. Day total across books about +₹1,900.
  Running Book A: +₹31,460 (+6.3%), 6 traded sessions, 1 skip, 5 wins / 1 loss.
- Admin asked: Day logs page (one session per page), paper page cut to tiles + Live now (whole day's marks, settled
  state) + paginated day-by-day with active/manual trades and a total column.


### Wed 16 Dec · Exit button on the live paper strip (the owner's request)
- Every open paper row (Book A, manual) has an Exit button for the admin: it closes the trade at the live price after a
  confirm. Book A: the 09:20 short is recorded as `admin_reverse` (mode cover), the 10:15 flip's long as the new event
  `admin_close_flip`; settle prices the leg from it. After a hand exit Book A takes nothing more that day.
- Events only: the day row and `/live/today`, which the real-money executor reads, are the same with or without it.
