import { siteUrl } from "@/lib/siteUrl";

/** MNHA's email look (the site's light theme): one frame for every email MNHA sends. Plain HTML tables
 *  and inline styles, because email apps keep little else. */

export const SITE = siteUrl();

export function brandedMail(title: string, bodyHtml: string): string {
  return `<!doctype html><html><body style="margin:0;background:#f3efe6;padding:32px 12px;font-family:Arial,Helvetica,sans-serif;color:#15140f">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center">
<table role="presentation" width="100%" style="max-width:520px;background:#fbf9f4;border:1px solid #e0d9ca" cellspacing="0" cellpadding="0">
<tr><td style="padding:22px 28px;border-bottom:1px solid #e0d9ca;font-family:Georgia,'Times New Roman',serif;font-size:22px">MNHA <i>Financials</i></td></tr>
<tr><td style="padding:28px">
<h1 style="margin:0 0 14px;font-family:Georgia,'Times New Roman',serif;font-weight:normal;font-size:28px;line-height:1.1">${title}</h1>
${bodyHtml}
</td></tr>
<tr><td style="padding:16px 28px;border-top:1px solid #e0d9ca;font-size:11px;color:#6e695e;line-height:1.5">
MNHA Financials · <a href="${SITE}" style="color:#b23a1c">${new URL(SITE).host}</a><br>
We will never ask for your Groww password, PIN or OTP.
</td></tr>
</table></td></tr></table></body></html>`;
}
