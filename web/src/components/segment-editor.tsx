"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ApiError, correctSegment, getJob, type JobDetail, type TranscriptSegment } from "@/lib/api";

const button = "min-h-9 rounded-lg border border-stone-300 px-3 text-xs font-bold text-stone-700 hover:bg-stone-100 focus-visible:ring-2 focus-visible:ring-teal-700 disabled:opacity-50";

/** A draft remembers the revision it started on, even if the page refreshes. */
export function SegmentEditor({ jobId, segment, revision, onUpdated }: {
  jobId: string;
  segment: TranscriptSegment;
  revision?: number;
  onUpdated: (job: JobDetail) => void;
}) {
  const t = useTranslations("review");
  const id = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [baseRevision, setBaseRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [compared, setCompared] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const editing = draft !== null;
  const corrected = segment.original_text != null;

  useEffect(() => { if (editing) input.current?.focus(); }, [editing]);

  function close() {
    setDraft(null);
    setError(null);
    setConflict(false);
    setCompared(false);
    requestAnimationFrame(() => editButton.current?.focus());
  }

  async function save(text: string | null) {
    setBusy(true);
    setError(null);
    try {
      const result = await correctSegment(jobId, segment.position, baseRevision, text);
      onUpdated(result);
      close();
    } catch (err) {
      if (err instanceof ApiError && err.code === "stale_transcript") {
        setConflict(true);
        setCompared(false);
      } else {
        setError(err instanceof ApiError && err.status === 422 ? t("invalid") : t("saveError"));
      }
    } finally {
      setBusy(false);
    }
  }

  async function compareWithLatest() {
    setBusy(true);
    setError(null);
    try {
      const latest = await getJob(jobId);
      if (latest.transcript_revision === undefined) throw new Error("missing revision");
      onUpdated(latest);
      setBaseRevision(latest.transcript_revision);
      setConflict(false);
      setCompared(true);
      // Do not auto-retry or replace the draft. Let the user compare, then save.
    } catch {
      setError(t("loadError"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 flex-1 basis-52">
      {draft === null ? (
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <p dir="auto" className="min-w-0 flex-1 break-words text-[15px] leading-8 text-stone-800">{segment.text}</p>
          {corrected && <span className="text-xs font-bold text-teal-800">{t("edited")}</span>}
          {revision !== undefined && (
            <button type="button" ref={editButton} className={button}
              aria-label={t("editCue", { position: segment.position })}
              onClick={() => { setBaseRevision(revision); setDraft(segment.text); }}>
              {t("edit")}
            </button>
          )}
        </div>
      ) : (
        <form className="space-y-2" onSubmit={event => { event.preventDefault(); if (!busy && !conflict && draft.trim()) void save(draft); }}>
          <label htmlFor={id} className="text-xs font-bold text-stone-700">{t("label", { position: segment.position })}</label>
          <textarea id={id} aria-describedby={`${id}-note`} ref={input} dir="auto" rows={2} maxLength={5000} required
            disabled={busy} value={draft} onChange={event => setDraft(event.target.value)}
            className="block w-full rounded-lg border border-stone-300 bg-white p-2 leading-7 focus-visible:ring-2 focus-visible:ring-teal-700" />
          <p id={`${id}-note`} className="text-xs leading-6 text-stone-600">{t("provenance")}</p>
          {corrected && <p dir="auto" className="break-words text-xs leading-6 text-stone-600">{t("original", { text: segment.original_text ?? "" })}</p>}
          {compared && <p role="status" dir="auto" className="break-words text-sm text-stone-700">{t("latest", { text: segment.text })}</p>}
          {conflict && <p role="alert" className="text-sm text-amber-800">{t("conflict")}</p>}
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <div className="flex flex-wrap gap-2">
            {conflict ? (
              <button type="button" className={button} disabled={busy} onClick={compareWithLatest}>{t("compare")}</button>
            ) : (
              <button type="submit" className={button} disabled={busy || !draft.trim()}>{t("save")}</button>
            )}
            {corrected && !conflict && <button type="button" className={button} disabled={busy} onClick={() => save(null)}>{t("restore")}</button>}
            <button type="button" className={button} disabled={busy} onClick={close}>{t("cancel")}</button>
          </div>
        </form>
      )}
    </div>
  );
}
