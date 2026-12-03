import { useQuery } from "@tanstack/react-query"
import { useMemo } from "react"
import { phonesQuery } from "../phones-query"
import { tagPhone, type TaggedPhone } from "./phone-tag"

export interface CasePhoneTags {
  /** Every phone of the case in the case's order, replaced reports last. */
  phones: TaggedPhone[]
  /** The phones a screen offers (replaced reports left out). */
  active: TaggedPhone[]
  byId: Map<string, TaggedPhone>
  loading: boolean
}

/** The case's phones as tags (pd-found A). Shares the phone list query with the sidebar, so it costs no extra request. */
export function useCasePhoneTags(caseId: string | undefined): CasePhoneTags {
  const q = useQuery({ ...phonesQuery(caseId), enabled: !!caseId, staleTime: 60_000 })
  return useMemo(() => {
    const phones = (q.data?.phones ?? []).map((p, i) => tagPhone(p, i))
    return { phones, active: phones.filter((p) => p.active), byId: new Map(phones.map((p) => [p.id, p])), loading: q.isLoading }
  }, [q.data, q.isLoading])
}
