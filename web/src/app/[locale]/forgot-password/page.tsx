"use client";

import { useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { KeyRound, MailCheck } from "lucide-react";
import { Link } from "@/i18n/navigation";
import { inputClasses } from "@/components/password-field";
import { ApiError, requestPasswordReset, type MailLocale } from "@/lib/api";
import { useSession } from "@/lib/session";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function ForgotPasswordPage() {
  const t = useTranslations("recovery");
  const te = useTranslations("errors");
  const locale = useLocale() as MailLocale;
  const { ready, emailEnabled } = useSession();

  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    const trimmed = email.trim();
    if (!trimmed) {
      setEmailError(te("emailRequired"));
      return;
    }
    if (!EMAIL_PATTERN.test(trimmed)) {
      setEmailError(te("emailInvalid"));
      return;
    }
    setPending(true);
    try {
      await requestPasswordReset(trimmed, locale);
      setSentTo(trimmed);
    } catch (error) {
      if (error instanceof ApiError && error.status === 503) setFormError(t("forgotUnavailable"));
      else if (error instanceof ApiError && error.status === 422) setEmailError(te("emailInvalid"));
      else if (error instanceof ApiError && error.status === 0) setFormError(te("network"));
      else setFormError(te("generic"));
    } finally {
      setPending(false);
    }
  }

  const unavailable = ready && !emailEnabled;

  return (
    <div className="mx-auto w-full max-w-md px-4 py-12 sm:px-6 sm:py-16">
      <div className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
          <KeyRound className="h-5 w-5" aria-hidden="true" />
        </span>
        <h1 className="mt-4 text-xl font-bold text-stone-900 sm:text-2xl">{t("forgotTitle")}</h1>

        {sentTo ? (
          <div
            role="status"
            className="mt-6 flex items-start gap-3 rounded-lg border border-teal-200 bg-teal-50 p-4 text-sm leading-7 text-teal-900"
          >
            <MailCheck className="mt-1 h-5 w-5 shrink-0" aria-hidden="true" />
            <p>{t("forgotSent", { email: sentTo })}</p>
          </div>
        ) : unavailable ? (
          <p
            role="status"
            className="mt-6 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm leading-7 text-amber-900"
          >
            {t("forgotUnavailable")}
          </p>
        ) : (
          <>
            <p className="mt-2 text-sm leading-7 text-stone-600">{t("forgotSubtitle")}</p>
            <form onSubmit={handleSubmit} noValidate className="mt-6 space-y-4">
              <div>
                <label
                  htmlFor="forgot-email"
                  className="mb-1.5 block text-sm font-bold text-stone-800"
                >
                  {t("emailLabel")}
                </label>
                <input
                  id="forgot-email"
                  name="email"
                  type="email"
                  dir="ltr"
                  autoComplete="email"
                  value={email}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    if (emailError) setEmailError(null);
                  }}
                  placeholder="you@example.com"
                  aria-invalid={emailError ? true : undefined}
                  aria-describedby={emailError ? "forgot-email-error" : undefined}
                  className={inputClasses}
                />
                {emailError ? (
                  <p id="forgot-email-error" className="mt-1.5 text-sm text-red-700">
                    {emailError}
                  </p>
                ) : null}
              </div>
              {formError ? (
                <div
                  role="alert"
                  className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm leading-6 text-red-800"
                >
                  {formError}
                </div>
              ) : null}
              <button
                type="submit"
                disabled={pending}
                className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-teal-700 px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {pending ? t("pending") : t("forgotSubmit")}
              </button>
            </form>
          </>
        )}

        <p className="mt-6 text-center text-sm">
          <Link
            href="/login"
            className="font-bold text-teal-700 hover:text-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700"
          >
            {t("backToLogin")}
          </Link>
        </p>
      </div>
    </div>
  );
}
