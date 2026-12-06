import type { ApiError } from "@/lib/api";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * Human message for a 402 from POST /jobs or POST /jobs/{id}/retry.
 *
 * The API distinguishes a file over the plan's per-file cap
 * (`file_too_long`) from a monthly allowance that cannot fit the file
 * (`quota_exceeded`) — and the latter either because nothing is left or
 * because the file needs more minutes than remain after the jobs that are
 * still queued or running.
 */
export function planLimitMessage(error: ApiError, te: Translate, nf: Intl.NumberFormat): string {
  const detail = error.detail ?? {};
  const number = (key: string): number | null =>
    typeof detail[key] === "number" ? (detail[key] as number) : null;

  if (error.code === "file_too_long") {
    const max = number("max_file_minutes");
    return max !== null ? te("fileTooLong", { max: nf.format(max) }) : te("generic");
  }
  const remaining = number("remaining_minutes");
  const requested = number("requested_minutes");
  if (remaining !== null && requested !== null && remaining > 0 && requested > remaining) {
    return te("quotaNotEnough", {
      needed: nf.format(Math.ceil(requested)),
      remaining: nf.format(Math.floor(remaining * 10) / 10),
    });
  }
  return te("quota");
}
