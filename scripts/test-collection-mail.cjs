#!/usr/bin/env node
/**
 * Tests for the collection email (src/lib/collectionMail.ts): what it says, the UPI link and QR code
 * it carries, and the settings it needs. Nothing is sent.
 *
 *   node scripts/test-collection-mail.cjs [preview.html]
 *
 * With a file name, it also writes the email's HTML there, to look at. Needs node_modules (jiti,
 * qrcode), so run it where the app is installed.
 */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createJiti } = require("jiti");

process.env.COLLECTION_UPI_ID = "vivekvora3226-2@okhdfcbank";
process.env.COLLECTION_PAYEE_NAME = "Vivek Vora";
process.env.COLLECTION_CC = "owner@example.com";
const jiti = createJiti(__filename, {
  alias: { "@": path.join(__dirname, "..", "src"), "server-only": path.join(__dirname, "..", "node_modules", "server-only", "empty.js") },
});
const { buildCollectionMail, collectionCc, payee, upiLink } = jiti(path.join(__dirname, "..", "src", "lib", "collectionMail.ts"));

let n = 0;
const test = async (name, fn) => {
  await fn();
  n++;
  console.log(`ok ${n} - ${name}`);
};
const req = { to: "client@example.com", name: null, period: "27 Nov – 30 Nov", profit: 5155.51, amount: 2062.2, pct: 40, dueDate: "2026-11-30" };

(async () => {
  await test("settings: the UPI ID, the payee, the CC", () => {
    assert.deepEqual(payee(), { upi: "vivekvora3226-2@okhdfcbank", name: "Vivek Vora" });
    assert.equal(collectionCc(), "owner@example.com");
    process.env.COLLECTION_CC = "owner@example.com, second@example.com";
    assert.equal(collectionCc(), "owner@example.com, second@example.com");
    process.env.COLLECTION_CC = "owner@example.com, not-an-address";
    assert.equal(collectionCc(), null);
    process.env.COLLECTION_UPI_ID = "not a upi id";
    process.env.COLLECTION_CC = "nope";
    assert.equal(payee(), null);
    assert.equal(collectionCc(), null);
    process.env.COLLECTION_UPI_ID = "vivekvora3226-2@okhdfcbank";
    process.env.COLLECTION_CC = "owner@example.com";
  });

  await test("the UPI link carries the payee, the amount and the note", () => {
    const link = upiLink(payee(), 2062.2, "MNHA 30 Nov");
    assert.equal(link, "upi://pay?pa=vivekvora3226-2@okhdfcbank&pn=Vivek%20Vora&am=2062.20&cu=INR&tn=MNHA%2030%20Nov");
  });

  let mail;
  await test("the email: amount, period, profit, the midnight deadline, mandatory, UPI ID, QR", async () => {
    mail = await buildCollectionMail(req, payee(), "cid");
    assert.equal(mail.subject, "Payment due today: ₹2,062.20 · MNHA Financials");
    for (const s of ["₹2,062.20", "27 Nov – 30 Nov", "+₹5,155.51", "Our share (40%)", "Pay before 12:00 midnight tonight (30 November 2026).", "This payment is mandatory.", "vivekvora3226-2@okhdfcbank", "Vivek Vora", 'src="cid:mnha-pay-qr"', "MNHA 30 Nov"]) {
      assert.ok(mail.html.includes(s), `html has ${s}`);
    }
    for (const s of ["Amount to pay: ₹2,062.20", "Pay before 12:00 midnight tonight (30 November 2026). This payment is mandatory.", "vivekvora3226-2@okhdfcbank"]) {
      assert.ok(mail.text.includes(s), `text has ${s}`);
    }
    assert.equal(mail.attachments.length, 1);
    assert.equal(mail.attachments[0].cid, "mnha-pay-qr");
    assert.equal(mail.attachments[0].content.subarray(0, 4).toString("latin1"), "\x89PNG");
  });

  await test("a name is escaped, and the preview puts the QR inline", async () => {
    const m = await buildCollectionMail({ ...req, name: "<b>Jony</b>" }, payee(), "data");
    assert.ok(m.html.includes("Hello &lt;b&gt;Jony&lt;/b&gt;,"));
    assert.ok(m.html.includes('src="data:image/png;base64,'));
    assert.equal(m.attachments.length, 0);
  });

  const out = process.argv[2];
  if (out) {
    const preview = await buildCollectionMail(req, payee(), "data");
    fs.writeFileSync(out, preview.html);
    console.log(`preview written to ${out}`);
  }
  console.log(`\n${n} tests passed`);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
