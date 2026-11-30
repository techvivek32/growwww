import { currentUserId } from "@/lib/session";
import { ADMIN_ID } from "@/lib/auth";
import { collectionRequest } from "@/lib/collection";
import { buildCollectionMail, payee } from "@/lib/collectionMail";

export const dynamic = "force-dynamic";

/** The collection email as the user will see it, for the owner to check before "Send mail":
 *  /admin/vivek/mail?u=<userId>&k=<row key>. Admin only; nothing is sent. */
export async function GET(req: Request): Promise<Response> {
  if ((await currentUserId()) !== ADMIN_ID) return new Response("Not found", { status: 404 });
  const url = new URL(req.url);
  const found = await collectionRequest(url.searchParams.get("u") ?? "", url.searchParams.get("k") ?? "");
  const plain = (text: string, status: number) => new Response(text, { status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
  if ("error" in found) return plain(found.error, 404);
  const p = payee();
  if (!p) return plain("The UPI ID to pay to is not set on the server (COLLECTION_UPI_ID).", 503);
  const mail = await buildCollectionMail(found.request, p, "data");
  return new Response(mail.html, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" } });
}
