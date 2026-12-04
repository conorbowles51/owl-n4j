import { formatDate, formatWhen, readByLoupeWords, type LoupeReading } from "../common"
import type { Mention, MentionList, TextParts } from "./api"

/** The words of "What people said" (pd-mentions): the reading sentence, the marker of a row and the export. */

export function listWords(items: string[]): string {
  if (items.length <= 1) return items[0] ?? ""
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`
}

function money(usd: number) {
  return usd < 0.01 ? "under $0.01" : `$${usd.toFixed(2)}`
}

function duration(seconds: number) {
  if (seconds < 60) return `about ${Math.max(1, Math.round(seconds))} second${Math.round(seconds) === 1 ? "" : "s"}`
  const min = Math.round(seconds / 60)
  if (min < 120) return `about ${min} minute${min === 1 ? "" : "s"}`
  return `about ${Math.round(min / 60)} hours`
}

export type PhoneState = MentionList["phones"][number]

const count = (k: number, one: string, many: string) => `${k.toLocaleString("en-US")} ${k === 1 ? one : many}`

/** "1,094 texts (1,090 messages, 3 e-mails and 1 calendar entry)": the kinds a reading reads, when ``parts`` adds up to
 * ``n``; "1,090 messages" when messages are all there is; "N texts" when the parts are not known. */
export function textsWords(n: number, parts?: TextParts | null): string {
  if (!parts || parts.texts !== n) return count(n, "text", "texts")
  const kinds = [count(parts.messages, "message", "messages"), count(parts.emails, "e-mail", "e-mails"),
    count(parts.notes, "note", "notes"), count(parts.calendar, "calendar entry", "calendar entries")]
    .filter((_, i) => [parts.messages, parts.emails, parts.notes, parts.calendar][i] > 0)
  if (kinds.length === 1 && parts.messages === n) return kinds[0]
  return `${count(n, "text", "texts")} (${listWords(kinds)})`
}

/** The phone's messages a reading cannot read, so the counts add up to the message count on its facts. */
export function unreadMessagesWords(unread: number): string {
  return unread > 0 ? `${count(unread, "message has", "messages have")} no words or no time, so ${unread === 1 ? "it is" : "they are"} not read.` : ""
}

function sumParts(phones: PhoneState[]): TextParts | null {
  if (phones.some((p) => !p.parts)) return null
  return phones.reduce<TextParts>((a, p) => ({ messages: a.messages + p.parts!.messages, emails: a.emails + p.parts!.emails, notes: a.notes + p.parts!.notes,
    calendar: a.calendar + p.parts!.calendar, messages_unread: a.messages_unread + p.parts!.messages_unread, texts: a.texts + p.parts!.texts }),
  { messages: 0, emails: 0, notes: 0, calendar: 0, messages_unread: 0, texts: 0 })
}
export const isRead = (p: PhoneState) => p.rules?.status === "done" || p.model?.status === "done"
export const isRunning = (p: PhoneState) => p.rules?.status === "running" || p.model?.status === "running"
export const isStopped = (p: PhoneState) => !isRead(p) && !isRunning(p) && (p.rules?.status === "failed" || p.rules?.status === "stopped" || p.model?.status === "failed" || p.model?.status === "stopped")

/** The one sentence on reading: what was read, on which phones, where and at what cost, and what is not read yet. */
export function readingSentence(data: MentionList, tag: (id: string) => string): { text: string; unread: PhoneState[]; stopped: PhoneState[]; unreadWords: string } {
  const phones = data.phones
  const read = phones.filter(isRead)
  const running = phones.filter(isRunning)
  const stopped = phones.filter(isStopped)
  const unread = phones.filter((p) => !isRead(p) && !isRunning(p) && !isStopped(p))
  const parts: string[] = []
  if (!phones.length) return { text: "This case has no phone report yet. Add one on the Phones page and its messages are read here.", unread, stopped, unreadWords: "" }
  const unreadWords = unread.length > 3 ? `${unread.length} ${read.length ? "more " : ""}phones` : listWords(unread.map((p) => tag(p.phone)))
  if (read.length) {
    const texts = read.reduce((n, p) => n + Math.max(p.rules?.status === "done" ? p.rules.texts_read : 0, p.model?.status === "done" ? p.model.texts_read : 0), 0)
    const which = read.length === phones.length && phones.length > 1 ? `all ${phones.length} phones` : read.length > 3 ? `${read.length} phones` : listWords(read.map((p) => tag(p.phone)))
    const byModel = read.filter((p) => p.model?.status === "done")
    const byRules = read.filter((p) => p.rules?.status === "done")
    const cost = byModel.reduce((n, p) => n + (p.model?.cost_usd ?? 0), 0)
    const where = !byModel.length
      ? "on this server, at no charge"
      : !byRules.length
        ? `through the model service the case uses, for ${money(cost)}`
        : `on this server at no charge (${byModel.length > 3 ? `${byModel.length} phones` : listWords(byModel.map((p) => tag(p.phone)))} through the model service the case uses, for ${money(cost)})`
    parts.push(`Loupe read the ${textsWords(texts, sumParts(read))} on ${which} for money, travel, meetings and being home or away, ${where}, and checked the ${data.all.toLocaleString("en-US")} mention${data.all === 1 ? "" : "s"} it found against the case’s statements, places and documents.`)
  }
  for (const p of running) {
    const r = p.rules?.status === "running" ? p.rules : p.model
    parts.push(`${tag(p.phone)} is being read: ${r!.texts_read.toLocaleString("en-US")} of ${r!.texts_total.toLocaleString("en-US")} texts so far.`)
  }
  for (const p of stopped) {
    const r = p.rules ?? p.model
    parts.push(`Reading ${tag(p.phone)} stopped at ${r!.texts_read.toLocaleString("en-US")} of ${r!.texts_total.toLocaleString("en-US")} texts; its mentions so far are below.`)
  }
  if (unread.length) {
    const secs = unread.reduce((n, p) => n + (p.rules_estimate?.seconds ?? 0), 0)
    const texts = unread.reduce((n, p) => n + p.texts, 0)
    parts.push(`${unreadWords} ${unread.length === 1 ? "is" : "are"} not read yet: ${textsWords(texts, sumParts(unread))}, ${duration(secs)}${read.length ? "" : " on this server, at no charge"}.`)
  }
  const skipped = phones.reduce((n, p) => n + (p.parts?.messages_unread ?? 0), 0)
  if (skipped) parts.push(unreadMessagesWords(skipped))
  return { text: parts.join(" "), unread, stopped, unreadWords }
}

export function markerOf(m: Mention, zone: string): LoupeReading {
  if (m.state === "confirmed") return { state: "confirmed", by: m.decided_by, on: m.decided_at ? formatDate(m.decided_at, zone) : null }
  return { state: "not_confirmed" }
}

function csvCell(v: unknown) {
  const s = String(v ?? "")
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/** Every mention the filters choose, as a list for a spreadsheet: each row keeps "Read by Loupe" until confirmed. */
export function mentionsCsv(list: Mention[], zone: string, tag: (id: string) => string): string {
  const head = ["When", "Phone", "From", "To", "About", "Words", "Message", "English", "What Loupe read", "Reading", "Checked", "Found elsewhere", "Source", "Decision"]
  const rows = list.map((m) => [
    formatWhen(m.at, zone), tag(m.phone), m.from, m.to.join("; "), m.topic_label, m.phrase, m.body, m.english?.text ?? "",
    m.read_text, readByLoupeWords(markerOf(m, zone)), m.check_label,
    m.found ? `${m.found.text}` : m.why, m.found?.ref_label ?? "",
    m.match?.decision === "not_same" ? `Not the same, said ${m.match.by}` : m.match?.decision === "confirmed" ? `Match confirmed by ${m.match.by}` : m.state === "corrected" ? `Reading corrected by ${m.decided_by}` : "",
  ])
  return [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\n")
}

