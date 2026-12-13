import { fetchAPI } from "@/lib/api-client"

/**
 * A phone's facts (pd-facts; headless/phones-design/FACTS.md): the one source of every number on the phone screens.
 * `GET /api/phones/<id>/facts/<section>?case_id=`. Screens read their counts here and never count rows themselves.
 * Only the fields screens use are typed; the server sends more.
 */

export type FactsSection = "counts" | "shape" | "people" | "completeness" | "owner" | "attachments"

export interface FactsList { screen: "conversations" | "records" | "media"; [key: string]: unknown }

export interface FactsPart { key: string; label: string; count: number; link: string | null; list: FactsList | null }

export interface FactsTile extends FactsPart {
  parts: FactsPart[]
  overlap: number
  overlap_words?: string | null
}

/** A count that opens a Media list (pd-media). */
export interface FactsMediaCount { count: number; link: string; list: FactsList }

/** One place files came from, within a kind (pd-media): camera, chats, screenshot, web, system, other. */
export interface FactsMediaSource extends FactsMediaCount { key: string; label: string; deleted: FactsMediaCount }

/** A kind tab of the Media page (all, pictures, video, audio). Its sources add up to its count. */
export interface FactsMediaKind extends FactsMediaCount {
  key: "all" | "pictures" | "video" | "audio"
  label: string
  categories: string[]
  deleted: FactsMediaCount
  sources: FactsMediaSource[]
}

export interface PhoneFactsCounts {
  extraction_id: string
  state: string
  partial_words?: string | null
  tiles: FactsTile[]
  /** The Media page's counts (pd-media); absent from answers kept before it shipped. */
  media?: { kinds: FactsMediaKind[] }
}

export interface FactsDay {
  day: string
  header: string
  count: number
  by_kind: { messages: number; calls: number; navigation: number; locations: number }
  link: string | null
}

export interface FactsWeek extends Omit<FactsDay, "day" | "header"> { week: string; last_day: string; words: string }

export interface FactsGap {
  first_day: string
  last_day: string
  days: number
  words: string
  before: { day: string; link: string } | null
  after: { day: string; link: string } | null
}

export interface PhoneFactsShape {
  extraction_id: string
  zone: { name: string; label: string; basis: string; note: string | null }
  total: number
  no_time: number
  no_time_link?: string | null
  first_day: string | null
  last_day: string | null
  weeks?: FactsWeek[]
  busiest_days?: FactsDay[]
  gaps?: FactsGap[]
}

export interface FactsPerson {
  identity_key: string
  text: string
  saved_as: string | null
  identifier: string | null
  person_linked: boolean
  events: number
  messages: number
  calls: number
  other: number
  last_instant: string | null
  link: string
  messages_link: string
  calls_link: string
}

/** Another phone of the case whose owner this phone is in touch with: this phone's messages and calls with them. */
export interface FactsOtherPhone {
  extraction_id: string
  owner_keys: string[]
  messages: number
  calls: number
  messages_link: string
  calls_link: string
}

export interface PhoneFactsPeople {
  extraction_id: string
  total: number
  items: FactsPerson[]
  everyone_link: string
  phones?: FactsOtherPhone[]
}

export interface PhoneFactsOwner {
  extraction_id: string
  confirmed: { name: string | null; number: string | null; by: string | null; on: string | null; reason: string | null } | null
  suggested: { name: string; words: string } | null
  suggested_number: { identity_key: string; text: string; words: string } | null
  suggested_words: string | null
  clues: { kind: string; what: string; value: string; source: string; where: string }[]
  clues_total: number
  set_link: string
  state: string
}

export interface PhoneFactsStop {
  line: number | null
  words: string
  records_read: number | null
  /** The latest record read, as an instant: records after it are the most likely to be missing. */
  last_read_instant: string | null
  last_read_day: string | null
  extracted: string | null
  missing_words: string
  means: string
}

/** One Reader category beside Loupe's count (lx-phonecheck's table). `state` "stopped" marks the category reading
 * stopped in; `why` is empty when the category matches and opens in full. */
export interface PhoneFactsCheckRow {
  model_type: string
  reader_name: string
  section: string
  name_from: string
  report: number
  kept: number
  deleted: number
  shown: number | null
  reason: string
  why: string | null
  link: string
  state: "same" | "fewer" | "more" | "stopped"
  state_words: string
}

export interface PhoneFactsCompleteness {
  extraction_id: string
  whole: boolean
  line: string
  records_report: number | null
  records_kept: number | null
  differences: number
  stop: PhoneFactsStop | null
  state: string
  rows?: PhoneFactsCheckRow[]
  files?: { report: number; kept: number; same: boolean; link: string }
  /** The answer first (pd-trust A): one headline with numbers, then what is missing and what it means. */
  answer?: { state: "complete" | "differs" | "partly"; headline: string; detail: string | null; means: string | null }
  /** Reading the report again: offered (`can`) or why it would not help. Null for a report read in full. */
  again?: { can: boolean; button: string | null; words: string; why?: string | null } | null
  counted_words?: string
}

/** The files this phone's messages refer to, by whether Loupe shows each and, when not, why (the call notes of 13 Dec).
 * ``not_read``: files the report includes that Loupe did not read, Loupe's fault; ``complete`` is false while any. */
export interface PhoneFactsAttachments {
  extraction_id: string
  state: string
  shown: number
  deleted_on_phone: number
  not_in_report: number
  not_read: number
  words: string | null
  labels: Record<"deleted_on_phone" | "not_in_report" | "not_read", string>
  complete: boolean
}

type SectionBody = { counts: PhoneFactsCounts; shape: PhoneFactsShape; owner: PhoneFactsOwner; completeness: PhoneFactsCompleteness; people: PhoneFactsPeople; attachments: PhoneFactsAttachments }

/** One section of one phone's facts, as a react-query options object. The server keeps each answer until the phone
 * changes, so a long staleTime costs nothing in freshness that matters on screen. */
export function phoneFactsQuery<S extends FactsSection>(caseId: string, extractionId: string, section: S) {
  return {
    queryKey: ["phone-facts", caseId, extractionId, section] as const,
    queryFn: () => fetchAPI<SectionBody[S]>(`/api/phones/${encodeURIComponent(extractionId)}/facts/${section}?case_id=${encodeURIComponent(caseId)}`),
    staleTime: 60_000,
  }
}

/** A tile by its key ("messages", "calls", "pictures_video", "places", ...), or undefined. */
export function factsTile(counts: PhoneFactsCounts | undefined, key: string): FactsTile | undefined {
  return counts?.tiles.find((t) => t.key === key)
}
