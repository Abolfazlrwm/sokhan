"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { CircleCheck, Download, KeyRound, MailWarning, ShieldAlert, UserRound } from "lucide-react";
import { EmailVerificationNotice } from "@/components/email-verification-notice";
import { useRouter } from "@/i18n/navigation";
import {
  ApiError,
  changePassword,
  deleteAccount,
  exportAccount,
  getQuota,
  type MailLocale,
  type QuotaInfo,
} from "@/lib/api";
import { useRequireSignIn, useSession } from "@/lib/session";

const TELEGRAM_CONFIRMATION = "DELETE";

export default function AccountPage() {
  const t = useTranslations("account");
  const te = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  // Minutes of usage are fractional (1.77...): one decimal is enough to read.
  const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const { signedIn, email, emailVerified, emailEnabled } = useSession();
  // Telegram accounts carry a synthetic address the session hook hides.
  const isTelegramAccount = signedIn && email === null;

  const [quota, setQuota] = useState<QuotaInfo | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState("");
  const [password, setPassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [changing, setChanging] = useState(false);
  const [passwordMessage, setPasswordMessage] = useState<{ ok: boolean; text: string } | null>(
    null,
  );

  useRequireSignIn();

  useEffect(() => {
    if (!signedIn) return;
    getQuota()
      .then(setQuota)
      .catch(() => setQuota(null));
  }, [signedIn]);

  const expected = isTelegramAccount ? TELEGRAM_CONFIRMATION : (email ?? "");
  const confirmed =
    expected !== "" &&
    (isTelegramAccount
      ? confirm.trim() === expected
      : confirm.trim().toLowerCase() === expected.toLowerCase());

  async function handleExport() {
    setExporting(true);
    setExportError(null);
    try {
      const blob = await exportAccount();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `sokhan-export-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      setExportError(error instanceof ApiError && error.status === 0 ? te("network") : te("generic"));
    } finally {
      setExporting(false);
    }
  }

  function lockoutMessage(error: ApiError): string {
    const minutes = Math.max(1, Math.ceil((error.retryAfterSeconds ?? 900) / 60));
    return te("tooManyAttempts", { minutes: nf.format(minutes) });
  }

  async function handleChangePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (newPassword.length < 8) {
      setPasswordMessage({ ok: false, text: te("passwordTooShort") });
      return;
    }
    setChanging(true);
    setPasswordMessage(null);
    try {
      await changePassword(currentPassword, newPassword, locale as MailLocale);
      setCurrentPassword("");
      setNewPassword("");
      setPasswordMessage({ ok: true, text: t("passwordChanged") });
    } catch (error) {
      let text = te("generic");
      if (error instanceof ApiError) {
        if (error.status === 403) text = t("passwordWrongCurrent");
        else if (error.status === 429) text = lockoutMessage(error);
        else if (error.status === 422 && error.code === "same_password") text = t("passwordSame");
        else if (error.status === 422) text = te("passwordTooShort");
        else if (error.status === 0) text = te("network");
      }
      setPasswordMessage({ ok: false, text });
    } finally {
      setChanging(false);
    }
  }

  async function handleDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!confirmed) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteAccount(confirm.trim(), isTelegramAccount ? null : password);
      router.replace("/");
    } catch (error) {
      setDeleting(false);
      if (error instanceof ApiError && error.status === 403) setDeleteError(t("deleteWrongPassword"));
      else if (error instanceof ApiError && error.status === 429) setDeleteError(lockoutMessage(error));
      else if (error instanceof ApiError && error.status === 0) setDeleteError(te("network"));
      else setDeleteError(te("generic"));
    }
  }

  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-10 sm:px-6 sm:py-14">
      <header className="flex items-center gap-3">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
          <UserRound className="h-5 w-5" aria-hidden="true" />
        </span>
        <div className="min-w-0">
          <h1 className="text-2xl font-bold text-stone-900">{t("title")}</h1>
          {email ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <p dir="ltr" className="min-w-0 truncate text-start text-sm text-stone-500">
                {email}
              </p>
              {emailEnabled && emailVerified !== null ? (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold ${
                    emailVerified ? "bg-teal-50 text-teal-800" : "bg-amber-50 text-amber-800"
                  }`}
                >
                  {emailVerified ? (
                    <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <MailWarning className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {emailVerified ? t("emailVerified") : t("emailUnverified")}
                </span>
              ) : null}
            </div>
          ) : (
            <p className="text-sm text-stone-500">{t("telegramAccount")}</p>
          )}
        </div>
      </header>

      <EmailVerificationNotice />

      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm sm:p-6">
        <h2 className="font-bold text-stone-900">{t("planTitle")}</h2>
        {quota ? (
          <dl className="mt-4 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-xs text-stone-500">{t("plan")}</dt>
              <dd className="mt-1 font-bold text-stone-800">
                {quota.plan === "pro" ? t("planPro") : t("planFree")}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-stone-500">{t("used")}</dt>
              <dd className="mt-1 font-bold text-stone-800">
                {t("minutes", { value: nf.format(quota.used_minutes) })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-stone-500">{t("remaining")}</dt>
              <dd className="mt-1 font-bold text-stone-800">
                {t("minutes", { value: nf.format(quota.remaining_minutes) })}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-stone-500">{t("maxFile")}</dt>
              <dd className="mt-1 font-bold text-stone-800">
                {t("minutes", { value: nf.format(quota.max_file_minutes) })}
              </dd>
            </div>
          </dl>
        ) : (
          <p className="mt-2 text-sm text-stone-500">{t("planUnavailable")}</p>
        )}
      </section>

      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm sm:p-6">
        <h2 className="font-bold text-stone-900">{t("exportTitle")}</h2>
        <p className="mt-1.5 text-sm leading-7 text-stone-600">{t("exportDesc")}</p>
        <button
          type="button"
          onClick={handleExport}
          disabled={exporting}
          className="mt-4 inline-flex min-h-11 items-center gap-2 rounded-xl border border-stone-300 bg-white px-5 text-sm font-bold text-stone-800 transition-colors hover:border-teal-700 hover:text-teal-800 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          {exporting ? t("exportPending") : t("exportButton")}
        </button>
        {exportError ? (
          <p role="alert" className="mt-3 text-sm text-red-700">
            {exportError}
          </p>
        ) : null}
      </section>

      {isTelegramAccount ? null : (
        <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm sm:p-6">
          <h2 className="flex items-center gap-2 font-bold text-stone-900">
            <KeyRound className="h-5 w-5 text-teal-700" aria-hidden="true" />
            {t("passwordTitle")}
          </h2>
          <p className="mt-1.5 text-sm leading-7 text-stone-600">{t("passwordDesc")}</p>
          <form onSubmit={handleChangePassword} className="mt-4 space-y-3" noValidate>
            <label className="block">
              <span className="text-xs font-bold text-stone-700">{t("passwordCurrentLabel")}</span>
              <input
                type="password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                autoComplete="current-password"
                className="mt-1 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-700"
              />
            </label>
            <label className="block">
              <span className="text-xs font-bold text-stone-700">{t("passwordNewLabel")}</span>
              <input
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                autoComplete="new-password"
                minLength={8}
                aria-describedby="new-password-hint"
                className="mt-1 block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-700"
              />
              <span id="new-password-hint" className="mt-1 block text-xs text-stone-500">
                {t("passwordNewHint")}
              </span>
            </label>
            <button
              type="submit"
              disabled={changing || currentPassword.length === 0 || newPassword.length === 0}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-teal-700 px-5 text-sm font-bold text-white transition-colors hover:bg-teal-800 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {changing ? t("passwordPending") : t("passwordButton")}
            </button>
            {passwordMessage ? (
              <p
                role={passwordMessage.ok ? "status" : "alert"}
                className={passwordMessage.ok ? "text-sm text-teal-800" : "text-sm text-red-700"}
              >
                {passwordMessage.text}
              </p>
            ) : null}
          </form>
        </section>
      )}

      <section className="rounded-xl border border-red-200 bg-red-50/60 p-5 sm:p-6">
        <h2 className="flex items-center gap-2 font-bold text-red-900">
          <ShieldAlert className="h-5 w-5" aria-hidden="true" />
          {t("deleteTitle")}
        </h2>
        <p className="mt-1.5 text-sm leading-7 text-red-900/90">{t("deleteDesc")}</p>
        <form onSubmit={handleDelete} className="mt-4 space-y-3">
          <label className="block">
            <span className="text-xs font-bold text-red-900">
              {t("deleteConfirmLabel", { expected })}
            </span>
            <input
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              dir="ltr"
              autoComplete="off"
              className="mt-1 block w-full rounded-lg border border-red-200 bg-white px-3 py-2 text-sm text-stone-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-700"
            />
          </label>
          {isTelegramAccount ? null : (
            <label className="block">
              <span className="text-xs font-bold text-red-900">{t("deletePasswordLabel")}</span>
              <input
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
                className="mt-1 block w-full rounded-lg border border-red-200 bg-white px-3 py-2 text-sm text-stone-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-700"
              />
            </label>
          )}
          <button
            type="submit"
            disabled={!confirmed || deleting || (!isTelegramAccount && password.length === 0)}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-red-700 px-5 text-sm font-bold text-white transition-colors hover:bg-red-800 focus-visible:ring-2 focus-visible:ring-red-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {deleting ? t("deletePending") : t("deleteButton")}
          </button>
          {deleteError ? (
            <p role="alert" className="text-sm text-red-800">
              {deleteError}
            </p>
          ) : null}
        </form>
      </section>
    </div>
  );
}
