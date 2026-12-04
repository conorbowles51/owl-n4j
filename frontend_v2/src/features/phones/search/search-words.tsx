import { useQuery } from "@tanstack/react-query"
import { formatDate, phoneFactsQuery, useViewZone, type TaggedPhone } from "@/features/phones/common"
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

interface Limit { message: string; phone?: unknown; state?: unknown }

/** A phone in scope still being read, or only partly read: said on the scope line, with the last day read when the
 * phone's facts give it (pd-facts completeness), so no total is taken as whole. */
export function PartlyRead({ caseId, limit, tags }: { caseId: string; limit: Limit; tags: Map<string, TaggedPhone> }) {
  const phone = typeof limit.phone === "string" ? limit.phone : null
  const partly = limit.state === "partial" || limit.state === "failed"
  const facts = useQuery({ ...phoneFactsQuery(caseId, phone ?? "", "completeness"), enabled: !!phone && partly, retry: false, staleTime: 300_000 })
  const tag = phone ? tags.get(phone)?.tag : undefined
  const { zone } = useViewZone(caseId)
  const last = facts.data?.stop?.last_read_instant
  const words = !tag
    ? limit.message
    : partly
      ? last
        ? `${tag} is partly read: nothing from it after ${formatDate(last, zone)} is searched yet`
        : `${tag} is partly read: its results are incomplete`
      : `${tag} is still being read: its results will grow`
  return <span role="status" className="text-xs font-medium text-status-warning">{words}</span>
}
