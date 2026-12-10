"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { CircleCheck, CircleAlert, MailCheck } from "lucide-react";
import { Link } from "@/i18n/navigation";
import { ApiError, verifyEmail } from "@/lib/api";
import { takeLinkToken } from "@/lib/link-token";

type State =
  | { kind: "verifying" }
  | { kind: "done"; email: string }
  | { kind: "invalid" }
  | { kind: "failed"; network: boolean };

export default function VerifyEmailPage() {
  const t = useTranslations("verify");
  const te = useTranslations("errors");
  const [state, setState] = useState<State>({ kind: "verifying" });
  // React may run effects twice in development; the link is used once.
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void Promise.resolve()
      .then(() => {
        const token = takeLinkToken();
        if (!token) throw new ApiError(400, "no token in the link");
        return verifyEmail(token);
      })
      .then(({ email }) => setState({ kind: "done", email }))
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 400) setState({ kind: "invalid" });
        else setState({ kind: "failed", network: error instanceof ApiError && error.status === 0 });
      });
  }, []);

  return (
    <div className="mx-auto w-full max-w-md px-4 py-12 sm:px-6 sm:py-16">
      <div className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
          <MailCheck className="h-5 w-5" aria-hidden="true" />
        </span>
        <h1 className="mt-4 text-xl font-bold text-stone-900 sm:text-2xl">{t("title")}</h1>

        <div className="mt-6" aria-live="polite">
          {state.kind === "verifying" ? (
            <p className="flex items-center gap-3 text-sm text-stone-600">
              <span
                className="h-4 w-4 animate-spin rounded-full border-2 border-teal-700/30 border-t-teal-700"
                aria-hidden="true"
              />
              {t("verifying")}
            </p>
          ) : state.kind === "done" ? (
            <p
              role="status"
              className="flex items-start gap-3 rounded-lg border border-teal-200 bg-teal-50 p-4 text-sm leading-7 text-teal-900"
            >
              <CircleCheck className="mt-1 h-5 w-5 shrink-0" aria-hidden="true" />
              <span>{t("success", { email: state.email })}</span>
            </p>
          ) : (
            <p
              role="alert"
              className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm leading-7 text-red-800"
            >
              <CircleAlert className="mt-1 h-5 w-5 shrink-0" aria-hidden="true" />
              <span>
                {state.kind === "invalid"
                  ? t("invalid")
                  : state.network
                    ? te("network")
                    : te("generic")}
              </span>
            </p>
          )}
        </div>

        {state.kind !== "verifying" ? (
          <Link
            href="/new"
            className="mt-6 inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-teal-700 px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2"
          >
            {t("continue")}
          </Link>
        ) : null}
      </div>
    </div>
  );
}
