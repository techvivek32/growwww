/* eslint-disable @typescript-eslint/no-require-imports -- a plain Node (CommonJS) script */
/* Stock-alert tests (src/lib/tradeAlerts.ts): `npm run test:alerts`. Transpiles the real source with the project's
 * TypeScript, stubs the notifications, writes only to a temporary directory. */
const ts = require("typescript");
const fs = require("fs");
const os = require("os");
const path = require("path");
const assert = require("assert/strict");

const root = path.resolve(process.argv[2] || ".");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ta-test-"));
process.env.TRADE_ALERTS_FILE = path.join(tmp, "trade-alerts.json");
const sent = [];
function load(file, stubs) {
  const src = fs.readFileSync(path.join(root, file), "utf8");
  const out = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true } }).outputText;
  const m = { exports: {} };
  const req = (id) => {
    if (Object.prototype.hasOwnProperty.call(stubs, id)) return stubs[id];
    if (id.startsWith("node:")) return require(id);
    throw new Error(`${file}: unstubbed import ${id}`);
  };
  new Function("require", "module", "exports", out)(req, m, m.exports);
  return m.exports;
}
const A = load("src/lib/tradeAlerts.ts", { "server-only": {}, "@/lib/notifications": { notifyAdmin: async (n) => void sent.push(n) } });

const at = (hhmm, date = "2026-11-30") => Date.parse(`${date}T${hhmm}:00+05:30`);
const base = 500000;
const lt = (o = {}) => ({ as_of: 0, day: 0, date: "2026-11-30", minute: 0, status: "decided", skip: false, pick: "ANGELONE", pick_px: 363.8,
  decided_at: at("09:20") / 1000 + 45, late: false, flip: null, mstop: null, mstop_check: null, has_watcher: true, settled_at: null,
  last_mark_at: null, book: base, mstop_at: 0.005, active: [], active_beat: null, ...o });
let pass = 0;
const t = async (name, fn) => { await fn(); pass++; console.log("ok -", name); };

(async () => {
  await t("09:20 short: SELL with size; not before the decision, not 20 minutes after", () => {
    const d = A.bookADrafts(lt(), base, at("09:21"));
    assert.equal(d.length, 1);
    assert.equal(d[0].key, "A|2026-11-30|entry");
    assert.match(d[0].title, /^SELL ANGELONE @ ₹363\.80$/);
    assert.match(d[0].body, /1,374 shares/);
    assert.equal(A.bookADrafts(lt(), base, at("09:45")).length, 0); // a restart at 09:45 sends no stale SELL
    assert.equal(A.bookADrafts(lt({ decided_at: null, pick: null, pick_px: null, status: null }), base, at("09:16")).length, 0);
  });
  await t("regime skip and late decisions", () => {
    const s = A.bookADrafts(lt({ skip: true }), base, at("09:22"));
    assert.deepEqual(s.map((x) => x.key), ["A|2026-11-30|skip"]);
    assert.equal(A.bookADrafts(lt({ late: true }), base, at("09:40")).length, 0);
  });
  await t("market stop, flip with a buy, flip without a candidate, no flip", () => {
    const ms = A.bookADrafts(lt({ mstop: { at: at("09:50") / 1000, bar: 6, move: 0.0051 } }), base, at("09:51"));
    assert.deepEqual(ms.map((x) => x.title), ["COVER ANGELONE now (market stop)"]);
    const fl = A.bookADrafts(lt({ flip: { at: at("10:15") / 1000 + 55, do: true, symbol: "MAZDOCK", px: 1910.2 } }), base, at("10:16"));
    assert.equal(fl.length, 1);
    assert.equal(fl[0].title, "COVER ANGELONE, BUY MAZDOCK @ ₹1,910.20");
    assert.match(fl[0].body, /about 261 MAZDOCK/);
    const fl0 = A.bookADrafts(lt({ flip: { at: at("10:16") / 1000, do: true, symbol: null, px: null } }), base, at("10:16"));
    assert.equal(fl0[0].title, "COVER ANGELONE (10:15 flip)");
    const nf = A.bookADrafts(lt({ flip: { at: at("10:16") / 1000, do: false, symbol: null, px: null } }), base, at("10:17"));
    assert.equal(nf[0].key, "A|2026-11-30|noflip");
    const nfStopped = A.bookADrafts(lt({ mstop: { at: at("09:50") / 1000, bar: 6, move: 0.006 }, flip: { at: at("10:16") / 1000, do: false, symbol: null, px: null } }), base, at("10:17"));
    assert.equal(nfStopped.length, 0); // covered already: no "keep the short"
  });
  await t("15:15 square-off lists only what is still open", () => {
    const sq = A.bookADrafts(lt(), base, at("15:15"));
    assert.equal(sq[0].body, "Book A closes the day: BUY back ANGELONE (cover the short).");
    const sqf = A.bookADrafts(lt({ flip: { at: at("10:16") / 1000, do: true, symbol: "MAZDOCK", px: 1910 } }), base, at("15:16"));
    assert.equal(sqf[0].body, "Book A closes the day: SELL MAZDOCK (close the long).");
    assert.equal(A.bookADrafts(lt({ mstop: { at: at("11:00") / 1000, bar: 20, move: 0.006 } }), base, at("15:16")).length, 0);
    assert.equal(A.bookADrafts(lt(), base, at("15:31")).length, 0);
    assert.equal(A.bookADrafts(lt({ date: "2026-11-27" }), base, at("15:16")).length, 0); // yesterday's state
  });
  await t("automatic trading: its own steps say no action needed; a step it does not do stays an instruction", () => {
    const on = { open: true, short: true, long: true };
    const e = A.bookADrafts(lt(), base, at("09:21"), on);
    assert.equal(e[0].title, "SELL ANGELONE @ ₹363.80 (automatic)");
    assert.match(e[0].body, /no action needed/);
    const flip = { at: at("10:16") / 1000, do: true, symbol: "MAZDOCK", px: 1910 };
    const f = A.bookADrafts(lt({ flip }), base, at("10:16"), on);
    assert.match(f[0].title, /\(automatic\)$/);
    // switched OFF before 10:15 with the short held: the executor covers it, the buy is the admin's
    const half = A.bookADrafts(lt({ flip }), base, at("10:16"), { open: false, short: true, long: false });
    assert.doesNotMatch(half[0].title, /automatic/);
    assert.match(half[0].body, /covers the short itself; the BUY is yours/);
    // 27 Nov: switched OFF after the flip, both legs held: the 15:15 alert must not ask for a SELL by hand
    const sq = A.bookADrafts(lt({ flip }), base, at("15:15"), { open: false, short: true, long: true });
    assert.equal(sq[0].title, "15:15 square-off (automatic)");
    assert.match(sq[0].body, /no action needed/);
    const manual = A.bookADrafts(lt({ flip }), base, at("15:15"));
    assert.equal(manual[0].title, "SQUARE OFF now (15:15)");
  });
  await t("watchlist: highest level only, once a day a direction, both directions", () => {
    const done = {};
    let d = A.watchDrafts([{ symbol: "PNB", last: 98, prevClose: 100 }, { symbol: "ITC", last: 401, prevClose: 400 }], done, "2026-11-30");
    assert.deepEqual(d.map((x) => x.title), ["PNB −2%: ₹98.00"]);
    d = A.watchDrafts([{ symbol: "PNB", last: 97.9, prevClose: 100 }], done, "2026-11-30");
    assert.equal(d.length, 0);
    d = A.watchDrafts([{ symbol: "PNB", last: 94, prevClose: 100 }], done, "2026-11-30");
    assert.deepEqual(d.map((x) => x.key), ["W|2026-11-30|PNB|down|5"]);
    d = A.watchDrafts([{ symbol: "PNB", last: 102.5, prevClose: 100, dayLow: 94, dayHigh: 103 }], done, "2026-11-30");
    assert.equal(d[0].title, "PNB +2%: ₹102.50");
    assert.match(d[0].body, /range ₹94\.00–₹103\.00/);
    assert.equal(A.watchDrafts([{ symbol: "X", last: 0, prevClose: 100 }], done, "2026-11-30").length, 0);
  });
  await t("top gainers: each scan once while fresh, the report once, information only", () => {
    const row = (symbol, gap_pct) => ({ symbol, prev_close: 100, price: 100 + gap_pct, open: null, gap_pct, now_pct: gap_pct, volume: 1, spread_pct: 0.02 });
    const tg = { date: "2026-11-30", scans: {
      pre_open: { at: "09:10:31", label: "pre_open", quoted: 219, fresh: 219, gainers: [row("APLAPOLLO", 3.01), row("ENRIN", 2.73)], losers: [row("FORTIS", -1.44)] },
      open: { at: "09:17:20", label: "open", quoted: 219, fresh: 218, gainers: [row("ENRIN", 2.8)], losers: [] } } };
    let d = A.topGainerDrafts(tg, at("09:11"));
    assert.deepEqual(d.map((x) => x.key), ["G|2026-11-30|pre_open"]); // the 09:16 scan is not out yet (in the future)
    assert.match(d[0].body, /^Gainers: APLAPOLLO \+3\.0%, ENRIN \+2\.7%\. Losers: FORTIS −1\.4%\. \(219 of 219/);
    assert.match(d[0].body, /no tested rule trades these/);
    d = A.topGainerDrafts(tg, at("09:18"));
    assert.deepEqual(d.map((x) => x.key), ["G|2026-11-30|pre_open", "G|2026-11-30|open"]);
    assert.match(d[1].body, /Losers: none/);
    assert.equal(A.topGainerDrafts(tg, at("10:00")).length, 0); // a restart at 10:00 sends no stale list
    assert.equal(A.topGainerDrafts({ ...tg, date: "2026-11-27" }, at("09:11")).length, 0);
    const rp = { at: "15:40:12", stocks: [], verdict: "x", trades_placed: 0,
      rules: { G1: { rule: "", names: [], net_rs: 8069, trades: 5 }, G3: { rule: "", names: [], net_rs: -9494, trades: 5 }, G5: { rule: "", names: [], net_rs: 2030, trades: 5 } },
      to_date: { since: "2026-11-30", days: 3, rules: { G1: { net_rs: -1200, days: 3, days_up: 1 }, G3: { net_rs: 900, days: 3, days_up: 2 } } } };
    const r = A.topGainerDrafts({ date: "2026-11-30", report: rp }, at("15:41"));
    assert.equal(r[0].title, "Top gainers report: no trade placed");
    assert.match(r[0].body, /buying the gainers at the open ₹8,069, shorting them −₹9,494, buying the losers ₹2,030\. Since 2026-11-30 \(3 days\): buying them −₹1,200, shorting them ₹900\./);
  });
  await t("top gainers' moves from today's open: 2% and 4%, once a day a direction", () => {
    const done = {};
    let d = A.openMoveDrafts([{ symbol: "ENRIN", last: 102.2, prevClose: 97, dayOpen: 100 }, { symbol: "X", last: 101, prevClose: 99, dayOpen: 100 }], done, "2026-11-30");
    assert.deepEqual(d.map((x) => x.title), ["ENRIN +2% from its open: ₹102.20"]);
    assert.match(d[0].body, /still rising: up 2\.20% from its open ₹100\.00 \(\+5\.4% on the day\)/);
    assert.equal(A.openMoveDrafts([{ symbol: "ENRIN", last: 103, prevClose: 97, dayOpen: 100 }], done, "2026-11-30").length, 0);
    d = A.openMoveDrafts([{ symbol: "ENRIN", last: 95.5, prevClose: 97, dayOpen: 100 }], done, "2026-11-30");
    assert.deepEqual(d.map((x) => x.key), ["O|2026-11-30|ENRIN|open-down|4"]);
    assert.match(d[0].body, /is fading/);
    assert.equal(A.openMoveDrafts([{ symbol: "Y", last: 110, prevClose: 100, dayOpen: null }], done, "2026-11-30").length, 0);
  });
  await t("emit: each key once, sent to the admin as an alert, listed newest first", async () => {
    const drafts = A.bookADrafts(lt(), base, at("09:21"));
    const a = await A.emit(drafts);
    const b = await A.emit(drafts);
    assert.equal(a.length, 1);
    assert.equal(b.length, 0);
    assert.equal(sent.length, 1);
    assert.equal(sent[0].route, "admin:alerts");
    assert.equal(sent[0].key, "trade-alert|A|2026-11-30|entry");
    const w = await A.emit([], { date: "2026-11-30", make: (done) => A.watchDrafts([{ symbol: "PNB", last: 97, prevClose: 100 }], done, "2026-11-30") });
    const w2 = await A.emit([], { date: "2026-11-30", make: (done) => A.watchDrafts([{ symbol: "PNB", last: 97.5, prevClose: 100 }], done, "2026-11-30") });
    const w3 = await A.emit([], { date: "2026-12-01", make: (done) => A.watchDrafts([{ symbol: "PNB", last: 97.5, prevClose: 100 }], done, "2026-12-01") });
    assert.equal(w3.length, 1); // a new day starts its levels afresh
    assert.equal(w.length, 1);
    assert.equal(w2.length, 0);
    const list = await A.listAlerts();
    assert.deepEqual(list.map((x) => x.kind), ["watch", "watch", "bookA"]);
  });
  console.log(`\n${pass} tests passed`);
  fs.rmSync(tmp, { recursive: true, force: true });
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
