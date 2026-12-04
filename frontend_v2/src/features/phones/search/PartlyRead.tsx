import { useQuery } from "@tanstack/react-query"
import { formatDate, phoneFactsQuery, useViewZone, type TaggedPhone } from "@/features/phones/common"

interface Limit { message: string; phone?: unknown; state?: unknown }

/** A phone in scope still being read, or only partly read: said on the scope line, with the last day read when the
 * phone's facts give it (pd-facts completeness), so no total is taken as whole. */
export function PartlyRead({ caseId, limit, tags }: { caseId: string; limit: Limit; tags: Map<string, TaggedPhone> }) {
  const phone = typeof limit.phone === "string" ? limit.phone : null
  const partly = limit.state === "partial" || limit.state === "failed"
  const facts = useQuery({ ...phoneFactsQuery(caseId, phone ?? "", "completeness"), enabled: !!phone && partly, retry: false, staleTime: 300_000 })
  const tag = phone ? tags.get(phone)?.tag : undefined
  const { zone } = useViewZone(caseId)
  const last = facts.data?.stop?.last_read_instant
  const words = !tag
    ? limit.message
    : partly
      ? last
        ? `${tag} is partly read: nothing from it after ${formatDate(last, zone)} is searched yet`
        : `${tag} is partly read: its results are incomplete`
      : `${tag} is still being read: its results will grow`
  return <span role="status" className="text-xs font-medium text-status-warning">{words}</span>
}
