"use server";

import { revalidatePath } from "next/cache";
import { currentUserId } from "@/lib/session";
import { ADMIN_ID, isReservedId } from "@/lib/auth";
import { findById } from "@/lib/users";
import { addMove, removeMove } from "@/lib/moneyMoves";
import { istDate } from "@/lib/balanceDays";
import { collectionRequest } from "@/lib/collection";
import { sendCollectionMail } from "@/lib/collectionMail";

/** Every action re-checks the caller is the admin login: never trust the page. */
async function isAdmin(): Promise<boolean> {
  return (await currentUserId()) === ADMIN_ID;
}

export interface MoveState {
  error?: string;
  ok?: boolean;
}

/** Record money paid into an account or taken out of it (not profit or loss). */
export async function vivekAddMove(_prev: MoveState, form: FormData): Promise<MoveState> {
  if (!(await isAdmin())) return { error: "Admin only." };
  const userId = String(form.get("userId") ?? "");
  if (!userId || isReservedId(userId) || !(await findById(userId))) return { error: "Unknown user." };
  const kindRaw = String(form.get("kind") ?? "");
  const kind = kindRaw === "in" ? "in" : kindRaw === "out" ? "out" : null;
  if (!kind) return { error: "Choose taken out or paid in." };
  const amount = Number(String(form.get("amount") ?? "").replace(/[,₹\s]/g, ""));
  if (!Number.isFinite(amount) || amount <= 0 || amount > 1_000_000_000) return { error: "Enter an amount above ₹0." };
  if (Math.round(amount * 100) / 100 !== amount) return { error: "Use at most 2 decimals." };
  const date = String(form.get("date") ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || Number.isNaN(Date.parse(`${date}T12:00:00Z`)) || new Date(`${date}T12:00:00Z`).toISOString().slice(0, 10) !== date) {
    return { error: "Enter the date as YYYY-MM-DD." };
  }
  if (date < "2020-01-01" || date > istDate(Date.now())) return { error: "The date cannot be in the future." };
  const note = String(form.get("note") ?? "").trim().slice(0, 200);
  await addMove({ userId, date, amount, kind, note });
  revalidatePath(`/admin/vivek/${userId}`);
  revalidatePath("/admin/vivek");
  return { ok: true };
}

/** Remove a recorded move (entered by mistake). */
export async function vivekRemoveMove(form: FormData): Promise<void> {
  if (!(await isAdmin())) return;
  const id = String(form.get("id") ?? "");
  const userId = String(form.get("userId") ?? "");
  if (!id) return;
  await removeMove(id);
  if (userId) revalidatePath(`/admin/vivek/${userId}`);
  revalidatePath("/admin/vivek");
}

export interface MailState {
  error?: string;
  sentTo?: string;
}

/**
 * Email one user the request to pay our share of one stretch's profit (a row of "Today collection").
 * The amount is worked out again here from the stored readings: never taken from the page.
 */
export async function vivekSendCollectionMail(_prev: MailState, form: FormData): Promise<MailState> {
  if (!(await isAdmin())) return { error: "Admin only." };
  const userId = String(form.get("userId") ?? "");
  const key = String(form.get("key") ?? "");
  const found = await collectionRequest(userId, key);
  if ("error" in found) return { error: found.error };
  const failed = await sendCollectionMail(userId, key, found.request);
  if (failed) return { error: failed };
  revalidatePath("/admin/vivek");
  return { sentTo: found.request.to };
}
