import { ApiError, fetchAPI } from "@/lib/api-client"

/** A phone's chronology (backend services/phone/chronology.py): days in the case time zone, one day's records. */
export const CHRONO_KINDS = ["messages", "calls", "navigation", "locations", "emails", "media", "web", "app_use", "apps", "accounts", "device", "sensor", "other"] as const
export type ChronoKind = (typeof CHRONO_KINDS)[number]
export const DEFAULT_CHRONO_KINDS: ChronoKind[] = ["messages", "calls", "navigation", "locations"]

export interface ChronoZone { name: string; label: string; basis: string; note: string | null; day_label?: string | null }

export interface ChronoDays {
  case_id: string
  phones: string[]
  zone: ChronoZone
  kinds: { key: ChronoKind; label: string; count: number; on: boolean }[]
  days: { day: string; header: string; count: number; by_kind: Partial<Record<ChronoKind, number>> }[]
  total: number
  no_time: number
}

export interface ChronoItem {
  uid: string
  record_uid: string
  source: "comm" | "other"
  kind: ChronoKind
  kind_label: string
  phone: { extraction_id: string; label: string }
  time: { instant: string | null; row: string; full: string; offset_present: boolean; zone_decided?: boolean }
  app: string | null
  direction: string | null
  who: string | null
  what: string
  /** Who or what it came from, in words ("WhatsApp, from Nell", "Location from Apple Maps"). */
  who_words?: string | null
  /** What it says, as the report wrote it (a message's text, a place's address, a search's words). */
  what_words?: string
  thread: { thread_key: string; title: string | null } | null
  attachments: number
  deleted: boolean
  model_type: string | null
  where: { lat: number; lon: number; radius_m: number | null; text: string } | null
  on_case_timeline: string | null
}

export interface ChronoDay {
  case_id: string
  phones: string[]
  day: string | null
  header: string
  zone: ChronoZone
  counts: Partial<Record<ChronoKind, number>>
  total: number
  items: ChronoItem[]
  places: { record_uid: string; at: string | null; lat: number; lon: number; radius_m: number | null; kind: ChronoKind; phone: string }[]
}

function q(caseId: string, phones: string[], kinds: ChronoKind[], extra: Record<string, string> = {}) {
  return new URLSearchParams({ case_id: caseId, phones: phones.join(","), kinds: kinds.join(","), ...extra }).toString()
}

export function chronoDaysQuery(caseId: string, phones: string[], kinds: ChronoKind[]) {
  return {
    queryKey: ["phone-chrono-days", caseId, phones, kinds],
    queryFn: ({ signal }: { signal?: AbortSignal }) => fetchAPI<ChronoDays>(`/api/phones/chronology/days?${q(caseId, phones, kinds)}`, { signal }),
  }
}

export function chronoDayQuery(caseId: string, phones: string[], kinds: ChronoKind[], day: string | null) {
  return {
    queryKey: ["phone-chrono-day", caseId, phones, kinds, day],
    queryFn: ({ signal }: { signal?: AbortSignal }) =>
      fetchAPI<ChronoDay>(`/api/phones/chronology/day?${q(caseId, phones, kinds, day ? { day } : {})}`, { signal }),
  }
}

export function locateRecord(caseId: string, recordUid: string) {
  return fetchAPI<{ extraction_id: string; day: string | null; record_uid: string }>(
    `/api/phones/chronology/locate?${new URLSearchParams({ case_id: caseId, record_uid: recordUid })}`,
  )
}

interface Preview { revision: string; ready: number; already_added: number; undated: number }
export interface AddReceipt { added: number; already_added: number; undated: number; event_keys: string[] }

/** Add phone records to the case Timeline: the Timeline's own review then save, with each record's link kept. */
export async function addToCaseTimeline(caseId: string, recordUids: string[]): Promise<AddReceipt> {
  const url = `/api/timeline/entries?${new URLSearchParams({ case_id: caseId })}`
  const body = { source_kind: "phone_record", source_ids: recordUids }
  const preview = await fetchAPI<Preview>(url.replace("entries?", "entries/preview?"), { method: "POST", body })
  return fetchAPI<AddReceipt>(url, { method: "POST", body: { ...body, expected_revision: preview.revision } })
}

/** Take a phone record a person added off the case Timeline, in one step. */
export async function removeFromCaseTimeline(caseId: string, eventKey: string) {
  return fetchAPI<{ removed: number }>(`/api/timeline/entries?${new URLSearchParams({ case_id: caseId, event_key: eventKey })}`, { method: "DELETE" })
}

/** The server's own plain sentence when it gave one, else the fallback. */
export function chronoError(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const d = (error.data as { detail?: unknown } | undefined)?.detail
    if (typeof d === "string" && d.length < 300) return d
    if (d && typeof d === "object" && typeof (d as { text?: unknown }).text === "string") return (d as { text: string }).text
  }
  return fallback
}

export function addedWords(r: AddReceipt): string {
  const parts = []
  if (r.added) parts.push(`${r.added} added to the case timeline`)
  if (r.already_added) parts.push(`${r.already_added} already on it`)
  if (r.undated) parts.push(`${r.undated} left off: no time recorded, so there is no place for ${r.undated === 1 ? "it" : "them"} on the timeline`)
  return parts.join("; ") + "."
}

/** The time zone in one sentence: the case's chosen zone, or the zone in use and why. */
export function zoneWords(z: { label: string; basis: string; note: string | null }): string {
  if (z.basis === "case_setting") return `Times are ${z.label}, the case time zone.`
  return z.note ? `Times are ${z.label}. ${z.note}` : `Times are ${z.label}.`
}
