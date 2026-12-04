import { fetchAPI } from "@/lib/api-client"

/** Set up the phones (pd-trust D): GET /api/phones/set-up-page (backend services/phone/setup_page.py). */

export interface OwnerClue { what: string; value: string | null; source: string }

export interface OwnerRow {
  extraction_id: string
  tag: string
  short_name: string
  label: string
  device: { make?: string | null; model?: string | null } | string | null
  state: "suggested" | "unknown" | "reading" | "unread" | "confirmed"
  who: string | null
  suggested: boolean
  suggested_words?: string | null
  clues: OwnerClue[]
  clues_more?: number
  identity_key: string | null
  set_link?: string
  by?: string | null
  on?: string | null
}

export interface SameRow {
  id: string
  who: string
  why: string
  level: string | null
  identity_keys: string[]
  dossier_id: string | null
  new_person_name: string | null
  reasons: string[]
  expected_revision: string
}

export interface Problem { kind: "partly_read" | "unread" | "differs"; extraction_id: string; tag: string; title: string; words: string; link: string | null }

export interface SetupPageData {
  case_id: string
  count: number
  count_words: string
  owners: OwnerRow[]
  confirmed: OwnerRow[]
  zone: { name: string; state: "chosen" | "proposed" | "unset"; note: string | null; proposal: { family: string; agree: number; phones: number } | null }
  same: SameRow[]
  same_faint: number
  problems: Problem[]
  phones: number
}

export const setupPageQuery = (caseId: string) => ({
  queryKey: ["phone-set-up-page", caseId],
  queryFn: () => fetchAPI<SetupPageData>(`/api/phones/set-up-page?case_id=${encodeURIComponent(caseId)}`),
  staleTime: 30_000,
})

/** "Moto G Power" from the device the phone list sends, or nothing. */
export function deviceWords(d: OwnerRow["device"]): string | null {
  if (!d) return null
  if (typeof d === "string") return d
  return [d.make, d.model].filter(Boolean).join(" ") || null
}

/** The reason a one-click confirm records, in the person's name, from what was on screen. */
export function confirmReason(o: OwnerRow): string {
  const clues = o.clues.slice(0, 3).map((c) => `${c.what}${c.value ? ` ${c.value}` : ""} (${c.source})`).join("; ")
  return `Confirmed Loupe's suggestion on Set up after seeing its clues${clues ? `: ${clues}` : ""}.`
}
