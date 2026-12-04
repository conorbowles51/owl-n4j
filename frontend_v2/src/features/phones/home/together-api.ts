import type { PhoneFactsStop } from "../common"

/**
 * Several phones together (pd-multi): words and weeks for a partly read phone, from where its reading stopped
 * (pd-facts' completeness answer through the shared phoneFactsQuery, headless/phones-design/FACTS.md). Asked only
 * for phones whose status is "Partly read", so a phone read in full costs nothing.
 */
type Stop = Pick<PhoneFactsStop, "last_read_instant" | "last_read_day">

/** The one line above the list for a partly read phone that is on. */
export function partlyReadWords(tag: string, stop: Stop | null | undefined): string {
  if (stop?.last_read_day) return `${tag} is only partly read. The latest record Loupe read from it is from ${stop.last_read_day}, so later records may be missing.`
  return `${tag} is only partly read, so some of its records are not here.`
}

/** A week (its Monday, "2024-03-04T00:00:00") that starts after the phone's latest record read: drawn as not read
 * yet. The week holding that record is drawn as counted. */
export function weekNotRead(wall: string, stop: Stop | null | undefined): boolean {
  if (!stop?.last_read_instant) return false
  return wall.slice(0, 10) > stop.last_read_instant.slice(0, 10)
}
