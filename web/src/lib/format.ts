/**
 * Display helpers shared by the dashboard pages.
 *
 * Timestamps arrive from the API in UTC. Since 1.13.1 every one carries its
 * offset ("...Z"); older API versions on SQLite sent naive UTC strings,
 * which `new Date()` reads as *local* time - a Tehran user saw every job
 * three and a half hours early. A string without an offset is therefore
 * always read as UTC here.
 */

const HAS_OFFSET = /(?:[zZ]|[+-]\d{2}:?\d{2})$/;

/** Parse an API timestamp; a string without an offset is UTC. */
export function parseApiDate(iso: string): Date {
  return new Date(HAS_OFFSET.test(iso) ? iso : `${iso}Z`);
}

/** Medium date and short time in the reader's own time zone. */
export function formatDateTime(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const date = parseApiDate(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

/** A recording's length as m:ss (or h:mm:ss), in the locale's digits. */
export function formatClockDuration(seconds: number, locale: string): string {
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const plain = new Intl.NumberFormat(locale, { useGrouping: false });
  const padded = new Intl.NumberFormat(locale, { minimumIntegerDigits: 2, useGrouping: false });
  return hours > 0
    ? `${plain.format(hours)}:${padded.format(minutes)}:${padded.format(secs)}`
    : `${plain.format(minutes)}:${padded.format(secs)}`;
}
