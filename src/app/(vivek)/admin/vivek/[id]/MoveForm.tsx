"use client";

import { useActionState } from "react";
import { vivekAddMove, type MoveState } from "../actions";

const field = "h-9 w-full border border-line2 bg-surface px-2.5 text-[13px] text-ink outline-none placeholder:text-ink3 focus:border-ink";

/** Record money taken out of the account or paid into it, so it is never read as profit or loss. */
export default function MoveForm({ userId, today }: { userId: string; today: string }) {
  const [state, action, pending] = useActionState<MoveState, FormData>(vivekAddMove, {});
  return (
    <form action={action} className="grid gap-2.5 sm:grid-cols-[150px_1fr_150px] sm:items-end">
      <input type="hidden" name="userId" value={userId} />
      <label className="grid gap-1 text-[11.5px] text-ink3">
        Money
        <select name="kind" defaultValue="out" className={field}>
          <option value="out">Taken out</option>
          <option value="in">Paid in</option>
        </select>
      </label>
      <label className="grid gap-1 text-[11.5px] text-ink3">
        Amount (₹)
        <input name="amount" inputMode="decimal" required placeholder="30000" className={field} />
      </label>
      <label className="grid gap-1 text-[11.5px] text-ink3">
        Date
        <input name="date" type="date" required defaultValue={today} max={today} className={field} />
      </label>
      <label className="grid gap-1 text-[11.5px] text-ink3 sm:col-span-2">
        Note (optional)
        <input name="note" maxLength={200} placeholder="e.g. withdrawn to bank" className={field} />
      </label>
      <button
        type="submit"
        disabled={pending}
        className="h-9 border border-brand bg-brand px-3.5 text-[13px] font-medium text-onbrand transition-opacity disabled:opacity-60"
      >
        {pending ? "Saving…" : "Add"}
      </button>
      {state.error && <p className="text-[12px] text-down sm:col-span-3">{state.error}</p>}
      {state.ok && <p className="text-[12px] text-up sm:col-span-3">Saved.</p>}
    </form>
  );
}
