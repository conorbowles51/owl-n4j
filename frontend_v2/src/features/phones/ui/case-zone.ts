import { createContext, useContext } from "react"
import { useQuery } from "@tanstack/react-query"
import { getSettings } from "../api"

/** The case time zone (chosen, proposed or UTC) for screens outside the phone lists, e.g. the case timeline's cards. */
export function useCaseZoneName(caseId: string | undefined): string {
  const q = useQuery({ queryKey: ["phone-settings", caseId], queryFn: () => getSettings(caseId!), enabled: !!caseId, staleTime: 60_000 })
  return q.data?.effective.name ?? "UTC"
}

/** Passes the case zone to deep, memoised rows (EventCard) without threading a prop through every list. */
export const CaseZoneContext = createContext("UTC")
export const useCaseZoneContext = () => useContext(CaseZoneContext)
