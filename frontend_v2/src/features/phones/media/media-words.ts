import { dayOf } from "@/lib/evidence-time"
import { formatWhen, type LoupeReading } from "../common"
import type { DerivedText, MediaDetail, MediaItem, MediaSource } from "../api"

/** Words and pure helpers of the Media page and its viewer (pd-media), apart from the components. */

const n = (v: number) => v.toLocaleString("en-US")

export const fmtSeconds = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`

export const KIND_CATEGORIES: Record<string, string[]> = { all: ["Image", "Video", "Audio"], pictures: ["Image"], video: ["Video"], audio: ["Audio"] }
export const SOURCE_KEYS: MediaSource[] = ["camera", "chats", "screenshot", "web", "system", "other"]
export const CATEGORY_WORDS: Record<string, string> = { Image: "pictures", Video: "video", Audio: "audio", Document: "documents" }

/** The kind a link's categories name, when they are exactly one tab's; null for any other set (a chip says it). */
export function kindOf(categories: string[]): string | null {
  const key = [...categories].sort().join(",")
  for (const [k, cats] of Object.entries(KIND_CATEGORIES)) if ([...cats].sort().join(",") === key) return k
  return categories.length ? null : "all"
}

export const isAudio = (it: MediaItem) => it.category === "Audio" || (!it.category && /\.(opus|ogg|oga|amr|m4a|aac|mp3|wav|caf|3ga|awb|flac)$/i.test(it.filename))
export const isVideo = (it: MediaItem) => it.category === "Video"
export const isVoiceNote = (it: MediaItem) => isAudio(it) && /ptt|voice|\.opus$|\.amr$|\.m4a$|\.caf$/i.test(it.filename)

/** A tile's badges: what it is beyond a picture, in the design's words. */
export function badgesOf(it: MediaItem & { duration_s?: number | null }): string[] {
  const out: string[] = []
  const len = it.duration_s ? ` ${fmtSeconds(it.duration_s)}` : ""
  if (isVideo(it)) out.push(`Video${len}`)
  else if (isAudio(it)) out.push(`${isVoiceNote(it) ? "Voice note" : "Audio"}${len}`)
  if (it.missing) out.push("File missing")
  if (it.deleted_state === "Deleted" || it.deleted_state === "Trash") out.push("Deleted")
  if (it.source === "screenshot") out.push("Screenshot")
  return out
}

export type Row = { kind: "month"; key: string; title: string; count: number | null } | { kind: "tiles"; key: string; items: MediaItem[] }

/** Month rows then rows of tiles, in the grid's order (oldest month first, files with no time last). */
export function gridRows(items: MediaItem[], columns: number, zone: string, months: Map<string, number>, noWhen: number | null): Row[] {
  const rows: Row[] = []
  let month: string | null | undefined
  let run: MediaItem[] = []
  const flush = () => {
    for (let i = 0; i < run.length; i += columns) rows.push({ kind: "tiles", key: `${month ?? "none"}-${i}`, items: run.slice(i, i + columns) })
    run = []
  }
  for (const it of items) {
    const m = it.when?.instant ? (dayOf(it.when.instant, zone) ?? "").slice(0, 7) : null
    if (m !== month) {
      flush()
      month = m
      rows.push(m ? { kind: "month", key: m, title: monthTitle(m), count: months.get(m) ?? null }
        : { kind: "month", key: "none", title: "No time recorded", count: noWhen })
    }
    run.push(it)
  }
  flush()
  return rows
}

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
const monthTitle = (m: string) => `${MONTH_NAMES[Number(m.slice(5, 7)) - 1]} ${m.slice(0, 4)}`

/** Where Show it in the chat lands: the carrying message inside its conversation (pd-chat keeps `?record=`). */
export function chatPath(caseId: string, extraction: string, messageRecordUid: string) {
  return `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}/records/conversations?record=${encodeURIComponent(messageRecordUid)}`
}

const list = (names: string[]) => names.length <= 2 ? names.join(" and ") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`

/** "Sent by A to B on WhatsApp, Fri 5 Jan 2024, 10:06 PM", from the first message that carried the file. */
export function whereFromWords(d: MediaDetail, zone: string): string {
  const m = d.messages[0]
  if (!m) return d.source_words ?? "Kept on the phone"
  const what = m.kind === "call" ? "a call" : "a message"
  const who = m.from?.length && m.to?.length ? `Sent by ${list(m.from)} to ${list(m.to)}`
    : m.from?.length ? `Sent by ${list(m.from)}` : m.to?.length ? `Sent to ${list(m.to)}` : `Carried by ${what}`
  const on = m.app ? ` on ${m.app}` : ""
  const when = m.instant ? `, ${formatWhen(m.instant, zone)}` : ""
  const more = d.message_count > 1 ? `. Also in ${n(d.message_count - 1)} more ${d.message_count === 2 ? "message" : "messages"}` : ""
  return `${who}${on}${when}${more}`
}

/** The reading a person or Loupe made of the file, as the panel's marker: Loupe's until a person confirms it. */
export function readingOf(x: DerivedText): LoupeReading | null {
  const st = x.origin?.state
  if (st === "confirmed") return { state: "confirmed", by: x.confirmed_by ?? null, on: x.confirmed_at ? x.confirmed_at.slice(0, 10) : null }
  if (st === "corrected") return null // a person's own words: no model marker
  return { state: "not_checked" }
}

