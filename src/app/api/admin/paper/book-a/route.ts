import { NextResponse } from "next/server";
import { isAdminSession } from "@/lib/access";

/**
 * The admin's Exit button on Book A's open paper leg (the 09:20 short or the
 * 10:15 flip's long): closes it at the live price on the research box. Paper
 * only: the box records an event, and the real-money executor's feed
 * (/live/today) never carries it, so no account is touched.
 */
export async function POST(req: Request) {
  if (!(await isAdminSession())) return NextResponse.json({ ok: false, error: "admin only" }, { status: 403 });
  const url = process.env.RESEARCH_API_URL;
  const token = process.env.RESEARCH_API_TOKEN;
  if (!url || !token) return NextResponse.json({ ok: false, error: "research box not configured" }, { status: 503 });
  const body = (await req.json().catch(() => ({}))) as { symbol?: unknown };
  if (typeof body.symbol !== "string" || !body.symbol) return NextResponse.json({ ok: false, error: "symbol required" }, { status: 400 });
  try {
    const r = await fetch(`${url.replace(/\/$/, "")}/live/book-a/exit`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: body.symbol }),
      signal: AbortSignal.timeout(20000),
      cache: "no-store",
    });
    const j = (await r.json().catch(() => ({}))) as { ok?: boolean; detail?: string; trade?: unknown };
    if (!r.ok) return NextResponse.json({ ok: false, error: j.detail ?? `research box answered ${r.status}` }, { status: r.status });
    return NextResponse.json(j);
  } catch (e) {
    return NextResponse.json({ ok: false, error: e instanceof Error ? e.message : String(e) }, { status: 502 });
  }
}
