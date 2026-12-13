import { zoneName } from "@/lib/evidence-time"

/**
 * The words and choices of the case time zone control (CaseZonePicker): the common US zones first, then UTC, then
 * every other zone the browser knows. The zone is the case's, chosen once by a person; until then the backend proposes
 * one from the phones' reports (streams.propose_zone) and says where it came from.
 */
export const COMMON_ZONES: { zone: string; label: string }[] = [
  { zone: "America/New_York", label: "Eastern Time" },
  { zone: "America/Chicago", label: "Central Time" },
  { zone: "America/Denver", label: "Mountain Time" },
  { zone: "America/Phoenix", label: "Arizona (Mountain Time, no daylight saving)" },
  { zone: "America/Los_Angeles", label: "Pacific Time" },
  { zone: "America/Anchorage", label: "Alaska Time" },
  { zone: "Pacific/Honolulu", label: "Hawaii Time" },
  { zone: "America/Puerto_Rico", label: "Atlantic Time (Puerto Rico)" },
  { zone: "UTC", label: "UTC" },
]

export interface CaseZone {
  name: string
  basis: string
  note: string | null
  confirmed?: boolean
}

/** The option text for a zone: the common name, with the city when it is not the usual zone for that name. */
export function zoneOptionLabel(zone: string): string {
  const common = COMMON_ZONES.find((z) => z.zone === zone)
  if (common) return common.label
  const name = zoneName(zone)
  const city = (zone.split("/").pop() ?? zone).replace(/_/g, " ")
  return name.endsWith(" time") ? name : `${name} (${city})`
}

/** The other zones, after the common ones, without repeats; the zone in effect is kept even if the browser lacks it. */
export function otherZones(all: string[], current: string): string[] {
  const common = new Set(COMMON_ZONES.map((z) => z.zone))
  const rest = new Set(all.filter((z) => !common.has(z) && z !== "Etc/UTC"))
  if (!common.has(current)) rest.add(current)
  return [...rest].sort()
}

export type ZoneState = "chosen" | "proposed" | "unset"

export function zoneState(z: CaseZone): ZoneState {
  if (z.basis === "case_setting") return "chosen"
  if (z.basis === "proposed_from_reports") return "proposed"
  return "unset"
}

/** The one sentence behind the marker beside the control. */
export function zoneExplanation(z: CaseZone, by: string | null, at: string | null, canEdit: boolean): string {
  const state = zoneState(z)
  if (state === "chosen") {
    const who = by ? ` by ${by}` : ""
    const when = at ? ` on ${at.slice(0, 10)}` : ""
    return `Chosen for this case${who}${when}. Every phone screen, export and the case timeline use it.`
  }
  const base = z.note ?? "No time zone has been chosen for this case, so times are shown in UTC."
  return canEdit ? base : `${base} Someone who can edit this case can set it, on the phones’ Set up page.`
}

/** The short word beside the control: nothing once chosen. */
export function zoneMark(z: CaseZone): string | null {
  const state = zoneState(z)
  return state === "proposed" ? "From the phones’ reports" : state === "unset" ? "No case zone set yet" : null
}
