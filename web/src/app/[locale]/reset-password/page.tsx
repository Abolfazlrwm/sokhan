"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { KeyRound } from "lucide-react";
import { Link, useRouter } from "@/i18n/navigation";
import { PasswordField } from "@/components/password-field";
import { ApiError, resetPassword, type MailLocale } from "@/lib/api";
import { takeLinkToken } from "@/lib/link-token";

const MIN_PASSWORD_LENGTH = 8;

export default function ResetPasswordPage() {
  const t = useTranslations("recovery");
  const te = useTranslations("errors");
  const locale = useLocale() as MailLocale;
  const router = useRouter();

  // undefined: not read yet (server render); null: the page has no token.
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [linkInvalid, setLinkInvalid] = useState(false);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    // The fragment only exists in the browser: read it once, after mount.
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) setToken(takeLinkToken());
    });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) return;
    setFormError(null);
    const tooShort = password.length < MIN_PASSWORD_LENGTH;
    const differ = !tooShort && password !== confirm;
    setPasswordError(tooShort ? te("passwordTooShort") : null);
    setConfirmError(differ ? t("passwordsDiffer") : null);
    if (tooShort || differ) return;

    setPending(true);
    try {
      await resetPassword(token, password, locale);
      router.replace("/new");
    } catch (error) {
      setPending(false);
      if (error instanceof ApiError && error.status === 400) setLinkInvalid(true);
      else if (error instanceof ApiError && error.status === 422)
        setPasswordError(te("passwordTooShort"));
      else if (error instanceof ApiError && error.status === 0) setFormError(te("network"));
      else setFormError(te("generic"));
    }
  }

  const broken = token === null || linkInvalid;

  return (
    <div className="mx-auto w-full max-w-md px-4 py-12 sm:px-6 sm:py-16">
      <div className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
          <KeyRound className="h-5 w-5" aria-hidden="true" />
        </span>
        <h1 className="mt-4 text-xl font-bold text-stone-900 sm:text-2xl">{t("resetTitle")}</h1>

        {broken ? (
          <div className="mt-6 space-y-4">
            <p
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm leading-7 text-red-800"
            >
              {linkInvalid ? t("linkInvalid") : t("missingToken")}
            </p>
            <Link
              href="/forgot-password"
              className="inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-teal-700 px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2"
            >
              {t("requestNew")}
            </Link>
          </div>
        ) : (
          <>
            <p className="mt-2 text-sm leading-7 text-stone-600">{t("resetSubtitle")}</p>
            <form onSubmit={handleSubmit} noValidate className="mt-6 space-y-4">
              <PasswordField
                id="reset-password"
                label={t("newPasswordLabel")}
                value={password}
                onChange={(value) => {
                  setPassword(value);
                  if (passwordError) setPasswordError(null);
                }}
                autoComplete="new-password"
                error={passwordError}
                hint={t("passwordHint")}
              />
              <PasswordField
                id="reset-confirm"
                label={t("confirmPasswordLabel")}
                value={confirm}
                onChange={(value) => {
                  setConfirm(value);
                  if (confirmError) setConfirmError(null);
                }}
                autoComplete="new-password"
                error={confirmError}
              />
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
                disabled={pending || token === undefined}
                className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-teal-700 px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {pending ? t("pending") : t("resetSubmit")}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
