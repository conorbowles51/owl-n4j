import type { StreamRow } from "../schemas"
import { FILE_OUTCOME_BADGE, rowBadges, type Badge } from "./badges"

/**
 * Which side of a conversation a message sits on. The report's direction decides when it records one; otherwise
 * the sender does: the phone's owner on one side, anyone else on the other. Measured on the Guillen phones (1 Dec):
 * WhatsApp records no direction for messages the owner received (2,020 of 3,232), so the direction alone would put
 * them nowhere. A message with neither a direction nor a sender sits in the middle and says so.
 */
export type ChatSide = "owner" | "other" | "unknown"

export function chatSide(row: Pick<StreamRow, "direction" | "from">): ChatSide {
  if (row.direction === "outgoing") return "owner"
  if (row.direction === "incoming") return "other"
  if (row.from) return row.from.is_owner ? "owner" : "other"
  return "unknown"
}

/** Row labels that mark how Loupe read a message rather than anything about the message itself. They show as one
 * quiet marker per message, explained once on the screen (COMMON rule 5), never as words on every row. */
export const READING_FLAGS: Record<string, string> = {
  "Mapped by the system, not yet confirmed": "Loupe read who sent this, to whom and when from the phone report by its usual rule for this app. No person has checked that rule for this phone yet. Nothing for you to do while reading.",
  "Generic reading": "Loupe read this message with its general rule, because this app has no rule of its own. Nothing for you to do while reading.",
}

export const READING_NOTE =
  "A small ring beside a message means Loupe read who sent it, to whom and when by rule, and no person has checked that rule for this phone yet. Nothing for you to do while reading. Point at or tap a ring for more."

/** A list row's labels with the reading flag taken out as one quiet marker (Search and the Timeline lens show every
 * other label in words, as before, file outcomes and deletion included). */
export function rowMarks(row: StreamRow): { reading: string | null; badges: Badge[] } {
  let reading: string | null = null
  const badges: Badge[] = []
  for (const b of rowBadges(row)) {
    if (READING_FLAGS[b.words]) reading = reading ?? READING_FLAGS[b.words]
    else badges.push(b)
  }
  return { reading, badges }
}

/** Whether any of the first 200 loaded rows carries a reading flag, so the screen explains the ring once. */
export function streamReadingMarked(stream: { count: number; item: (i: number) => { type: string; row?: StreamRow | null } }): boolean {
  for (let i = 0, seen = 0; i < stream.count && seen < 200; i++) {
    const it = stream.item(i)
    if (it.type !== "row" || !it.row) continue
    seen++
    if (it.row.flags.some((f) => f in READING_FLAGS)) return true
  }
  return false
}

export interface ChatMarks {
  /** The quiet marker's explanation, or null when the message carries no reading mark. */
  reading: string | null
  /** A small mark ("Deleted", "In trash") and its explanation on hover or tap; null when the report records none. */
  deleted: { mark: string; words: string } | null
  /** Every other label, in words, as the rows have always shown them. */
  badges: Badge[]
}

// Deleted means deleted on the phone and found again by the extraction, not a message its sender withdrew.
// "Deletion state unknown" shows nothing (rowBadges drops it): nobody needs to act on it (lx-walkfix B).
const DELETED_WORDS: Record<string, string> = {
  Deleted: "Deleted on the phone, recovered by the extraction. The phone report records it this way; nothing for you to do.",
  "In trash": "In the phone's trash, recovered by the extraction. The phone report records it this way; nothing for you to do.",
}

export function chatMarks(row: StreamRow): ChatMarks {
  let reading: string | null = null
  let deleted: ChatMarks["deleted"] = null
  const badges: Badge[] = []
  const fileWords = new Set(Object.values(FILE_OUTCOME_BADGE).filter(Boolean))
  for (const b of rowBadges(row)) {
    if (READING_FLAGS[b.words]) reading = reading ?? READING_FLAGS[b.words]
    else if (DELETED_WORDS[b.words]) deleted = deleted ?? { mark: b.words, words: DELETED_WORDS[b.words] }
    // each attachment states its own file outcome in the bubble, beside the file
    else if (fileWords.has(b.words)) continue
    else badges.push(b)
  }
  return { reading, deleted, badges }
}

/** What an attachment is, from its category and its file name. */
export type AttachmentKind = "image" | "audio" | "video" | "file"

export function attachmentKind(a: { category: string | null; filename: string | null }): AttachmentKind {
  const c = (a.category ?? "").toLowerCase()
  const f = (a.filename ?? "").toLowerCase()
  if (c.includes("image") || /\.(jpe?g|png|gif|webp|heic|heif|bmp)$/.test(f)) return "image"
  if (c.includes("audio") || /\.(opus|ogg|oga|amr|m4a|aac|mp3|wav|caf|3ga|awb|flac)$/.test(f)) return "audio"
  if (c.includes("video") || /\.(mp4|mov|3gp|m4v|webm|avi|mkv)$/.test(f)) return "video"
  return "file"
}

/** The original file's address: sent inline for pictures, sound and video, as a download for anything else. */
export function contentHref(caseId: string, fileUid: string) {
  return `/api/phones/media/${encodeURIComponent(fileUid)}/content?case_id=${encodeURIComponent(caseId)}`
}

/** A file found only in the production's folders (not in the report's file list): its original, or a preview. */
export function entryHref(caseId: string, entry: { extraction_id: string; relpath: string }, preview = false) {
  const q = new URLSearchParams({ case_id: caseId, extraction_id: entry.extraction_id, relpath: entry.relpath })
  return `/api/phones/media-entry/${preview ? "thumbnail" : "content"}?${q}`
}

/** A small preview of a phone picture, made on the server; a small file is sent whole. */
export function thumbnailHref(caseId: string, fileUid: string) {
  return `/api/phones/media/${encodeURIComponent(fileUid)}/thumbnail?case_id=${encodeURIComponent(caseId)}`
}

/** A message's attachments as drawn: a reference with no file whose name is a file the same message shows is that
 * file again, so it is not drawn as missing beside the picture that is shown (UXP-01). The server drops these too;
 * this keeps a list read before that change honest. */
export function shownAttachments<A extends { file_uid: string | null; filename: string | null }>(items: A[]): A[] {
  const shown = new Set(items.filter((a) => a.file_uid && a.filename).map((a) => a.filename!.toLowerCase()))
  return items.filter((a) => a.file_uid || !a.filename || !shown.has(a.filename.toLowerCase()))
}
