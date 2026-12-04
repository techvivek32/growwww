# Observation period and the January review

Agreed with the owner on 3 Dec 2026. During this period only the following run, all recording-only:
- the 09:21 order-book survey;
- the frozen forward test;
- the 09:10 live-decision snapshot;
- the watchlists and the news list.

Real money and Phase 2 stay OFF.

**Book A paper trading is ON again from 4 Dec 2026, at the owner's explicit instruction.** It is paper only: the
livex session, with the ₹5,000 stop and one re-entry, starting Mon 7 Dec at 09:12. The website executor's real-money
mode stays `off`, and the daily incident check records an incident if that ever changes. The alpha paper book and the
watchlists' picks paper path stay off. Book A paper results are a separate record from the frozen forward test, which
is unchanged.

## Safeguards in force

1. **The alpha paper book stays paused** (`paper_books.active = 0`). Only the manual `paper-start` command can open a
   book. No timer, unit, API route or other module calls it (`tests/test_isolation.py`). The daily incident check
   records an incident if any alpha paper book becomes active, or if the picks paper path is switched on.
2. **Execution isolation.**
   - The research server cannot place orders: its Groww client makes only GET requests, plus one POST for the login
     token.
   - The website's live executor reads only `/live/today` (livex's `livex_days` and `livex_events`).
   - The survey, snapshot, forward test, watchlists, news list and incident check call only livex functions that do not
     write anything. None of them opens a paper trade.
   - The watchlists' paper picks stay off (`PICKS_ON = False`).
   - All of this is checked by `tests/test_isolation.py`.
3. **Dataset integrity.**
   - Lab: `datasets.load()` verifies the recorded checksums before every first use.
   - Server: the incident check re-verifies `data/phase1/lab_old`, `lab_v2` and `lab_v3` every weekday.
   - The files themselves are immutable (`uchg` on the Mac, `chattr +i` on the server). Checksums are in
     `research/phase1/DATASETS.md`.
4. **The forward test stays frozen.** Rules 3d5d963c, code cd527ec7, models 58e1de6b. The tests fail if the rules or
   code change, and the daily incident check records any hash change.
   Deviations are recorded as incidents in `data/incidents/incidents.jsonl` (`incidents-summary` lists them), never
   silently corrected:
   - a missing day record;
   - a run error;
   - a live 09:20 pick that differs from the replay's pick;
   - a missing or incomplete survey.

## What the January review brings

- **Measured execution cost** from the 09:21 survey, for ₹1L, ₹2.5L and ₹5L, short and buy:
  - visible-depth coverage, estimated average fill, spread and slippage against the mid (median, mean, p90);
  - timestamps;
  - the stocks Book A actually picked.

  All of these are estimates from the visible book at one moment, labelled as such. Then Book A's time-honest result
  recomputed at the measured slippage instead of the assumed 3 bps.
- **Forward-test results:**
  - every session's status: traded, not eligible (NIFTY not in a down-trend), or skipped by Book A's regime filter, the
    weekly loss limit or the 8% suspension;
  - net, drawdown in ₹ against the ₹5L book, the worst day and the worst week;
  - the risk events.
- **Skipped signals:** how many eligible days were skipped, and why.
- **Live vs replay:** on how many days the live 09:20 pick (snapshot) differed from the replay's pick, and the P&L
  difference.
- **Every incident** recorded during the period, and every data-quality issue (missing bars or sessions, survey gaps).
- **Market conditions covered:** NIFTY's trend and volatility over the period, and how they compare with the 2022–2026
  history.

## When is the evidence enough

Twenty trading days is a date for the review, not a sufficiency rule.
- **Survey.** About 20 sessions give a large cost sample: 219 stocks × 3 sizes × 2 sides a day. It measures only the
  09:21 entry moment, not the 10:15 or 15:15 exits.
- **Forward test.** It trades only on NIFTY down-trend days, so 20 sessions may hold few or no trades. The review
  states the actual number of eligible days and trades, and the conditions they cover. The owner's approval
  conditions for paper forward testing (2 Dec 2026) include at least 100 trades, profit factor above 1.30, positive
  expectancy and a maximum drawdown within 8%. With fewer trades than that, the forward result is reported as
  inconclusive, not as evidence for or against the strategy. The observation period continues until the evidence is
  sufficient, or the owner decides otherwise.
