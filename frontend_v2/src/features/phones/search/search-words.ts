import { identifierText } from "@/features/phones/lib/labels"
import type { ParticipantLabelData } from "@/features/phones/schemas"
import type { PhoneHit } from "./api"

/** Words shared by Search every phone and Between two people (pd-search). */

/** Between two people: the first person, the second (null: the picker shows who the first is most in touch with),
 * and the phones in scope (none: every phone). */
export function betweenHref(caseId: string, a: string[], b: string[] | null, phones: string[] = []) {
  const q = new URLSearchParams()
  if (a.length) q.set("a", a.join(","))
  if (b?.length) q.set("b", b.join(","))
  if (phones.length) q.set("phones", phones.join(","))
  const s = q.toString()
  return `/cases/${encodeURIComponent(caseId)}/phones/between${s ? `?${s}` : ""}`
}

/** The name a button calls a person by: their first name, or the whole name when it is a number or one word. */
export function personName(name: string) {
  const first = name.trim().split(/\s+/)[0] ?? name
  return /\d/.test(first) || first.length < 2 ? name : first
}

/** A participant in a few words: the name, else the number or address, else that the phone's owner is not named. */
export function shortLabel(l: ParticipantLabelData | null | undefined): string | null {
  if (!l) return null
  if (l.name) return l.name
  const id = identifierText(l.identifier)
  if (id) return id
  return l.is_owner ? "the phone's owner" : "someone not named"
}

/** "Dorian Pell → Front desk": who wrote to whom; "→ Rafa Q" when the report names no sender. */
export function whoWords(hit: Pick<PhoneHit, "sender" | "receivers">): string | null {
  const from = shortLabel(hit.sender)
  const to = (hit.receivers ?? []).map(shortLabel).filter(Boolean) as string[]
  if (!from && !to.length) return null
  const toWords = to.length > 3 ? `${to.slice(0, 2).join(", ")} and ${to.length - 2} more` : to.join(", ")
  return `${from ?? "Sender not recorded"} → ${toWords || "no receiver recorded"}`
}

/** A report's placeholder for "no date" (year 1, as some reports write it) is not a date to show as one. */
export function usableInstant(iso: string | null | undefined): boolean {
  return !!iso && Number(iso.slice(0, 4)) >= 1900
}

/** When a hit happened, in words: its date and time, what the report gave when that is a placeholder, else that no
 * time is recorded. */
export function hitWhenWords(instant: string | null | undefined, format: (iso: string) => string): string {
  if (!instant) return "No time recorded"
  return usableInstant(instant) ? format(instant) : `No usable date (the report gives ${instant.slice(0, 10)})`
}
