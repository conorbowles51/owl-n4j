import { formatDate, formatDateSpan } from "@/lib/evidence-time"
import { factsTile, type PhoneFactsCompleteness, type PhoneFactsCounts, type PhoneFactsOwner, type PhoneFactsShape } from "../common/facts"
import { readStatusOf, type ReadStatus } from "../common/read-status"
import type { TaggedPhone } from "../common/phone-tag"
import type { PhoneSummary } from "../schemas"
import type { ReportProgress } from "./report-progress"

/**
 * The words of the Phones list (pd-list A; design Main): one row per phone and the "Needs you" list. Every number
 * comes from the phone's facts (pd-facts), never counted here. Pure functions, so the tests read the words.
 */

const n = (x: number) => x.toLocaleString("en-US")
const plural = (k: number, one: string, many = `${one}s`) => `${n(k)} ${k === 1 ? one : many}`

export function listWords(items: string[]): string {
  if (items.length <= 1) return items.join("")
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`
}

/** "Tuesday, December 1, 2026" (the facts' words) as "1 Dec 2026"; the server's words when they do not parse. */
function shortDay(words: string | null | undefined): string | null {
  if (!words) return null
  const t = Date.parse(words)
  return Number.isNaN(t) ? words : formatDate(new Date(t).toISOString().slice(0, 10))
}

export type OwnerTone = "confirmed" | "suggested" | "none"
export interface OwnerCell { name: string; state: string; tone: OwnerTone }

/** Whose phone, and who says so. A suggestion is the model's reading and is shown as one (it wears "Read by Loupe"). */
export function ownerCell(owner: PhoneFactsOwner | undefined, status: ReadStatus): OwnerCell | null {
  if (status === "reading" || status === "not_read") {
    if (!owner?.confirmed) return { name: "Not known yet", state: "Loupe looks for clues once it has read the report", tone: "none" }
  }
  if (!owner) return null
  const c = owner.confirmed
  if (c) {
    const on = shortDay(c.on)
    return { name: c.name ?? c.number ?? "Set by a person", state: `Confirmed by ${c.by ?? "a person"}${on ? `, ${on}` : ""}`, tone: "confirmed" }
  }
  if (owner.suggested) {
    const clues = owner.clues_total ? ` from ${plural(owner.clues_total, "clue")}` : ""
    return { name: `${owner.suggested.name}?`, state: `Suggested by Loupe${clues} · not confirmed`, tone: "suggested" }
  }
  if (owner.suggested_number) {
    return { name: `${owner.suggested_number.text}?`, state: "Number suggested by Loupe · not confirmed", tone: "suggested" }
  }
  return {
    name: "Not known",
    state: owner.clues_total ? `${plural(owner.clues_total, "clue")}, not enough to suggest anyone` : "No clues in the report",
    tone: "none",
  }
}

/** What the phone holds: messages, calls, pictures and videos, places, from the facts' tiles. */
export function holdsWords(counts: PhoneFactsCounts | undefined, status: ReadStatus): string | null {
  if (!counts) return status === "reading" ? "Fills in as it reads" : null
  const part = (key: string, one: string, many?: string, none?: string) => {
    const t = factsTile(counts, key)
    if (!t) return null
    return t.count === 0 && none ? none : plural(t.count, one, many)
  }
  const words = [
    part("messages", "message"),
    part("calls", "call"),
    part("pictures_video", "picture or video", "pictures and videos"),
    part("places", "place", "places", "no places in the report"),
  ].filter(Boolean).join(" · ")
  return status === "partly" || status === "reading" ? `${words}, so far` : words
}

/** The days the phone's records cover, in the viewer's zone. */
export function coversWords(shape: PhoneFactsShape | undefined, status: ReadStatus): string | null {
  if (status === "reading" || status === "not_read") return "Known when read"
  if (!shape) return null
  if (!shape.first_day || !shape.last_day) return "No dated records"
  return formatDateSpan(shape.first_day, shape.last_day)
}

/** The short line under the Read pill. Never a count of what is missing from a partly read report: it is not known. */
export function readNote(status: ReadStatus, completeness: PhoneFactsCompleteness | undefined, progress: ReportProgress | null, failure?: string | null): string {
  switch (status) {
    case "full":
      return "Counts match the report"
    case "unchecked":
      return "Counts not compared with the report yet"
    case "partly":
      if (completeness?.stop) return completeness.stop.records_read != null ? `Stopped part way, after ${plural(completeness.stop.records_read, "record")}` : "Stopped part way"
      if (completeness && completeness.differences > 0) return `${plural(completeness.differences, "count")} differ from the report`
      return "Not every record is in Loupe"
    case "reading":
      return progress?.words ?? "Starting"
    case "not_read":
      return failure ? "Could not be read" : "Waiting to be read"
    default:
      return ""
  }
}

export interface PhoneRowInput {
  phone: TaggedPhone
  summary: PhoneSummary
  owner?: PhoneFactsOwner
  counts?: PhoneFactsCounts
  shape?: PhoneFactsShape
  completeness?: PhoneFactsCompleteness
  progress: ReportProgress | null
  failure?: string | null
}

export function statusOf(summary: PhoneSummary): ReadStatus {
  return readStatusOf(summary)
}

export interface NeedItem { key: string; tone: "error" | "warning" | "info"; head: string; body: string; action: string; href: string }

/**
 * The "Needs you" list: each phone needing attention, named, with its action. A partly read phone first (finding
 * nothing on it does not mean nothing happened), then phones that could not be read, owners not confirmed, phones
 * still reading.
 */
export function needsYou(rows: PhoneRowInput[], hrefs: { complete: (ext: string) => string; setUp: (ext?: string) => string; watch: (ext: string) => string }): NeedItem[] {
  const out: NeedItem[] = []
  for (const r of rows) {
    if (statusOf(r.summary) !== "partly") continue
    const stop = r.completeness?.stop
    const body = stop
      ? `${stop.means} Everything in the report after the point where reading stopped is not in Loupe yet.`
      : r.completeness && r.completeness.differences > 0
        ? `${plural(r.completeness.differences, "count")} differ from the report's own, so some records may not be in Loupe.`
        : "Some of its records are not in Loupe yet."
    out.push({ key: `partly-${r.phone.id}`, tone: "error", head: `${r.phone.tag} was only partly read.`, body, action: "See what is missing", href: hrefs.complete(r.phone.id) })
  }
  for (const r of rows) {
    if (statusOf(r.summary) !== "not_read" || !r.failure) continue
    out.push({ key: `failed-${r.phone.id}`, tone: "error", head: `${r.phone.tag} could not be read.`, body: r.failure, action: "See why", href: hrefs.watch(r.phone.id) })
  }
  const unowned = rows.filter((r) => {
    const s = statusOf(r.summary)
    return s !== "reading" && s !== "not_read" && r.owner && !r.owner.confirmed
  })
  if (unowned.length) {
    const tags = listWords(unowned.map((r) => r.phone.tag))
    const suggested = unowned.filter((r) => r.owner?.suggested || r.owner?.suggested_number).length
    const head = unowned.length === 1 ? `${unowned[0].phone.tag} has no confirmed owner.` : `${n(unowned.length)} phones have no confirmed owner:`
    const one = unowned.length === 1
    const clue = suggested === 0 ? (one ? "Loupe has no suggestion." : "Loupe has no suggestion for any of them.")
      : suggested === unowned.length ? (one ? "Loupe has a suggestion." : "Loupe has a suggestion for each.")
        : `Loupe has a suggestion for ${n(suggested)} of them.`
    out.push({ key: "owners", tone: "warning", head, body: one ? clue : `${tags}. ${clue}`, action: "Decide whose they are", href: hrefs.setUp(one ? unowned[0].phone.id : undefined) })
  }
  for (const r of rows) {
    if (statusOf(r.summary) !== "reading") continue
    const body = r.progress?.done != null ? `${r.progress.words} so far. Its counts fill in as it reads.` : `${r.progress?.words ?? "Starting"}. Its counts fill in as it reads.`
    out.push({ key: `reading-${r.phone.id}`, tone: "info", head: `${r.phone.tag} is being read:`, body, action: "Watch it", href: hrefs.watch(r.phone.id) })
  }
  return out
}

/** The Choose bar's sentence: "2 chosen: PH1 Priya Halloran and PH6 Nell Ashby". */
export function chosenWords(chosen: TaggedPhone[]): string {
  return listWords(chosen.map((p) => (p.name ? `${p.tag} ${p.name}${p.confirmed ? "" : "?"}` : p.tag)))
}
