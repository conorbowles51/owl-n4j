import { cn } from "@/lib/cn"
import { READ_STATUS_MEANING, READ_STATUS_WORDS, readingProgressWords, type ReadStatus } from "./read-status"

const TONE: Record<ReadStatus, string> = {
  full: "bg-status-success-soft text-status-success",
  partly: "bg-status-error-soft text-status-error",
  reading: "bg-status-info-soft text-status-info",
  copy: "bg-status-neutral-soft text-foreground",
  not_read: "bg-status-warning-soft text-foreground",
  unchecked: "bg-status-neutral-soft text-foreground",
}

/**
 * How far a phone report has been read (pd-found C): one pill, one set of words (``READ_STATUS_WORDS``), the meaning
 * on hover. "Reading" carries its progress in words and a bar; the words carry the meaning, the colour only helps.
 */
export function StatusPill({ status, progress, note, className }: {
  status: ReadStatus
  /** For "Reading": counts, a fraction (0 to 1) and the time left, as known. */
  progress?: { done?: number; total?: number; unit?: string; fraction?: number | null; left?: string | null }
  /** A short line under the pill ("Counts match Reader", "6,228 records not read yet"). */
  note?: string
  className?: string
}) {
  const words = status === "reading" && progress ? readingProgressWords(progress) : READ_STATUS_WORDS[status]
  const fraction = status === "reading" ? progress?.fraction ?? (progress?.done != null && progress?.total ? progress.done / progress.total : null) : null
  return (
    <span className={cn("inline-flex flex-col items-start gap-1", className)} data-read-status={status}>
      <span className={cn("inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold", TONE[status])} title={READ_STATUS_MEANING[status]}>
        {words}
      </span>
      {fraction != null && (
        <span className="h-1 w-28 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label={words} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor(fraction * 100)}>
          <span className="block h-full bg-status-info" style={{ width: `${Math.min(100, Math.max(0, fraction * 100))}%` }} />
        </span>
      )}
      {note && <span className="text-xs text-muted-foreground">{note}</span>}
    </span>
  )
}
