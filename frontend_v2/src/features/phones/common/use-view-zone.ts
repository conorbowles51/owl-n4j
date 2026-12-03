import { useQuery } from "@tanstack/react-query"
import { phoneSettingsQuery } from "../phone-queries"

export interface ViewZone {
  /** The zone this person's screens show: their own view zone when they chose one, else the case's. */
  zone: string
  /** The case's zone, which exports and everyone else use. */
  caseZone: string
  /** This person's own choice, or null when they follow the case. */
  own: string | null
  /** How the case's zone was set: "case_setting" (a person chose it), "proposed_from_reports" or "utc_default". */
  caseBasis: string
  loaded: boolean
}

/**
 * The zone to format times in on a phone screen (pd-found D). Format every time on a phone screen with ``zone``; the
 * server already answers lists in it, because each phone screen request follows the asking person's own view zone.
 * Exports use ``caseZone``.
 */
export function useViewZone(caseId: string | undefined): ViewZone {
  const q = useQuery({ ...phoneSettingsQuery(caseId ?? ""), enabled: !!caseId, staleTime: 60_000 })
  const d = q.data
  const caseEff = d?.case_effective ?? d?.effective
  return {
    zone: d?.effective?.name ?? "UTC",
    caseZone: caseEff?.name ?? "UTC",
    own: d?.own_zone ?? null,
    caseBasis: caseEff?.basis ?? "utc_default",
    loaded: !!d,
  }
}
