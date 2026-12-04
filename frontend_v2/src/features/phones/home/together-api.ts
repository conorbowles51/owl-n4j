import { fetchAPI } from "@/lib/api-client"

/**
 * Several phones together (pd-multi): where a partly read phone stopped, from pd-facts' completeness answer
 * (GET /api/phones/<id>/facts/completeness, headless/phones-design/FACTS.md). Asked only for phones whose status is
 * "Partly read", so a phone read in full costs nothing.
 */
export interface PhoneStop {
  /** The latest record Loupe read, as an instant; records after it are the most likely to be missing. */
  last_read_instant: string | null
  /** "Friday 14 June 2024" */
  last_read_day: string | null
  /** "Reading stopped in the report's Passwords, at entry 3." */
  words: string | null
  means: string | null
}

export interface Completeness {
  whole?: boolean
  line?: string
  stop?: PhoneStop | null
}

export function completenessQuery(caseId: string, extractionId: string) {
  return {
    queryKey: ["phone-facts", "completeness", caseId, extractionId],
    queryFn: () => fetchAPI<Completeness>(`/api/phones/${encodeURIComponent(extractionId)}/facts/completeness?case_id=${encodeURIComponent(caseId)}`, { read: true }),
    staleTime: 5 * 60_000,
    retry: 1,
  }
}

/** The one line above the list for a partly read phone that is on. */
export function partlyReadWords(tag: string, stop: PhoneStop | null | undefined): string {
  if (stop?.last_read_day) return `${tag} is only partly read. The latest record Loupe read from it is from ${stop.last_read_day}, so later records may be missing.`
  return `${tag} is only partly read, so some of its records are not here.`
}

/** A week (its Monday, "2024-03-04T00:00:00") that starts after the phone's latest record read: drawn as not read
 * yet. The week holding that record is drawn as counted. */
export function weekNotRead(wall: string, stop: PhoneStop | null | undefined): boolean {
  if (!stop?.last_read_instant) return false
  return wall.slice(0, 10) > stop.last_read_instant.slice(0, 10)
}
