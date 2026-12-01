/* eslint-disable @typescript-eslint/no-require-imports -- a plain Node (CommonJS) script */
/* Paper figures by month (src/lib/paperMonth.ts): `npm run test:paper-month`. Transpiles the real source. */
const ts = require("typescript");
const fs = require("fs");
const path = require("path");
const assert = require("assert/strict");
const root = path.resolve(process.argv[2] || ".");
const src = fs.readFileSync(path.join(root, "src/lib/paperMonth.ts"), "utf8");
const out = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const m = { exports: {} };
new Function("require", "module", "exports", out)((id) => { throw new Error(`unexpected import ${id}`); }, m, m.exports);
const P = m.exports;
const NOW = Date.parse("2026-12-01T12:00:00+05:30");
const d = (day, total, book_a = total, active = 0, manual = 0) => ({ day, book_a, active, manual, other: active + manual, total });
const ab = { net_rs: 0, book_a_rs: 0, active_rs: 0, manual_rs: 0, other_rs: 0, sessions: 0, today_open_day: true, active_trades: 0, manual_trades: 0, other_trades: 0,
  open_trades: 0, win_rate: null, worst_day_rs: null, max_fall_rs: null,
  days: [d("2026-11-25", -7477), d("2026-11-26", 4644, 4868, -224), d("2026-11-27", -9440, -9440), d("2026-11-30", -2000, 0, 0, -2000), d("2026-12-01", -2534, 0, 0, -2534)] };
const manual = [
  { day: "2026-11-26", book: "active", status: "closed", net: -224 },
  { day: "2026-11-30", book: "manual", status: "closed", net: -2000 },
  { day: "2026-12-01", book: "picks", status: "closed", net: -2534 },
  { day: "2026-12-01", book: "manual", status: "open" },
];
let n = 0;
const t = (name, fn) => { fn(); n++; console.log("ok -", name); };
t("December counts only December; today's open day joins the net but not the day figures", () => {
  const x = P.monthBooks(ab, manual, "2026-12", NOW);
  assert.equal(x.net_rs, -2534);
  assert.equal(x.manual_rs, -2534);
  assert.equal(x.book_a_rs, 0);
  assert.equal(x.sessions, 0);
  assert.equal(x.win_rate, null);
  assert.equal(x.today_open_day, true);
  assert.equal(x.manual_trades, 1);
  assert.equal(x.active_trades, 0);
  assert.equal(x.open_trades, 1);
});
t("November on its own, the largest fall from the month's own peak", () => {
  const x = P.monthBooks(ab, manual, "2026-11", NOW);
  assert.equal(x.net_rs, -14273);
  assert.equal(x.sessions, 4);
  assert.equal(x.win_rate, 0.25);
  assert.equal(x.worst_day_rs, -9440);
  assert.equal(x.max_fall_rs, 14273 - 0);  // peak ₹0 at the start, the month ends at −14,273 (the 4,644 day never climbs above 0)
  assert.equal(x.active_trades, 1);
  assert.equal(x.manual_trades, 1);
});
t("all time still adds everything up", () => {
  const x = P.monthBooks({ ...ab, today_open_day: false }, manual, "all", NOW);
  assert.equal(x.net_rs, -16807);
  assert.equal(x.sessions, 5);
});
t("month picking and labels", () => {
  assert.equal(P.pickMonth(undefined, NOW), "2026-12");
  assert.equal(P.pickMonth("2026-11", NOW), "2026-11");
  assert.equal(P.pickMonth("2027-01", NOW), "2026-12"); // a future month is not a period
  assert.equal(P.pickMonth("all", NOW), "all");
  assert.equal(P.pickMonth("junk", NOW), "2026-12");
  assert.equal(P.monthLabel("2026-12"), "December 2026");
  assert.deepEqual(P.monthsWithData(ab, [], NOW), ["2026-12", "2026-11"]);
  assert.equal(P.istMonth(Date.parse("2026-11-30T23:00:00+05:30")), "2026-11");
  assert.equal(P.istMonth(Date.parse("2026-11-30T19:00:00Z")), "2026-12"); // 00:30 IST on 1 Dec
});
console.log(`\n${n} tests passed`);
