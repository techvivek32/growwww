/**
 * The bill itself, as it prints: one A4 page with what the collection email says (lib/collectionMail),
 * the amount the owner typed, and the UPI QR code with that amount filled in. Plain markup from its
 * props, so it looks the same on screen and on paper.
 */

export interface Bill {
  /** The user's verified name, if any. */
  name: string | null;
  email: string;
  /** What to pay, in rupees. */
  amount: number;
  /** The bill's date and the day it is due by midnight, IST: `YYYY-MM-DD`. */
  date: string;
  /** Our share, in percent, as the email says it. */
  pct: number;
  /** Where to pay: the UPI ID and the name the UPI app shows. */
  upi: string;
  payee: string;
  /** The payment note, as in the email: "MNHA 1 Dec". */
  note: string;
  /** The upi://pay link, with the amount and the note. */
  link: string;
  /** The QR code of that link, as a data URL. */
  qr: string;
  /** The site's address, for the footer. */
  site: string;
}

const LONG = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Kolkata" });
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/**
 * The light palette, kept whatever the viewer's theme (a bill is paper). On paper it fills the page and
 * pads itself, so "Margins: None" in the print dialog cuts nothing.
 */
export const BILL_CSS = `
.bill-sheet {
  --c-surface: #fbf9f4; --c-border: #e0d9ca; --c-border-strong: #c9c0ae;
  --c-text: #15140f; --c-text-2: #4a463d; --c-text-3: #6e695e;
  --c-brand: #15140f; --c-on-brand: #fbf9f4; --c-up: #2c6a47; --c-down: #b23a1c;
  color-scheme: light; color: var(--c-text);
  -webkit-print-color-adjust: exact; print-color-adjust: exact;
}
@media print {
  html, body { background: #fff !important; }
  .bill-sheet { max-width: none !important; width: 100% !important; margin: 0 !important; border: 0 !important; background: #fff !important; padding: 12mm !important; }
}
@page { size: A4 portrait; margin: 0; }
`;

export default function BillSheet({ bill }: { bill: Bill }) {
  const day = LONG.format(noon(bill.date));
  const amount = rs(bill.amount);
  return (
    <article className="bill-sheet mx-auto max-w-[640px] border border-line bg-surface">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-line px-6 py-5 sm:px-9">
        <p className="pub-display text-[24px] leading-none text-ink">
          MNHA <em>Financials</em>
        </p>
        <p className="font-mono text-[10.5px] tracking-[0.12em] text-ink3 uppercase">Bill · {day}</p>
      </header>

      <div className="px-6 py-7 sm:px-9">
        <h1 className="pub-display text-[32px] leading-[1.1] text-ink">Payment due today</h1>

        <dl className="mt-5 grid grid-cols-[84px_minmax(0,1fr)] gap-y-1.5 text-[13px]">
          <dt className="text-ink3">Billed to</dt>
          <dd className="min-w-0 break-words text-ink">
            {bill.name ?? bill.email}
            {bill.name && <span className="block text-ink2">{bill.email}</span>}
          </dd>
          <dt className="text-ink3">Date</dt>
          <dd className="text-ink">{day}</dd>
        </dl>

        <p className="mt-6 text-[15px] leading-relaxed text-ink2">
          {bill.name ? `Hello ${bill.name},` : "Hello,"} your trading account made a profit. Our {bill.pct}% share is due today.
        </p>

        <p className="mt-6 font-mono text-[11px] tracking-[0.1em] text-ink3 uppercase">Amount to pay</p>
        <p className="pub-display tnum mt-2 text-[46px] leading-none text-ink">{amount}</p>

        <p className="mt-6 border-l-[3px] border-down bg-[#fbe9e4] px-4 py-3 text-[14px] leading-normal text-ink">
          <b>Pay before 12:00 midnight tonight ({day}).</b> This payment is mandatory.
        </p>

        <p className="mt-7 font-mono text-[11px] tracking-[0.1em] text-ink3 uppercase">Pay by UPI</p>
        <div className="mt-3 flex flex-wrap items-start gap-x-6 gap-y-4">
          {/* eslint-disable-next-line @next/next/no-img-element -- a generated data-URL QR code */}
          <img src={bill.qr} width={176} height={176} alt={`UPI QR code for ${amount}`} className="block shrink-0 border border-line bg-white" />
          <div className="min-w-[200px] flex-1 text-[14px] leading-relaxed text-ink2">
            <p>Scan with any UPI app: the amount is filled in.</p>
            <p className="mt-2">
              UPI ID: <b className="break-all text-ink select-all">{bill.upi}</b>
            </p>
            <p>Name: {bill.payee}</p>
          </div>
        </div>

        <p className="mt-6">
          <a href={bill.link} className="inline-block bg-brand px-[18px] py-3 text-[14px] text-onbrand">
            Pay {amount} with UPI →
          </a>
        </p>
        <p className="mt-4 text-[13px] leading-relaxed text-ink3">
          The button opens your UPI app on a phone. On a computer, scan the code. Write &quot;{bill.note}&quot; in the payment note.
        </p>
      </div>

      <footer className="border-t border-line px-6 py-4 text-[11px] leading-normal text-ink3 sm:px-9">
        MNHA Financials · <a href={bill.site} className="text-down">{new URL(bill.site).host}</a>
        <br />
        We will never ask for your Groww password, PIN or OTP.
      </footer>
    </article>
  );
}
