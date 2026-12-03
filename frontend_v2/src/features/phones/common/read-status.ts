import type { PhoneSummary } from "../schemas"

/**
 * One set of words for how far a phone report has been read (pd-found C). Every screen that says it uses these.
 *
 * - ``full``: "Read in full": every record is in Loupe and the counts agree with the report's own.
 * - ``partly``: "Partly read": reading stopped before the end, or the counts do not agree.
 * - ``reading``: "Reading", with progress.
 * - ``copy``: "Copy": the same report as one already in the case.
 * - ``not_read``: "Not read yet": uploaded, or reading failed before any record arrived.
 * - ``unchecked``: "Read, counts not checked": read to the end, with no comparison against the report's counts on
 *   record. The phone summary has always said this, and "Read in full" would claim more than is known.
 */
export type ReadStatus = "full" | "partly" | "reading" | "copy" | "not_read" | "unchecked"

export const READ_STATUS_WORDS: Record<ReadStatus, string> = {
  full: "Read in full",
  partly: "Partly read",
  reading: "Reading",
  copy: "Copy",
  not_read: "Not read yet",
  unchecked: "Read, counts not checked",
}

/** What each status means, for the pill's hover. */
export const READ_STATUS_MEANING: Record<ReadStatus, string> = {
  full: "Every record in the report is in Loupe and the counts agree with the report’s own.",
  partly: "Reading stopped before the end of the report, or the counts do not agree with it. Records after that point are not in Loupe, so finding nothing there does not mean nothing happened.",
  reading: "Loupe is reading this report. Its counts fill in as it reads.",
  copy: "The same report as one already in the case. Its records are shown once, under the first.",
  not_read: "No records from this report are in Loupe yet.",
  unchecked: "Read to the end, but its counts have not been compared with the report’s own.",
}

const READING_STATES = new Set(["uploaded", "capturing", "captured", "interpreting", "building_views", "queued"])

/** The status of a phone from its summary. A copy is known only to the screen that found it, so it is passed in. */
export function readStatusOf(p: Pick<PhoneSummary, "state" | "standing"> & { reconciliation?: string | null; capture_state?: string | null }, opts: { copy?: boolean } = {}): ReadStatus {
  if (opts.copy) return "copy"
  // read to the end, then the counts did not agree with the report's: partly read, not "not read"
  if (p.capture_state === "reconciliation_failed") return "partly"
  if (p.state === "failed") return "not_read"
  if (READING_STATES.has(p.state)) return "reading"
  if (p.state === "partial" || p.reconciliation === "failed") return "partly"
  if (p.reconciliation === "exact") return "full"
  return "unchecked"
}

/** "Reading: 356 of 869 MB, about 6 minutes left" from the parts a screen knows; "Reading" alone when it knows none. */
export function readingProgressWords(progress: { done?: number; total?: number; unit?: string; fraction?: number | null; left?: string | null }): string {
  const parts: string[] = []
  if (progress.done != null && progress.total != null) parts.push(`${progress.done.toLocaleString("en-US")} of ${progress.total.toLocaleString("en-US")}${progress.unit ? ` ${progress.unit}` : ""}`)
  else if (progress.fraction != null) parts.push(`${Math.floor(progress.fraction * 100)}%`)
  if (progress.left) parts.push(progress.left)
  return parts.length ? `${READ_STATUS_WORDS.reading}: ${parts.join(", ")}` : READ_STATUS_WORDS.reading
}
