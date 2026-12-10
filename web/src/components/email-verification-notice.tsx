"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { MailCheck } from "lucide-react";
import { ApiError, resendVerification, type MailLocale } from "@/lib/api";
import { useSession } from "@/lib/session";

/**
 * Reminder for a signed-in account whose address is not confirmed yet,
 * with a button that mails a fresh link. Renders nothing when the server
 * sends no email, for Telegram accounts and for confirmed addresses.
 */
export function EmailVerificationNotice() {
  const t = useTranslations("verify");
  const te = useTranslations("errors");
  const locale = useLocale() as MailLocale;
  const { signedIn, email, emailVerified, emailEnabled, verificationRequired } = useSession();
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [message, setMessage] = useState<string | null>(null);

  if (!signedIn || !emailEnabled || emailVerified !== false || !email) return null;

  async function handleResend() {
    setState("sending");
    setMessage(null);
    try {
      await resendVerification(locale);
      setState("sent");
      setMessage(t("resent"));
    } catch (error) {
      setState("idle");
      if (error instanceof ApiError && error.status === 429) {
        const minutes = Math.max(1, Math.ceil((error.retryAfterSeconds ?? 3600) / 60));
        setMessage(
          t("resendLimited", { minutes: new Intl.NumberFormat(locale).format(minutes) }),
        );
      } else if (error instanceof ApiError && error.status === 409) {
        setMessage(t("alreadyVerified"));
      } else if (error instanceof ApiError && error.status === 0) {
        setMessage(te("network"));
      } else {
        setMessage(te("generic"));
      }
    }
  }

  return (
    <section
      aria-labelledby="verify-notice-title"
      className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"
    >
      <div className="flex items-start gap-3">
        <MailCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <h2 id="verify-notice-title" className="font-bold">
            {t("noticeTitle")}
          </h2>
          <p className="mt-1 leading-7">
            {t(verificationRequired ? "noticeBodyRequired" : "noticeBody", { email })}
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleResend}
              disabled={state !== "idle"}
              className="inline-flex min-h-10 items-center justify-center rounded-lg border border-amber-300 bg-white px-4 text-sm font-bold text-amber-900 transition-colors hover:bg-amber-100 focus-visible:ring-2 focus-visible:ring-amber-600 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {state === "sending" ? t("resending") : t("resend")}
            </button>
            {message ? (
              <p role="status" className="leading-6">
                {message}
              </p>
            ) : null}
          </div>
        </div>
      </div>
    </section>
  );
}
