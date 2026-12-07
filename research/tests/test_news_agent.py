"""The morning news agent: page parsers, linking to F&O stocks, the day's file, and how Book A's guards read it."""
import datetime as dt
import json

import numpy as np
import pandas as pd

from mnha_research import learn, livex, news, news_agent as na

NEXT = '<script id="__NEXT_DATA__" type="application/json">{}</script>'
STATS = NEXT.format(json.dumps({"props": {"pageProps": {"marketStatsData": {"marketStatsOverviewData": {"list": [
    {"scId": "TIS", "stockName": "Tata Steel", "slug": "ironsteel/tatasteel/TIS", "perChange": "2.50%", "currentPrice": "162.50",
     "prevClose": "158.54", "volume": "1000"}]}}}}}))
DEALS = NEXT.format(json.dumps({"props": {"pageProps": {"data": {"topWeeklyDealsData": {"topDeal": [
    {"ds_id": 1, "symbol": "TATASTEEL", "exchange": "NSE", "sc_comp": "Tata Steel", "sector": "Steel", "action": "Buy",
     "deal_type": "block", "deal_date": "2026-12-04", "boughtBy": "a fund", "quantity": "100", "deal_price": "160"}]}}}}}))
NEWS = ('<ul><li class="clearfix" id="newslist-0"><a href="https://www.moneycontrol.com/news/business/stocks/tata-steel-shares-jump-123.html" '
        'title="Tata Steel shares jump after strong results"></a><p>Tata Steel rose.</p></li></ul>')
RECOS = ('<h2><a href="/tata-steel-ltd/stocks/companyid-12902.cms">Tata Steel</a></h2><div>Avg. Target</div><div>200</div>'
         '<div>Current Price</div><div>160</div><div>Buy:</div><div>3</div><div>Sell:</div><div>0</div><div>Hold:</div><div>1</div>')


def test_parsers_read_each_page_layout():
    r = na.parse_mc_stats(STATS)[0]
    assert r["name"] == "Tata Steel" and r["pct"] == 2.5 and r["industry"] == "ironsteel"
    d = na.parse_mc_deals(DEALS)[0]
    assert d["symbol"] == "TATASTEEL" and d["action"] == "Buy" and d["deal_type"] == "block"
    n = na.parse_mc_news(NEWS)[0]
    assert n["title"].startswith("Tata Steel shares jump") and n["url"].endswith("123.html")
    e = na.parse_et_recos(RECOS)[0]
    assert e["avg_target"] == 200 and e["price"] == 160 and abs(e["upside"] - 0.25) < 1e-9 and e["buy"] == 3
    assert na.sector_of_industry("ironsteel") == ["metal"] and na.sector_of_industry("it-servicesconsulting") == ["it"]


def test_collect_links_stocks_and_writes_the_day_file(tmp_path, monkeypatch):
    monkeypatch.setattr(na, "DIR", tmp_path)
    monkeypatch.setattr(na.time, "sleep", lambda s: None)
    monkeypatch.setattr(news, "stories", lambda lo, hi, fetch=None: [])
    page = {"mc_stats": STATS, "mc_deals": DEALS, "mc_news": NEWS, "et_recos": RECOS}
    kind = {u: k for _, u, k in na.SOURCES}
    out = na.collect(dt.datetime(2026, 12, 8, 8, 30), fetch=lambda u: page[kind[u]])
    assert all(v != "FAILED" for v in out["sources"].values())
    f = na.today_features("2026-12-08")["TATASTEEL"]
    assert f["news_score"] > 0 and abs(f["reco_upside"] - 0.25) < 1e-9 and f["deal_buy"] is True and f["sector_score"] >= 0
    # the next morning, yesterday's headline is not news again
    out2 = na.collect(dt.datetime(2026, 12, 9, 8, 30), fetch=lambda u: page[kind[u]])
    assert na.today_features("2026-12-09")["TATASTEEL"]["news_score"] == 0 and out2["headlines"] == 0


def test_news_guards_read_the_pick_features():
    df = pd.DataFrame({"symbol": ["A", "B"], "score": [-2.0, 1.0], "news_score": [2, 0], "reco_upside": [0.3, None],
                       "deal_buy": [True, False], "sector_score": [3, 0]})
    assert [livex.guard_hit(g, df) for g in ("news_good", "reco_up", "deal_buy", "sector_good")] == ["news_good", "reco_up", "deal_buy", "sector_good"]
    df.loc[0, ["news_score", "reco_upside", "deal_buy", "sector_score"]] = [0, 0.05, False, 0]
    assert all(livex.guard_hit(g, df) is None for g in ("news_good", "reco_up", "deal_buy", "sector_good"))


def test_agent_only_guards_wait_for_40_sessions_of_data():
    learn._AGENT_SESSIONS["n"] = 10
    combos, sel = learn.all_combos(), learn.selectable()
    assert not any(sel[j] for j, c in enumerate(combos) if c["guard"] in learn.AGENT_GUARDS)
    assert any(sel[j] for j, c in enumerate(combos) if c["guard"] == "news_good")  # has Business Today history
    learn._AGENT_SESSIONS["n"] = 40
    assert any(learn.selectable()[j] for j, c in enumerate(combos) if c["guard"] == "reco_up")
    learn._AGENT_SESSIONS["n"] = 0
