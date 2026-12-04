import { formatDate } from "@/lib/evidence-time"

/** "Tuesday, December 1, 2026" (the server's day words) as "1 Dec 2026"; the server's words when they do not parse. */
export function dayWords(words: string): string {
  const m = words.match(/([A-Z][a-z]+) (\d{1,2}), (\d{4})$/)
  const month = m ? ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"].indexOf(m[1]) : -1
  return m && month >= 0 ? formatDate(`${m[3]}-${String(month + 1).padStart(2, "0")}-${m[2].padStart(2, "0")}`) : words
}

/** Clues that point to a person first: what the phone sent, its own number, other phones' names for it, then the
 * production, then accounts. Four show at once; the rest one click away. */
export const SOURCE_RANK: Record<string, number> = { "Messages it sent": 0, "Device information": 1, "Other phones in this case": 2, "The production": 3, Accounts: 4 }
export const CLUES_SHOWN = 4

/** One clue of each source first, in SOURCE_RANK order, then the rest in the same order: the first four name as
 * many different sources as the phone gives. */
export function rankClues<T extends { source: string }>(clues: T[]): T[] {
  const sorted = clues.map((c, i) => ({ c, i })).sort((a, b) => (SOURCE_RANK[a.c.source] ?? 9) - (SOURCE_RANK[b.c.source] ?? 9) || a.i - b.i).map((x) => x.c)
  const seen = new Set<string>()
  const first = sorted.filter((c) => !seen.has(c.source) && seen.add(c.source))
  return [...first, ...sorted.filter((c) => !first.includes(c))]
}


/** A report stamp whose day and month cannot be told apart ("06/01/2024 09:30:00 AM +00:00"): both instants it can
 * mean, earliest first, so the page states both instead of printing the stamp raw or picking one. Null when the stamp
 * is not such a date (parseReportStamp reads the others). */
export function bothReadings(raw: string | null | undefined): string[] | null {
  const m = (raw ?? "").trim().match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?\s*(Z|[+-]\d{2}:?\d{2})$/i)
  if (!m) return null
  const [a, b, y] = [Number(m[1]), Number(m[2]), m[3]]
  if (a > 12 || b > 12 || a === b) return null
  let h = Number(m[4])
  if (m[7]) h = (h % 12) + (m[7].toUpperCase() === "PM" ? 12 : 0)
  const pad = (x: number | string) => String(x).padStart(2, "0")
  const z = m[8].toUpperCase() === "Z" ? "+00:00" : m[8].replace(/^([+-]\d{2})(\d{2})$/, "$1:$2")
  const at = (mo: number, d: number) => `${y}-${pad(mo)}-${pad(d)}T${pad(h)}:${pad(m[5])}:${pad(m[6] ?? "0")}${z}`
  return [at(a, b), at(b, a)].sort((p, q) => Date.parse(p) - Date.parse(q))
}
