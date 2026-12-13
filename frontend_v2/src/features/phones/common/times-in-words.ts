import { COMMON_ZONES, zoneOptionLabel } from "../ui/zone-choice"

/** Where the case's zone came from, in a few words: a person chose it, Loupe took it from the phones' reports, or
 * nobody has set one and the times are in UTC. */
export function caseZoneSource(caseBasis: string): string {
  return caseBasis === "case_setting" ? "the case’s" : caseBasis === "proposed_from_reports" ? "from the phones’ reports" : "no case zone set yet"
}

/** The words of the control's choices, apart so tests and the guide read the same words. */
export function timesInChoices(caseZone: string, caseBasis: string, own: string | null) {
  const caseWords = `${zoneOptionLabel(caseZone)} (${caseZoneSource(caseBasis)})`
  const mine = COMMON_ZONES.filter((z) => z.zone !== caseZone).map((z) => ({ value: `me:${z.zone}`, label: `${z.label} (just for me)` }))
  const value = own && own !== caseZone ? `me:${own}` : "case"
  return { caseWords, mine, value }
}

/** Sent on ``document`` after anyone's zone changes, so lists outside the query cache read again. */
export const VIEW_ZONE_CHANGED = "loupe:view-zone-changed"
