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

