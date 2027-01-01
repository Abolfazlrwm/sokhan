"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Play, RotateCcw } from "lucide-react";
import type { JobDetail, TranscriptSegment } from "@/lib/api";
import { SegmentEditor } from "@/components/segment-editor";

// Segments the engine was unsure about get a "needs review" badge in the
// timeline, below the job's review_threshold (LOW_CONFIDENCE_THRESHOLD on
// the server). An API that predates review_threshold flagged below 0.5.
const LOW_CONFIDENCE_THRESHOLD = 0.5;

function formatTimestamp(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(secs).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

const action = "min-h-10 rounded-lg border border-stone-300 bg-white px-3 text-xs font-bold text-stone-800 hover:border-teal-700 focus-visible:ring-2 focus-visible:ring-teal-700";

export function TranscriptTimeline({ job, segments, onUpdated }: {
  job: JobDetail;
  segments: TranscriptSegment[];
  onUpdated: (job: JobDetail) => void;
}) {
  const t = useTranslations("jobDetail");
  const p = useTranslations("playback");
  const player = useRef<HTMLAudioElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [source, setSource] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const [error, setError] = useState<"invalid" | "mismatch" | "blocked" | null>(null);

  useEffect(() => {
    if (source) return () => URL.revokeObjectURL(source);
  }, [source]);

  function select(file: File | null) {
    player.current?.pause();
    setActive(null);
    setError(null);
    setReady(false);
    setSource(file ? URL.createObjectURL(file) : null);
  }

  function sync(seconds: number) {
    const index = segments.findIndex(line => line.start <= seconds && seconds < line.end);
    setActive(index === -1 ? null : index);
  }

  async function playFrom(start: number) {
    const audio = player.current;
    if (!audio || !ready) return;
    try {
      setError(null);
      audio.currentTime = start;
      await audio.play();
    } catch {
      if (player.current === audio && !audio.error) setError("blocked");
    }
  }

  return (
    <>
      <section aria-label={p("player")} className="mt-4 rounded-xl border border-stone-200 bg-stone-50 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <label className={`${action} relative inline-flex cursor-pointer items-center focus-within:ring-2 focus-within:ring-teal-700`}>
            {p("choose")}
            <input type="file" accept="audio/*,video/*" ref={picker} className="sr-only"
              onChange={event => {
                const file = event.target.files?.[0];
                if (file) select(file);
                event.target.value = "";
              }} />
          </label>
          {source && (
            <button type="button" className={action} onClick={() => {
              select(null);
              picker.current?.focus();
            }}>{p("remove")}</button>
          )}
        </div>
        <p className="mt-2 text-xs leading-6 text-stone-600">{p("privacy")}</p>
        {source && (
          <audio key={source} ref={player} src={source} controls preload="metadata"
            aria-label={p("player")} className="mt-2 w-full" dir="ltr"
            onLoadedMetadata={({ currentTarget: audio }) => {
              // Container padding may differ slightly from the decoded duration.
              if (!Number.isFinite(audio.duration) || audio.duration <= 0) {
                setError("invalid");
              } else if ((job.duration_seconds > 0 && Math.abs(audio.duration - job.duration_seconds) > 1)
                || segments.some(line => line.start >= audio.duration)) {
                setError("mismatch");
              } else {
                setReady(true);
              }
            }}
            onError={() => {
              setReady(false);
              setActive(null);
              setError("invalid");
            }}
            onPlay={() => { if (ready) setError(null); }}
            onSeeked={event => { if (ready) sync(event.currentTarget.currentTime); }}
            onTimeUpdate={event => { if (ready) sync(event.currentTarget.currentTime); }}
            onEnded={() => setActive(null)}
          />
        )}
        {error && <p role="alert" className="mt-2 text-sm text-red-800">{p(error)}</p>}
        {ready && (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-stone-700">
            {p("hint")}
            <button type="button" disabled={active === null} className={`${action} inline-flex items-center gap-2 disabled:opacity-50`}
              onClick={() => { if (active !== null) void playFrom(segments[active].start); }}>
              <RotateCcw className="h-4 w-4" aria-hidden="true" />{p("replay")}
            </button>
          </div>
        )}
      </section>
      <ol className="mt-4 space-y-2.5">
        {segments.map((segment, index) => {
          const current = active === index;
          const start = formatTimestamp(segment.start);
          const range = <bdi dir="ltr">{start} → {formatTimestamp(segment.end)}</bdi>;
          return (
            <li key={segment.position} aria-current={current ? "time" : undefined}
              className={`flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-lg px-3 py-2.5 ${current ? "bg-teal-50 ring-2 ring-teal-700" : "bg-stone-50"}`}>
              {ready ? (
                <button type="button" aria-label={p("play", { position: segment.position, time: start })}
                  onClick={() => void playFrom(segment.start)}
                  className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-teal-700 bg-teal-50 px-3 font-mono text-xs text-teal-900 hover:bg-teal-100 focus-visible:ring-2 focus-visible:ring-teal-700 focus-visible:ring-offset-2">
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />{range}
                </button>
              ) : (
                <span className="shrink-0 rounded-md bg-stone-200 px-2 py-0.5 font-mono text-xs text-stone-700">{range}</span>
              )}
              {segment.speaker && (
                <span className="rounded-full bg-teal-50 px-2 py-0.5 text-xs font-bold text-teal-800">
                  {segment.speaker}
                </span>
              )}
              {segment.original_text == null && segment.confidence !== null &&
                segment.confidence < (job.review_threshold ?? LOW_CONFIDENCE_THRESHOLD) && (
                <span title={t("confidencePercent", { percent: Math.round(segment.confidence * 100) })}
                  className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800">
                  {t("lowConfidence")}
                </span>
              )}
              <SegmentEditor jobId={job.id} segment={segment} revision={job.transcript_revision} onUpdated={onUpdated} />
            </li>
          );
        })}
      </ol>
    </>
  );
}
