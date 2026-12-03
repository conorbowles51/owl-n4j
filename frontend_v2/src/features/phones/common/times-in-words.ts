import { COMMON_ZONES, zoneOptionLabel } from "../ui/zone-choice"

/** The words of the control's choices, apart so tests and the guide read the same words. */
export function timesInChoices(caseZone: string, caseBasis: string, own: string | null) {
  const caseWords = `${zoneOptionLabel(caseZone)} (the case’s${caseBasis === "case_setting" ? "" : ", not confirmed"})`
  const mine = COMMON_ZONES.filter((z) => z.zone !== caseZone).map((z) => ({ value: `me:${z.zone}`, label: `${z.label} (just for me)` }))
  const value = own && own !== caseZone ? `me:${own}` : "case"
  return { caseWords, mine, value }
}

/** Sent on ``document`` after anyone's zone changes, so lists outside the query cache read again. */
export const VIEW_ZONE_CHANGED = "loupe:view-zone-changed"
