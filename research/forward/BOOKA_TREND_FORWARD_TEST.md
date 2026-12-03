# FROZEN — Forward test: Book A only when NIFTY is in a down-trend

Approved by the owner on 3 Dec 2026 ("Option 2 – Paper Forward Testing"). Frozen before the first observed session.
Nothing in this file may change during the test. A change ends this test, and a new test starts under a new version.
The version of each record is the sha256 of this file, of `mnha_research/forward.py`, and of the model file.

## What this is
A forward observation, not trading. No order is placed, real or on paper, and no paper position is opened. Each weekday
at 08:45 IST, the box replays the previous completed session from stored market data with the frozen rules below. It
records what they would have done, every eligible signal including those that would have been skipped, and keeps a
running report. Real-money execution, Book A's paper book and the picks' paper trades all stay OFF.

## Period
From the session of **Fri 4 Dec 2026** for **at least 6 months**, and until **at least 100 completed eligible trades
(legs)**; extended as needed. At the expected rate (about 88 legs a year in the backtest), 100 legs takes about
13-14 months. No parameter is optimised during the test.

## Frozen rules
1. **Eligibility (the trend filter).**
   - On session D, use NIFTY's daily closes up to D−1.
   - Compute EMA9 and EMA20 as exponential moving averages with span 9 and 20 (`ewm(span, adjust=False)`) over the full
     stored history up to D−1.
   - D is ELIGIBLE iff close(D−1) < EMA20(D−1) AND EMA9(D−1) < EMA20(D−1). Otherwise there is no trade (recorded as not
     eligible).
2. **Book A's pick.** Book A's 09:20 decision exactly as the live code makes it (`livex.replay` steps), with the 2026
   models (`data/models/livex_2026.joblib`, frozen for the whole test, with no yearly retraining):
   - the 2026 score of every candidate;
   - SHORT the lowest score;
   - Book A's own regime skip still applies. A skip day is recorded as eligible but skipped.
   - The decision is computed the next morning from the STORED (final) data of the session. On some days this can
     differ from a live 09:20 decision: on 2 Dec 2026 the replay picked KALYANKJIL, while the live session had shorted
     PAYTM. This is a known limitation of the method.
3. **The trade.** ₹5,00,000 notional per leg (qty = floor(₹5,00,000 / entry)), with this sequence:
   - Entry at the close of the 09:15-09:20 bar, minus slippage.
   - **Stop:** the leg is closed when it is ₹5,000 down (entry + ₹5,000 / qty for a short), checked on bar highs; a gap
     through it fills at the bar's open.
   - **Market stop:** covered at a bar's close once the average candidate stock is up ≥ 0.5% since 09:20.
   - **10:15 check:** if the median candidate is up > 0.25% since the open at 10:15, the short is COVERED at the 10:15
     close. There is no flip long: this test is short-only.
   - **Re-entry:** after the ₹5,000 stop, the next-ranked stock (the second-lowest score with bars) is shorted ONCE at
     that bar's close, with the same stops, to the same end. It is taken only while the average candidate is not up
     since 09:20 and the day's realised loss is above −₹7,500.
   - **Square-off:** 15:15 close.
4. **Risk engine (capital ₹5,00,000):**
   - no new leg once the day's realised P&L ≤ −₹7,500;
   - no trading for the rest of the ISO week once the week's P&L ≤ −₹15,000;
   - once equity is 8% below its peak, trading is suspended for the rest of the calendar month, and the peak resets at
     the next month;
   - at most 3 open legs.
5. **Costs.**
   - Lab costs (`costs.trade_costs`, intraday: brokerage, STT, exchange, SEBI, stamp, GST).
   - Slippage on every fill = max(3 bps, half the exchange tick) of the price.
6. **Comparison.** Original Book A on every session, as tested before (₹5L, no ₹ stop, flip long, no trend filter, no
   risk engine), via `livex.price_day`.

## Recorded for every session
- eligibility with the NIFTY values;
- Book A's pick, its score and the regime flags;
- each leg: entry and exit with the bar and the time, reason, qty, gross, slippage ₹, charges ₹, net, MAE, MFE;
- every risk-limit event, and the skip reasons;
- equity, peak and drawdown;
- the original Book A legs.

## Report (cumulative, daily)
- **Performance:** legs, win rate, profit factor, net P&L, expectancy, average win and loss, max drawdown on ₹5L,
  worst day.
- **Uncertainty:** bootstrap 95% intervals for the expectancy and the profit factor (5,000 resamples of the legs) and
  the t-statistic of the mean.
- **Slippage:** net at 2× and 3× slippage.
- **Regime coverage:** months covered, and eligible days by NIFTY 20-day return and by NIFTY 20-day volatility (terciles
  of the 2021-2026 history).
- **Comparison:** against original Book A over the same sessions.
- **Separate research views** (not rules):
  - the pick's opening gap (gap920 bucket);
  - the pick's first-bar relative volume;
  - point-in-time selection: the candidate list is the one made that day, so it is point-in-time by construction.

## Approval criteria (owner's; all must pass at the end)
1. Profit factor > 1.30.
2. Net expectancy > 0 after costs, AND the bootstrap 95% lower bound of the expectancy > 0.
3. Maximum drawdown within 8% of ₹5,00,000.
4. Slippage: net > 0 at 2× slippage.
5. At least 100 completed eligible legs AND at least 6 months of observation.
6. Regime coverage:
   - legs in at least 6 distinct months;
   - no single month > 30% of the net profit;
   - eligible days in at least two of the three volatility terciles.
7. Live execution disabled throughout.

If any criterion fails, the strategy is rejected and research continues. Nothing trades until the owner approves a
validated strategy explicitly.
