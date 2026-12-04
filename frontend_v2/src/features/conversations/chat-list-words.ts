// The chat list's words (pd-chat A), kept apart from the component so the page and tests share them.
import { fmt } from "@/features/phones/ui/count-sentence"
import type { ThreadRow } from "@/features/phones/schemas"

/** Two letters for the row's round mark: the initials of a name, or the last two digits of a number. */
export function initialsOf(title: string): string {
  const t = title.trim()
  if (!t) return "?"
  if (/^[+\d\s().-]+$/.test(t)) return t.replace(/\D/g, "").slice(-2) || "#"
  const words = t.split(/\s+/).filter((w) => /\p{L}/u.test(w))
  const letters = (words.length > 1 ? [words[0], words[words.length - 1]] : [words[0] ?? t]).map((w) => [...w.replace(/^[^\p{L}\d]+/u, "")][0] ?? "")
  return letters.join("").toUpperCase() || "?"
}

/** What the row says under the name: the last message as written, or what the last event was when it has no words. */
export function lastWords(t: ThreadRow): string {
  if (t.last_text) return t.last_text.replace(/\s+/g, " ")
  if (t.last_kind === "call") return "A call"
  if (t.last_kind === "email") return "An email with no text"
  if (t.event_count === 0) return "No messages"
  return "A message with no text"
}

/** "WhatsApp · 312 messages · 31 deleted": the app, the count of what the thread holds, and how many were deleted. */
export function rowMeta(t: ThreadRow): string {
  const noun = t.tab === "calls" ? (t.event_count === 1 ? "call" : "calls") : t.event_count === 1 ? "message" : "messages"
  return [t.app ?? "app not named in the report", `${fmt(t.event_count)} ${noun}`, t.deleted_count ? `${fmt(t.deleted_count)} deleted` : null,
    t.has_unreadable ? "has unreadable content" : null].filter(Boolean).join(" · ")
}
