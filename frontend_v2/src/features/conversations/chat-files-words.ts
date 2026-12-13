// The chat files panel's words (pd-chat C).
import type { ThreadFile } from "@/features/phones/api"
import { fmt } from "@/features/phones/ui/count-sentence"
import { attachmentKind } from "@/features/phones/lib/chat-side"

export type FileTab = "pictures" | "audio" | "documents"

/** Which tab a file sits in: pictures and video, audio and voice notes, every other file. */
export function fileTab(f: Pick<ThreadFile, "category" | "filename">): FileTab {
  const k = attachmentKind(f)
  return k === "image" || k === "video" ? "pictures" : k === "audio" ? "audio" : "documents"
}

export const TAB_WORDS: Record<FileTab, string> = { pictures: "Pictures and video", audio: "Audio and voice notes", documents: "Documents" }

export function sizeWords(n: number | null) {
  if (n == null) return null
  if (n < 1024) return `${fmt(n)} bytes`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** One line for a file the message names but the report does not hold: listed once, plainly (UXP-01). */
export function missingWords(f: Pick<ThreadFile, "filename" | "verification" | "category" | "absence">): string {
  const what = { pictures: "A picture", audio: "A voice note or sound", documents: "A file" }[fileTab(f)]
  const name = f.filename ? ` (${f.filename})` : ""
  // why it shows no file, from the report's own fields: deleted on the phone, not in the report, or not read by Loupe
  if (f.absence) return `${f.absence.label}: ${what.toLowerCase()}${name}. ${f.absence.words}`
  if (f.verification === "in_folders") return `${what}${name}. The production's folders hold a file at that path, but the report's list of files does not include it.`
  if (f.verification === "missing") return `${what}${name}. The report names it, but the production does not hold it.`
  if (f.verification === "record_only") return `${what}${name}. The report records it but holds no copy of the file.`
  return `${what}${name}. The message names it, but the report does not include it.`
}

