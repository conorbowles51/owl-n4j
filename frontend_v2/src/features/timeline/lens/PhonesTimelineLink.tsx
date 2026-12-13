import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { phonesTimelineHref } from "./phones-timeline-href"

/**
 * Where the Timeline's Phones switch was (cf-phonetime, 13 Dec 2026). Phone records are on the case Timeline only
 * when a person adds one; every phone's records in time order are on the phones timeline, which this opens for the
 * same dates.
 */
export function PhonesTimelineLink({ caseId, from, to }: { caseId: string; from: string | null; to: string | null }) {
  return (
    <Button asChild size="sm" variant="outline" title="Every phone's messages, calls and places in time order. Phone records join this Timeline only when someone adds one.">
      <Link to={phonesTimelineHref(caseId, from, to)}>Timeline of the phones</Link>
    </Button>
  )
}
