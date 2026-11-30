"use client";

import { useActionState } from "react";
import { vivekSendCollectionMail, type MailState } from "./actions";

/** "Send mail" on one row of Today collection: asks once, then emails the user (the owner in CC). */
export default function SendMailButton({
  userId,
  rowKey,
  email,
  cc,
  amount,
  settled,
  sentAt,
}: {
  userId: string;
  rowKey: string;
  email: string;
  cc: string | null;
  amount: string;
  settled: boolean;
  /** When a request for this row last went, already formatted; null: never. */
  sentAt: string | null;
}) {
  const [state, dispatch, pending] = useActionState<MailState, FormData>(vivekSendCollectionMail, {});
  const send = (form: FormData) => {
    const lines = [
      `Send the payment request for ${amount} to ${email}?`,
      cc ? `CC: ${cc}` : "Your CC email is not set yet, so the server will not send it.",
      settled ? "" : "Groww has not settled this yet: the final figure can still move a little.",
      sentAt ? `A request for this row already went on ${sentAt}.` : "",
    ].filter(Boolean);
    if (window.confirm(lines.join("\n\n"))) dispatch(form);
  };
  const sent = state.sentTo ? "just now" : sentAt;
  return (
    <form action={send} className="inline-flex flex-col items-end gap-1">
      <input type="hidden" name="userId" value={userId} />
      <input type="hidden" name="key" value={rowKey} />
      <span className="inline-flex items-center gap-2">
        <a
          href={`/admin/vivek/mail?u=${encodeURIComponent(userId)}&k=${encodeURIComponent(rowKey)}`}
          target="_blank"
          rel="noopener noreferrer"
          className="text-[12px] text-ink3 underline underline-offset-2 hover:text-ink"
        >
          Preview
        </a>
        <button
          type="submit"
          disabled={pending}
          className={`h-8 border px-3 text-[12.5px] font-medium transition-colors disabled:opacity-60 ${
            sent ? "border-line2 text-ink2 hover:bg-surfaceh hover:text-ink" : "border-brand bg-brand text-onbrand"
          }`}
        >
          {pending ? "Sending…" : sent ? "Send again" : "Send mail"}
        </button>
      </span>
      {sent && !state.error && <span className="text-[11px] text-up">Sent {sent}</span>}
      {state.error && <span className="max-w-[220px] text-right text-[11px] text-down">{state.error}</span>}
    </form>
  );
}
