import "server-only";
import { sendMail } from "@/lib/mailer";
import { brandedMail as frame, SITE } from "@/lib/mailFrame";

/** The two emails the sign-up flow sends. Plain, branded, no tracking. */

export function sendSignupCode(to: string, code: string): Promise<boolean> {
  return sendMail({
    to,
    subject: `${code} is your MNHA Financials code`,
    text:
      `Your MNHA Financials verification code is ${code}.\n\n` +
      `Enter it on the sign-up page to create your account. It expires in 10 minutes.\n\n` +
      `If you did not try to sign up, ignore this email — no account is created without the code.\n\n` +
      `We will never ask for your Groww password, PIN or OTP.`,
    html: frame(
      "Your verification code",
      `<p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#4a463d">Enter this code on the sign-up page to create your account. It expires in 10 minutes.</p>
<p style="margin:0 0 14px;font-family:'Courier New',monospace;font-size:34px;letter-spacing:8px;color:#15140f;background:#eee9dd;padding:14px 18px;display:inline-block;user-select:all;-webkit-user-select:all">${code}</p>
<p style="margin:0 0 18px"><a href="${SITE}/signup?code=${code}" style="display:inline-block;background:#15140f;color:#fbf9f4;padding:12px 18px;text-decoration:none;font-size:14px">Open sign-up with this code →</a></p>
<p style="margin:0 0 18px;font-size:13px;line-height:1.6;color:#6e695e">The button fills the code in for you, on the device where you started. Otherwise type the six digits above.</p>
<p style="margin:0;font-size:13px;line-height:1.6;color:#6e695e">Didn't try to sign up? Ignore this email — no account is created without the code.</p>`,
    ),
  });
}

/** Sent instead of a code when the address already has an account — so the
 *  sign-up form never reveals which emails are registered. */
export function sendAlreadyRegistered(to: string): Promise<boolean> {
  return sendMail({
    to,
    subject: "You already have an MNHA Financials account",
    text:
      `Someone (hopefully you) tried to sign up to MNHA Financials with this email address, which already has an account.\n\n` +
      `Sign in instead: ${SITE}/login\n\n` +
      `If this wasn't you, you can ignore this email — nothing has changed on your account.`,
    html: frame(
      "You already have an account",
      `<p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#4a463d">Someone — hopefully you — tried to sign up with this email address, which already has an MNHA Financials account.</p>
<p style="margin:0 0 18px"><a href="${SITE}/login" style="display:inline-block;background:#15140f;color:#fbf9f4;padding:12px 18px;text-decoration:none;font-size:14px">Sign in instead →</a></p>
<p style="margin:0;font-size:13px;line-height:1.6;color:#6e695e">Not you? Ignore this email — nothing has changed on your account.</p>`,
    ),
  });
}
