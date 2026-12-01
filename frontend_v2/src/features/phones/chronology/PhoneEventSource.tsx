import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link, useParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { chronoError, removeFromCaseTimeline } from "./chrono-api"
import { dayHref } from "./day-link"

/** On the case timeline, a phone record a person added: which phone it came from, a way back to that phone's day at
 * the record, and Remove from case timeline in one click (lx-phonechrono C). */
export function PhoneEventSource({ eventKey, recordUid, extractionId, phoneLabel, date }: {
  eventKey: string
  recordUid: string
  extractionId?: string | null
  phoneLabel?: string | null
  date: string
}) {
  const { id: caseId = "" } = useParams()
  const qc = useQueryClient()
  const remove = useMutation({
    mutationFn: () => removeFromCaseTimeline(caseId, eventKey),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["timeline", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-chrono-day", caseId] })
    },
  })
  const stop = (e: React.MouseEvent) => e.stopPropagation()
  return (
    <span className="flex flex-wrap items-center gap-x-2" onClick={stop}>
      <span>From the phone{phoneLabel ? `: ${phoneLabel}` : ""}</span>
      {extractionId && (
        <Link className="underline" to={dayHref(caseId, extractionId, { day: date, record: recordUid })}>
          Show in the phone's day
        </Link>
      )}
      <Button size="sm" variant="link" className="h-auto p-0 text-xs" disabled={remove.isPending} onClick={() => remove.mutate()}>
        Remove from case timeline
      </Button>
      {remove.isError && <span role="alert">{chronoError(remove.error, "It could not be removed. Try again.")}</span>}
    </span>
  )
}
