import "server-only";
import { isReservedId } from "./auth";
import { findById } from "./users";
import { kycNames } from "./kyc";
import { listMoves } from "./moneyMoves";
import { balanceRows } from "./balances";
import { accountRecord, istDate, OUR_SHARE_PCT, shareOf, stretchKey, stretchLabel } from "./balanceDays";
import type { CollectionRequest } from "./collectionMail";

/**
 * The payment request for one row of "Today collection" (a user and one stretch of profit), worked out
 * from the stored readings at the moment it is asked for. Used by "Send mail" and by its preview, so the
 * amount in an email is never one the page sent in.
 */
export async function collectionRequest(userId: string, key: string, now = Date.now()): Promise<{ request: CollectionRequest; settled: boolean } | { error: string }> {
  const user = userId && !isReservedId(userId) ? await findById(userId) : null;
  if (!user) return { error: "Unknown user." };
  const [rows, moves, names] = await Promise.all([balanceRows(userId), listMoves(userId), kycNames()]);
  const stretch = accountRecord(rows, moves, now).stretches.find((s) => stretchKey(userId, s) === key);
  if (!stretch || stretch.profit === null || stretch.profit <= 0) return { error: "Nothing to collect for this row any more. Reload the page." };
  return {
    request: {
      to: user.email,
      name: names.get(userId) ?? null,
      period: stretchLabel(stretch),
      profit: stretch.profit,
      amount: shareOf(stretch.profit, OUR_SHARE_PCT),
      pct: OUR_SHARE_PCT,
      dueDate: istDate(now),
    },
    settled: Boolean(stretch.end?.settled),
  };
}
