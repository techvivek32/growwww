"use client";

import { useActionState } from "react";
import { vivekRefresh, type RefreshState } from "./actions";

const TIME = new Intl.DateTimeFormat("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });

/** Read every account from Groww now and redo Today collection with it. */
export default function RefreshButton() {
  const [state, action, pending] = useActionState<RefreshState, FormData>(vivekRefresh, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-2.5">
      <button
        type="submit"
        disabled={pending}
        className="inline-flex h-9 items-center gap-2 border border-line2 px-3.5 text-[13px] font-medium text-ink transition-colors hover:bg-surfaceh disabled:opacity-60"
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={pending ? "animate-spin" : ""}>
          <path d="M21 12a9 9 0 1 1-2.64-6.36M21 3v6h-6" />
        </svg>
        {pending ? "Reading Groww…" : "Refresh"}
      </button>
      {!pending && state.at && (
        <span className="text-[12px] text-ink3">
          Updated {TIME.format(new Date(state.at))} · {state.read} read{state.failed ? `, ${state.failed} not read` : ""}
        </span>
      )}
      {!pending && state.error && <span className="text-[12px] text-down">{state.error}</span>}
    </form>
  );
}
