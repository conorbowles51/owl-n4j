import type { EvidenceFileRecord } from "@/types/evidence.types"

/** A processed file whose engine read left some parts unread for people, places and facts: which parts, and how to
 * read them (backend evidence_job_sync, from the engine's unread_parts_note). Never shown as wholly read. */
export function PartlyReadNotice({ file }: { file: Pick<EvidenceFileRecord, "partly_read"> }) {
  if (!file.partly_read) return null
  return (
    <p className="rounded-lg border border-status-warning/50 bg-status-warning-soft p-3 text-xs leading-relaxed" data-testid="partly-read">
      {file.partly_read}
    </p>
  )
}
