"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Clock, Search } from "lucide-react";
import { Link } from "@/i18n/navigation";
import {
  ApiError,
  listJobs,
  searchJobs,
  type JobListItem,
} from "@/lib/api";
import { useRequireSignIn } from "@/lib/session";
import { ProgressBar, StatusBadge } from "@/components/job-bits";

function formatDate(iso: string, locale: string): string {
  try {
    return new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(iso));
  } catch {
    return "—";
  }
}

const REFRESH_INTERVAL_MS = 3000;
// The newest page is what the 3 s refresh re-reads; older pages load on demand.
const PAGE_SIZE = 30;

/** Refresh the newest page in place while older pages stay loaded. */
function mergeFirstPage(current: JobListItem[], page: JobListItem[]): JobListItem[] {
  const updated = new Map(page.map((job) => [job.id, job]));
  const known = new Set(current.map((job) => job.id));
  return [
    ...page.filter((job) => !known.has(job.id)),
    ...current.map((job) => updated.get(job.id) ?? job),
  ];
}

export default function JobsPage() {
  const t = useTranslations("jobs");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const nf = new Intl.NumberFormat(locale);

  const [query, setQuery] = useState("");
  const [items, setItems] = useState<JobListItem[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  // Bumped to re-fetch the list while any job is still queued or processing.
  const [refreshTick, setRefreshTick] = useState(0);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [olderError, setOlderError] = useState<string | null>(null);
  // The query the shown items belong to, and whether older pages were added
  // to them: a refresh then merges the newest page in instead of replacing.
  const listingRef = useRef<string | null>(null);
  const olderLoadedRef = useRef(false);

  useRequireSignIn();

  const seqRef = useRef(0);
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(
      async () => {
        const seq = ++seqRef.current;
        try {
          const trimmed = query.trim();
          const data = trimmed
            ? await searchJobs(trimmed)
            : await listJobs({ limit: PAGE_SIZE });
          if (!cancelled && seq === seqRef.current) {
            const sameListing = listingRef.current === trimmed;
            listingRef.current = trimmed;
            if (!sameListing) olderLoadedRef.current = false;
            const merge = sameListing && olderLoadedRef.current;
            setItems((current) => (merge && current ? mergeFirstPage(current, data.items) : data.items));
            if (!merge) setNextCursor(data.next_cursor ?? null);
            setTotal(trimmed ? null : data.total);
            setListError(null);
          }
        } catch (error) {
          if (!cancelled && error instanceof ApiError && error.status !== 401) {
            setListError(
              error.status === 0
                ? te("network")
                : error.status === 404
                  ? te("notFound")
                  : te("generic"),
            );
          }
        }
      },
      query.trim() ? 300 : 0,
    );

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [query, refreshTick, te]);

  async function loadOlder() {
    if (!nextCursor || loadingOlder) return;
    const listing = listingRef.current;
    setLoadingOlder(true);
    setOlderError(null);
    try {
      const data = await listJobs({ limit: PAGE_SIZE, before: nextCursor });
      if (listingRef.current !== listing) return; // the user started a search meanwhile
      olderLoadedRef.current = true;
      setItems((current) => {
        const known = new Set((current ?? []).map((job) => job.id));
        return [...(current ?? []), ...data.items.filter((job) => !known.has(job.id))];
      });
      setNextCursor(data.next_cursor ?? null);
      setTotal(data.total);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        setOlderError(error instanceof ApiError && error.status === 0 ? te("network") : te("generic"));
      }
    } finally {
      setLoadingOlder(false);
    }
  }

  const hasRunningJobs =
    items?.some((job) => job.status === "queued" || job.status === "processing") ?? false;
  useEffect(() => {
    if (!hasRunningJobs) return;
    const timer = setTimeout(() => setRefreshTick((tick) => tick + 1), REFRESH_INTERVAL_MS);
    return () => clearTimeout(timer);
  }, [hasRunningJobs, items]);

  const hasQuery = query.trim().length > 0;

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-10 sm:px-6 sm:py-14">
      <header className="mb-8">
        <h1 className="text-2xl font-bold text-stone-900 sm:text-3xl">{t("title")}</h1>
        <p className="mt-2 text-sm leading-7 text-stone-600">{t("subtitle")}</p>
      </header>

      <div className="relative">
        <label htmlFor="job-search" className="sr-only">
          {t("searchLabel")}
        </label>
        <Search
          className="pointer-events-none absolute start-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
          aria-hidden="true"
        />
        <input
          id="job-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("searchPlaceholder")}
          className="h-11 w-full rounded-xl border border-stone-300 bg-white ps-10 pe-4 text-base text-stone-900 placeholder:text-stone-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20 sm:text-sm"
        />
      </div>

      {listError ? (
        <div
          role="alert"
          className="mt-6 rounded-xl border border-red-200 bg-red-50 p-4 text-sm leading-7 text-red-800"
        >
          {listError}
        </div>
      ) : null}

      {!items && !listError ? (
        <div className="mt-16 flex justify-center">
          <span
            className="h-8 w-8 animate-spin rounded-full border-2 border-stone-300 border-t-teal-700"
            aria-hidden="true"
          />
          <span className="sr-only">{tc("loading")}</span>
        </div>
      ) : null}

      {items && items.length === 0 && !hasQuery ? (
        <div className="mt-10 rounded-xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <h2 className="font-bold text-stone-900">{t("emptyTitle")}</h2>
          <p className="mt-2 text-sm leading-7 text-stone-600">{t("emptyDesc")}</p>
          <Link
            href="/new"
            className="mt-5 inline-flex min-h-11 items-center rounded-xl bg-teal-700 px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-teal-600 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2"
          >
            {t("emptyCta")}
          </Link>
        </div>
      ) : null}

      {items && items.length === 0 && hasQuery ? (
        <div className="mt-10 rounded-xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <h2 className="font-bold text-stone-900">{t("noResultsTitle")}</h2>
          <p className="mt-2 text-sm leading-7 text-stone-600">{t("noResultsDesc")}</p>
        </div>
      ) : null}

      {items && items.length > 0 ? (
        <ul className="mt-6 space-y-3">
          {items.map((job) => (
            <li key={job.id}>
              <Link
                href={`/jobs/${job.id}`}
                className="block rounded-xl border border-stone-200 bg-white p-4 shadow-sm transition-all hover:border-teal-700/40 hover:shadow-md focus-visible:ring-2 focus-visible:ring-teal-700 sm:p-5"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p dir="auto" className="truncate font-bold text-stone-900">
                      {job.filename}
                    </p>
                    <p className="mt-1 text-xs text-stone-500">
                      {formatDate(job.created_at, locale)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2 sm:gap-3">
                    <span className="inline-flex items-center gap-1.5 text-sm text-stone-600">
                      <Clock className="h-4 w-4 text-stone-400" aria-hidden="true" />
                      {job.duration_seconds > 0
                        ? tc("minutes", {
                            count: nf.format(Math.max(1, Math.round(job.duration_seconds / 60))),
                          })
                        : "—"}
                    </span>
                    <StatusBadge status={job.status} />
                  </div>
                </div>
                {job.status === "queued" || job.status === "processing" ? (
                  <div className="mt-4">
                    <ProgressBar value={job.progress} label={t("progressLabel")} />
                    <p className="mt-1.5 text-xs text-stone-500">
                      {job.progress > 0
                        ? t("percent", {
                            value: nf.format(Math.min(100, Math.round(job.progress))),
                          })
                        : t("preparing")}
                    </p>
                  </div>
                ) : null}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}

      {items && items.length > 0 && !hasQuery ? (
        <div className="mt-6 flex flex-col items-center gap-3">
          {total !== null ? (
            <p className="text-xs text-stone-500" aria-live="polite">
              {t("shownOf", { shown: nf.format(items.length), total: nf.format(total) })}
            </p>
          ) : null}
          {nextCursor ? (
            <button
              type="button"
              onClick={loadOlder}
              disabled={loadingOlder}
              className="inline-flex min-h-11 items-center rounded-xl border border-stone-300 bg-white px-5 text-sm font-bold text-stone-800 shadow-sm transition-colors hover:border-teal-700/40 hover:text-teal-800 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {loadingOlder ? t("loadingOlder") : t("showOlder")}
            </button>
          ) : null}
          {olderError ? (
            <p role="alert" className="text-sm text-red-700">
              {olderError}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
