"""The morning NEWS AGENT (the owner's instruction, 7 Dec 2026): between 08:00 and 09:00 IST it reads the owner's news and
market pages, links what it finds to the F&O stocks Book A trades and to their sectors, and at 09:00 leaves one file a day,
data/news_agent/<date>.json, that the paper session (livex.decide) and the self-learning engine (learn.py) read.
Paper only: nothing here trades. A news signal changes paper trades only once the learner has found, out of sample, that a
rule built on it adds profit (learn.py's gate); the earlier pre-registered test of pre-open news (exp/news, 97k stories)
found that buying good news lost money and that no news overlay beat Book A, so the evidence has to come first.

Sources (the owner's list; each robots.txt allows these pages; one polite request per page per run):
  moneycontrol  volume shockers, most active (last session's table), bulk/block/insider deals, bank and stock news
  economictimes broker recommendations: overview, high upside, high downside (average target vs price, buy/sell/hold)
  businesstoday pre-open company stories (news.py), the source the history of news (2021 on) comes from
Not read: business-standard.com answers automated readers with 403 (robots.txt too); economictimes' chart patterns hide the
stock names behind a subscription.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.request

from . import config, news
from .news_terms import score

DIR = config.DATA / "news_agent"
UA = news.UA
SOURCES = [
    ("mc_volume_shockers", "https://www.moneycontrol.com/stocks/market-stats/volume-shockers-nse/", "mc_stats"),
    ("mc_most_active", "https://www.moneycontrol.com/stocks/market-stats/most-active-stocks-nse/", "mc_stats"),
    ("mc_stock_deals", "https://www.moneycontrol.com/markets/stock-deals/", "mc_deals"),
    ("mc_news_banks", "https://www.moneycontrol.com/news/business/banks/", "mc_news"),
    ("mc_news_stocks", "https://www.moneycontrol.com/news/business/stocks/", "mc_news"),
    ("et_recos_overview", "https://economictimes.indiatimes.com/markets/stock-recos/overview", "et_recos"),
    ("et_recos_highupside", "https://economictimes.indiatimes.com/markets/stock-recos/highupside", "et_recos"),
    ("et_recos_highdownside", "https://economictimes.indiatimes.com/markets/stock-recos/highdownside", "et_recos"),
]
# Sector words in headlines and in moneycontrol's industry slugs, to one short sector name.
SECTORS = {
    "bank": ["bank", "banks", "banking", "lender", "lenders", "nbfc", "rbi", "finance-investments", "finance-housing"],
    "it": ["it-stocks", "infotech", "software", "computers-software", "it-services", "tech-stocks"],
    "pharma": ["pharma", "pharmaceuticals", "drug", "drugmaker", "usfda", "hospital", "healthcare"],
    "auto": ["auto", "automobile", "car-sales", "two-wheeler", "auto-cars-jeeps", "auto-ancillaries", "tyres"],
    "metal": ["steel", "metal", "metals", "aluminium", "copper", "zinc", "ironsteel", "mining"],
    "oil_gas": ["crude", "oil", "gas", "opec", "refineries", "oil-drilling-and-exploration"],
    "fmcg": ["fmcg", "personal-care", "food-processing", "consumer-goods"],
    "realty": ["realty", "real-estate", "construction-real-estate", "housing"],
    "power": ["power", "electricity", "renewable", "power-generation-distribution", "solar"],
    "telecom": ["telecom", "telecommunications-service", "tariff-hike"],
    "cement": ["cement", "cement-major", "cement-mini"],
    "defence": ["defence", "aerospace-defence", "shipbuilding"],
    "infra": ["infrastructure", "infra", "engineering", "capital-goods"],
}


def _ist_now() -> dt.datetime:
    return dt.datetime.utcfromtimestamp(time.time() + config.IST_OFFSET_S)


def _get(url: str, tries: int = 2) -> str:
    err = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3 * (k + 1))
    raise RuntimeError(f"{url}: {err}")


def slugify(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (text or "").lower())).strip("-")


def to_symbol(name: str) -> str | None:
    """A company name to the one F&O stock whose news aliases it matches (news.link), else None."""
    hits = news.link(slugify(name))
    return hits[0] if len(hits) == 1 else None


def sector_of_text(slug: str) -> list[str]:
    s = f"-{slug}-"
    return [k for k, words in SECTORS.items() if any(f"-{w}-" in s for w in words)]


def sector_of_industry(industry: str) -> list[str]:
    """moneycontrol's industry slugs run words together ("it-servicesconsulting", "ironsteel"): match by substring."""
    s = slugify(industry)
    return [k for k, words in SECTORS.items() if any(w in s for w in words if len(w) > 3)]


def _num(x) -> float | None:
    try:
        return float(str(x).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _next_data(html: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else {}


def _lists(o, want: tuple[str, ...]):
    """Every list of dicts in a JSON tree whose rows carry one of the `want` keys."""
    if isinstance(o, dict):
        for v in o.values():
            yield from _lists(v, want)
    elif isinstance(o, list):
        if o and isinstance(o[0], dict) and any(k in o[0] for k in want):
            yield o
        for v in o:
            yield from _lists(v, want)


# ------------------------------------------------------------------ parsers (one per page layout)
def parse_mc_stats(html: str) -> list[dict]:
    out, seen = [], set()
    for rows in _lists(_next_data(html).get("props", {}), ("stockName",)):
        for r in rows:
            key = r.get("scId") or r.get("stockName")
            if not r.get("stockName") or key in seen:
                continue
            seen.add(key)
            slug = r.get("slug") or ""
            out.append({"name": r["stockName"], "mc_id": r.get("scId"), "industry": slug.split("/")[0] if "/" in slug else None,
                        "company_slug": slug.split("/")[1] if slug.count("/") >= 2 else None, "pct": _num(r.get("perChange")),
                        "price": _num(r.get("currentPrice")), "prev_close": _num(r.get("prevClose")),
                        "volume": _num(next((r[k] for k in r if "volume" in k.lower() and r[k] not in (None, "")), None))})
    return out


def parse_mc_deals(html: str) -> list[dict]:
    out, seen = [], set()
    for rows in _lists(_next_data(html).get("props", {}), ("deal_type", "dealType")):
        for r in rows:
            k = r.get("ds_id") or (r.get("symbol"), r.get("deal_date"), r.get("boughtBy"))
            if k in seen:
                continue
            seen.add(k)
            out.append({"symbol": r.get("symbol") if (r.get("exchange") or "").upper() == "NSE" else None, "name": r.get("sc_comp") or r.get("stockName"),
                        "sector": r.get("sector"), "action": r.get("action"), "deal_type": r.get("deal_type") or r.get("dealType"),
                        "date": r.get("deal_date"), "who": r.get("boughtBy"), "qty": _num(r.get("quantity")), "price": _num(r.get("deal_price"))})
    return out


def parse_mc_news(html: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<li class="clearfix" id="newslist-\d+".*?</li>', html, re.S):
        item = m.group(0)
        t = re.search(r'title="([^"]+)"', item)
        u = re.search(r'href="(https://www\.moneycontrol\.com/news/[^"]+)"', item)
        p = re.findall(r"<p[^>]*>(.*?)</p>", item, re.S)
        if t and u:
            out.append({"title": re.sub(r"&amp;", "&", t.group(1)).strip(), "url": u.group(1),
                        "summary": re.sub(r"<[^>]+>|\s+", " ", p[0]).strip()[:400] if p else ""})
    return out


def parse_et_recos(html: str) -> list[dict]:
    out = []
    heads = list(re.finditer(r'<h2[^>]*>\s*<a[^>]*href="(/[^"]*/stocks/companyid-\d+\.cms)"[^>]*>([^<]{2,120})</a>', html))
    for i, h in enumerate(heads):
        block = re.sub(r"<[^>]+>", " ", html[h.end(): heads[i + 1].start() if i + 1 < len(heads) else h.end() + 3000])
        num = lambda lab: _num((re.search(lab + r"\s*:?\s*([\d,]+(?:\.\d+)?)", block) or [None, None])[1])  # noqa: E731
        tgt, px = num(r"Avg\.\s*Target"), num(r"Current\s*Price")
        out.append({"name": re.sub(r"&amp;", "&", h.group(2)).strip(), "company_slug": h.group(1).strip("/").split("/")[0],
                    "avg_target": tgt, "price": px, "buy": num("Buy"), "sell": num("Sell"), "hold": num("Hold"),
                    "upside": round(tgt / px - 1, 4) if tgt and px else None})
    return out


PARSERS = {"mc_stats": parse_mc_stats, "mc_deals": parse_mc_deals, "mc_news": parse_mc_news, "et_recos": parse_et_recos}


# ------------------------------------------------------------------ the morning run
def _seen_urls(today: dt.date, days: int = 4) -> set[str]:
    """Headlines already read on earlier days: a news page shows them again, but they are not this morning's news."""
    seen = set()
    for k in range(1, days + 1):
        f = DIR / f"{(today - dt.timedelta(days=k)).isoformat()}.json"
        if f.exists():
            try:
                seen |= {n["url"] for n in json.loads(f.read_text()).get("headlines", [])}
            except (OSError, ValueError, KeyError):
                pass
    return seen


def _sector_map() -> dict[str, str]:
    f = DIR / "sectors.json"
    return json.loads(f.read_text()) if f.exists() else {}


def collect(now: dt.datetime | None = None, fetch=_get) -> dict:
    """Read every source, link to stocks and sectors, score, and write today's file. Safe to run more than once a morning:
    the last run before 09:00 is the one the 09:20 decision reads."""
    now = now or _ist_now()
    today = now.date()
    DIR.mkdir(parents=True, exist_ok=True)
    raw, status = {}, {}
    for name, url, kind in SOURCES:
        try:
            rows = PARSERS[kind](fetch(url))
            raw[name] = rows
            status[name] = {"ok": True, "rows": len(rows)}
        except Exception as e:  # noqa: BLE001  one failing page never stops the others
            raw[name], status[name] = [], {"ok": False, "error": str(e)[:200]}
        time.sleep(2)
    # Business Today's pre-open stories (the source with history since 2021)
    try:
        prev = today - dt.timedelta(days=3 if today.weekday() == 0 else 1)
        bt = news.stories(f"{prev.isoformat()}T15:30:00", now.strftime("%Y-%m-%dT%H:%M:%S"))
        status["bt_preopen"] = {"ok": True, "rows": len(bt)}
    except Exception as e:  # noqa: BLE001
        bt, status["bt_preopen"] = [], {"ok": False, "error": str(e)[:200]}
    sectors = _sector_map()
    stocks: dict[str, dict] = {}

    def st(sym: str) -> dict:
        return stocks.setdefault(sym, {"news": [], "news_score": 0, "reco": None, "deals": [], "volume_shock": None, "most_active": None})

    for kind in ("mc_volume_shockers", "mc_most_active"):
        for r in raw.get(kind, []):
            sym = to_symbol(r["name"]) or (to_symbol(r["company_slug"]) if r.get("company_slug") else None)
            if not sym:
                continue
            st(sym)["volume_shock" if kind == "mc_volume_shockers" else "most_active"] = {"pct": r["pct"], "price": r["price"]}
            if r.get("industry"):
                sec = sector_of_industry(r["industry"])
                if sec:
                    sectors[sym] = sec[0]
    for r in raw.get("mc_stock_deals", []):
        sym = r["symbol"] if r["symbol"] and news.link(slugify(r["symbol"])) == [r["symbol"]] else (to_symbol(r["name"] or "") if r.get("name") else None)
        sym = sym or r.get("symbol")
        if sym:
            st(sym)["deals"].append({k: r[k] for k in ("action", "deal_type", "date", "who", "qty", "price")})
            sec = sector_of_industry(r.get("sector") or "")
            if sec:
                sectors.setdefault(sym, sec[0])
    for kind in ("et_recos_overview", "et_recos_highupside", "et_recos_highdownside"):
        for r in raw.get(kind, []):
            sym = to_symbol(r["name"]) or to_symbol(r["company_slug"])
            if sym and r.get("upside") is not None:
                st(sym)["reco"] = {k: r[k] for k in ("avg_target", "price", "upside", "buy", "sell", "hold")} | {"list": kind}
    seen = _seen_urls(today)
    headlines, sector_scores = [], {}
    for kind in ("mc_news_banks", "mc_news_stocks"):
        for r in raw.get(kind, []):
            if r["url"] in seen:
                continue
            slug = slugify(r["title"])
            sc = score(slug)
            syms = news.link(slug)
            headlines.append({"source": kind, "title": r["title"], "url": r["url"], "score": sc, "symbols": syms})
            for s in syms[:news.MAX_SYMS] if len(syms) <= news.MAX_SYMS else []:
                st(s)["news"].append(r["title"])
                st(s)["news_score"] += sc
            for sec in sector_of_text(slug) + (["bank"] if kind == "mc_news_banks" else []):
                sector_scores[sec] = sector_scores.get(sec, 0) + sc
    for s in bt:
        slug, sc, syms = s["slug"], s["score"], s["stocks"]
        headlines.append({"source": "bt_preopen", "title": slug.replace("-", " "), "url": s.get("url"), "at": s.get("at"), "score": sc, "symbols": syms})
        if len(syms) <= news.MAX_SYMS:
            for sym in syms:
                st(sym)["news"].append(slug.replace("-", " "))
                st(sym)["news_score"] += sc
        for sec in sector_of_text(slug):
            sector_scores[sec] = sector_scores.get(sec, 0) + sc
    for sym, v in stocks.items():
        v["sector"] = sectors.get(sym)
        v["sector_score"] = sector_scores.get(v["sector"], 0) if v["sector"] else 0
    rec = {"date": today.isoformat(), "written_at": now.isoformat(timespec="seconds") + " IST", "sources": status,
           "stocks": stocks, "sectors": sector_scores, "headlines": headlines,
           "market_news_score": sum(h["score"] for h in headlines)}
    (DIR / "sectors.json").write_text(json.dumps(sectors, indent=0, sort_keys=True))
    f = DIR / f"{today.isoformat()}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, default=str))
    tmp.replace(f)
    return {"date": rec["date"], "sources": {k: (v["rows"] if v["ok"] else "FAILED") for k, v in status.items()},
            "stocks_with_signals": len(stocks), "headlines": len(headlines), "sectors": sector_scores}


def today_features(day_iso: str) -> dict[str, dict]:
    """Per stock, the morning's news features for a decision (empty when the agent has no file for that day)."""
    f = DIR / f"{day_iso}.json"
    if not f.exists():
        return {}
    try:
        stocks = json.loads(f.read_text()).get("stocks", {})
    except (OSError, ValueError):
        return {}
    out = {}
    for sym, v in stocks.items():
        buys = [d for d in v.get("deals", []) if (d.get("action") or "").lower() == "buy" and (d.get("deal_type") or "").lower() in ("bulk", "block")]
        out[sym] = {"news_score": v.get("news_score", 0), "reco_upside": (v.get("reco") or {}).get("upside"),
                    "deal_buy": bool(buys), "sector_score": v.get("sector_score", 0)}
    return out
