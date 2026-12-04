import { fetchAPI } from "@/lib/api-client"
import type { SearchHit } from "@/features/search/api"

/** Check a record yourself (pd-trust B): GET /api/phones/<id>/record-check (backend services/phone/record_check.py). */

export interface CheckedRecord {
  record_uid: string
  model_type: string
  category: string
  entry: number
  cellebrite_id: string | null
  title: string | null
  when: string | null
  deleted: boolean
  partial: boolean
  fields: { name: string; text: string }[]
  link: string
}

export interface RecordCheck {
  query: string
  how: "id" | "number" | "words" | null
  headline: string | null
  found: CheckedRecord[]
  hits: (SearchHit & { where?: string; deleted?: boolean; event_uid?: string; app?: string | null; instant?: string | null })[]
  total?: number
  more?: number
  why: string | null
}

export function recordCheck(caseId: string, extraction: string, q: string, category?: string, signal?: AbortSignal) {
  const p = new URLSearchParams({ case_id: caseId, q })
  if (category) p.set("category", category)
  return fetchAPI<RecordCheck>(`/api/phones/${encodeURIComponent(extraction)}/record-check?${p}`, { signal })
}

export function readAgain(extraction: string) {
  return fetchAPI<{ job_id: string; message: string }>(`/api/phone-extractions/${encodeURIComponent(extraction)}/read-again`, { method: "POST" })
}

/** How a found record is named: "Entry 42 of Contacts" with its title when it has one. */
export function recordName(r: CheckedRecord): string {
  return `Entry ${r.entry.toLocaleString("en-US")} of ${r.category}${r.title ? `: ${r.title}` : ""}`
}

/** Where the system owner sees a phone's real problems: Set up's own section. */
export function systemOwnerPath(caseId: string) {
  return `/cases/${encodeURIComponent(caseId)}/phones/set-up#for-system-owner`
}
