#!/usr/bin/env node
/**
 * Tests for the profit working-out behind /admin/vivek (src/lib/balanceDays.ts).
 *
 *   node scripts/test-balances.cjs
 *
 * Needs node_modules (it loads the TypeScript source with jiti), so run it where the app is installed.
 * The main case is one real account's readings from 26–30 Nov 2026: an intraday day, a withdrawal, an
 * MTF holding over a weekend and its sale.
 */
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { createJiti } = require("jiti");

const jiti = createJiti(__filename, { alias: { "@": path.join(__dirname, "..", "src") } });
const { accountRecord, istDate, shareOf, stretchDues, windowOf, worth } = jiti(path.join(__dirname, "..", "src", "lib", "balanceDays.ts"));

const at = (iso) => Date.parse(`${iso}+05:30`); // an IST wall-clock time
const row = (iso, cash, used, realised, pending, open, why = "watch") => ({ userId: "u1", at: at(iso), why, cash, used, realised, pending, open });
let n = 0;
const test = (name, fn) => {
  fn();
  n++;
  console.log(`ok ${n} - ${name}`);
};

/* The account's real readings, 26–30 Nov 2026 (open/pending as they were: an MTF holding from 27 Nov
 * to its sale at 09:25 on 30 Nov). */
const real = [
  row("2026-11-26T09:00:00", 500135.05, 0, null, 0, false, "seed"),
  row("2026-11-26T18:11:00", 500135.05, 4139.06, 8304, 8304, false),
  row("2026-11-27T00:00:00", 497805.05, 0, 8304, 8304, false), // Groww settling
  row("2026-11-27T01:30:00", 504301.2, 0, 8304, 8304, false), // settled, positions not reset yet
  row("2026-11-27T02:45:00", 504301.2, 0, 0, 0, false),
  row("2026-11-27T09:30:00", 504301.2, 101880.06, 0, 0, true),
  row("2026-11-27T10:30:00", 474301.2, 0, -9437.4, -9437.4, true), // Rs 30,000 withdrawn
  row("2026-11-27T15:30:00", 474301.2, 471165.67, 78.56, 78.56, true), // MTF holding bought
  row("2026-11-28T00:00:00", 460560.2, 458539.89, 78.56, 78.56, true),
  row("2026-11-28T01:15:00", 2460.75, 458539.89, 78.56, 78.56, true),
  row("2026-11-28T02:45:00", 2460.75, 0, 0, 0, true),
  row("2026-11-28T11:30:00", 1808.89, 0, 0, 0, true), // MTF interest
  row("2026-11-29T11:30:00", 1157.03, 0, 0, 0, true),
  row("2026-11-30T07:15:00", 1157.03, 2957.29, 0, 0, true),
  row("2026-11-30T09:30:00", 1157.03, 0, 29729.1, 0, null), // just sold: not known to be settled into the margin yet
  row("2026-11-30T13:15:00", 1157.03, -478299.68, 29729.1, 0, false), // sale proceeds back as negative margin
  row("2026-12-01T02:45:00", 508885.93, 0, 0, 0, false), // Groww settled: the real balance
];
const withdrawal = [{ id: "m1", userId: "u1", date: "2026-11-27", amount: 30000, kind: "out", note: "", addedAt: 0 }];

test("IST date and the three parts of a day", () => {
  assert.equal(istDate(at("2026-11-26T23:59:00")), "2026-11-26");
  assert.equal(windowOf(at("2026-11-26T09:14:00")), "2026-11-26:am");
  assert.equal(windowOf(at("2026-11-26T09:15:00")), "2026-11-26:mkt");
  assert.equal(windowOf(at("2026-11-26T15:30:00")), "2026-11-26:pm");
});

test("worth: cash − margin in use, plus intraday P&L not yet settled; none while open or settling", () => {
  assert.equal(worth(real[0]), 500135.05); // before the session
  assert.equal(worth(real[1]), 504299.99); // after the close: 500135.05 − 4139.06 + 8304
  assert.equal(worth(real[2]), null); // 00:00: Groww settling
  assert.equal(worth(real[3]), null); // 01:30: settled, but positions not reset
  assert.equal(worth(real[4]), 504301.2); // 02:45: settled
  assert.equal(worth(real[5]), null); // a position open
  assert.equal(worth(real[14]), null); // open not known
  assert.equal(worth(real[15]), 479456.71); // MTF sale back in the margin, its P&L already inside
});

test("the real account against Groww's settled balance: +4,166.15, then +4,584.73; +8,750.88 above base", () => {
  // Rs 30,000 left the account on 27 Nov: it is not added back, so the base capital is made good first.
  const rec = accountRecord(real, withdrawal, at("2026-12-01T08:00:00"));
  assert.equal(rec.base.worth, 500135.05);
  assert.equal(rec.stretches.length, 2);
  const [day, held] = rec.stretches;
  assert.deepEqual([day.from, day.to, day.profit], ["2026-11-26", "2026-11-26", 4166.15]);
  assert.deepEqual([held.from, held.to, held.takenOut, held.profit], ["2026-11-27", "2026-11-30", 30000, 4584.73]);
  assert.equal(held.end.settled, true);
  assert.equal(rec.latest.worth, 508885.93);
  assert.equal(rec.profit, 8750.88); // 508,885.93 − 500,135.05
  assert.deepEqual(stretchDues(rec.stretches, 40), [1666.46, 1833.89]);
  assert.equal(rec.openNow, false);
});

test("while the MTF holding is open: the stretch has no end and the worth is the last one read", () => {
  const rec = accountRecord(real, withdrawal, at("2026-11-29T12:00:00"));
  assert.equal(rec.openNow, true);
  assert.equal(rec.latest.worth, 504301.2);
  const last = rec.stretches[rec.stretches.length - 1];
  assert.equal(last.end, null);
  assert.equal(last.profit, null);
  assert.equal(rec.profit, 4166.15); // the last worth read before the MTF holding
});

test("after the close, before Groww settles: the day ends on the provisional worth", () => {
  const rec = accountRecord(real.slice(0, 2), [], at("2026-11-26T20:00:00"));
  assert.equal(rec.stretches.length, 1);
  assert.equal(rec.stretches[0].profit, 4164.94); // 504299.99 − 500135.05: settled at 4,166.15 later
  assert.equal(rec.stretches[0].end.settled, false);
});

test("a deposit is not profit; a withdrawal lowers the account", () => {
  const rows = [row("2026-12-01T08:00:00", 100000, 0, 0, 0, false), row("2026-12-02T08:00:00", 121000, 0, 0, 0, false)];
  const moves = [{ id: "a", userId: "u1", date: "2026-12-01", amount: 20000, kind: "in", note: "", addedAt: 0 }];
  const rec = accountRecord(rows, moves, at("2026-12-02T08:30:00"));
  assert.equal(rec.stretches[0].paidIn, 20000);
  assert.equal(rec.stretches[0].profit, 1000);
  assert.equal(rec.profit, 1000);
  const out = [{ id: "b", userId: "u1", date: "2026-12-01", amount: 5000, kind: "out", note: "", addedAt: 0 }];
  const rows2 = [row("2026-12-01T08:00:00", 100000, 0, 0, 0, false), row("2026-12-02T08:00:00", 95500, 0, 0, 0, false)];
  assert.equal(accountRecord(rows2, out, at("2026-12-02T08:30:00")).profit, -4500);
});

test("weekends: Friday's stretch runs to Monday morning; interest charged on the weekend is Friday's", () => {
  const rows = [
    row("2026-12-04T08:00:00", 100000, 0, 0, 0, false), // Fri
    row("2026-12-05T08:00:00", 100800, 0, 0, 0, false), // Sat: Friday settled
    row("2026-12-06T12:00:00", 100750, 0, 0, 0, false), // Sun: a charge
    row("2026-12-07T08:00:00", 100750, 0, 0, 0, false), // Mon before the session
  ];
  const rec = accountRecord(rows, [], at("2026-12-07T09:00:00"));
  assert.equal(rec.stretches.length, 1);
  assert.deepEqual([rec.stretches[0].from, rec.stretches[0].to, rec.stretches[0].profit], ["2026-12-04", "2026-12-04", 750]);
});

test("share: 40% of a profit, nothing on a loss or nothing known", () => {
  assert.equal(shareOf(1000, 40), 400);
  assert.equal(shareOf(-1000, 40), 0);
  assert.equal(shareOf(null, 40), 0);
});

test("a loss is made good up to the base first; profit already shared is not shared again", () => {
  const st = (profit) => ({ profit });
  // +10,000 (share 4,000); −10,000 (back to the base: nothing); +6,000 (6,000 above the base, but below the
  // 10,000 already shared: nothing); +7,000 (13,000, so 3,000 above what was shared: 1,200)
  assert.deepEqual(stretchDues([st(10000), st(-10000), st(6000), st(7000)], 40), [4000, 0, 0, 1200]);
  // a loss first: −5,000 then +8,000 → only the 3,000 above the base is shared
  assert.deepEqual(stretchDues([st(-5000), st(8000)], 40), [0, 1200]);
  // an open stretch owes nothing
  assert.deepEqual(stretchDues([st(1000), st(null)], 40), [400, 0]);
});

test("no readings: nothing", () => {
  const rec = accountRecord([], [], at("2026-11-30T12:00:00"));
  assert.equal(rec.base, null);
  assert.equal(rec.profit, null);
  assert.deepEqual(rec.stretches, []);
});

console.log(`\n${n} tests passed`);
