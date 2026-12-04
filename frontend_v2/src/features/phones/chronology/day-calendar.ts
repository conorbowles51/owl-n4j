import { fetchAPI } from "@/lib/api-client"

/** pd-facts' shape of a phone over time (GET /api/phones/<id>/facts/shape, FACTS.md "shape"): one count per day,
 * the busiest days and the empty stretches, as Day by day counts them. The calendar reads only this. */
export interface ShapeDay { day: string; header: string; count: number; by_kind: Record<string, number>; link: string }
export interface ShapeGap {
  first_day: string
  last_day: string
  days: number
  words: string
  before: { day: string; link: string }
  after: { day: string; link: string }
}
export interface PhoneShape {
  case_id: string
  extraction_id: string
  zone: { name: string; label: string }
  kinds: { key: string; label: string; count: number }[]
  total: number
  no_time: number
  no_time_link: string | null
  first_day: string | null
  last_day: string | null
  days: ShapeDay[]
  busiest_days: ShapeDay[]
  gaps: ShapeGap[]
}

export function shapeQuery(caseId: string, extraction: string) {
  return {
    queryKey: ["phone-facts", caseId, extraction, "shape"],
    queryFn: ({ signal }: { signal?: AbortSignal }) =>
      fetchAPI<PhoneShape>(`/api/phones/${encodeURIComponent(extraction)}/facts/shape?${new URLSearchParams({ case_id: caseId })}`, { signal }),
  }
}

const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const MONTH_LONG = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

/** 0 nothing recorded, 1 to 4 busier; -1 outside the phone's first and last day (or not a date of that month). */
export type Level = -1 | 0 | 1 | 2 | 3 | 4
export interface CalCell { day: string | null; n: number; level: Level; label: string }
export interface CalMonth { key: string; name: string; year: number; cells: CalCell[] }

/** How busy a day is against the phone's busiest: quarters of the busiest day's count. */
export function levelOf(n: number, max: number): Level {
  if (n <= 0 || max <= 0) return 0
  const r = n / max
  return r > 0.75 ? 4 : r > 0.5 ? 3 : r > 0.25 ? 2 : 1
}

function pad(n: number) {
  return n < 10 ? `0${n}` : `${n}`
}

/** "12 Jan 2024", built from the ISO day without a Date (no zone can move it). */
export function shortDay(iso: string, withYear = true): string {
  const [y, m, d] = iso.split("-").map(Number)
  return withYear ? `${MONTH[m - 1]} ${d}, ${y}` : `${MONTH[m - 1]} ${d}`
}

/** "18 to 26 March" (or across months, "28 Feb to 3 Mar"), the year added when the stretch crosses one. */
export function spanWords(first: string, last: string): string {
  const [y1, m1, d1] = first.split("-").map(Number)
  const [y2, m2, d2] = last.split("-").map(Number)
  if (y1 !== y2) return `${shortDay(first)} to ${shortDay(last)}`
  if (m1 === m2) return `${MONTH_LONG[m1 - 1]} ${d1} to ${d2}`
  return `${MONTH[m1 - 1]} ${d1} to ${MONTH[m2 - 1]} ${d2}`
}

/** Every month from the phone's first day to its last, 31 cells a row; every day inside the span is a cell, shaded
 * by its own count from pd-facts. Days outside the span, and the 30th of February, are blank (-1). */
export function buildMonths(days: ShapeDay[], first: string | null, last: string | null): CalMonth[] {
  if (!first || !last) return []
  const counts = new Map(days.map((d) => [d.day, d.count]))
  const max = days.reduce((m, d) => Math.max(m, d.count), 0)
  const [fy, fm] = first.split("-").map(Number)
  const [ly, lm] = last.split("-").map(Number)
  const out: CalMonth[] = []
  for (let y = fy, m = fm; y < ly || (y === ly && m <= lm); m === 12 ? (y++, (m = 1)) : m++) {
    const inMonth = new Date(Date.UTC(y, m, 0)).getUTCDate()
    const cells: CalCell[] = []
    for (let d = 1; d <= 31; d++) {
      const iso = `${y}-${pad(m)}-${pad(d)}`
      if (d > inMonth || iso < first || iso > last) {
        cells.push({ day: null, n: 0, level: -1, label: "" })
        continue
      }
      const n = counts.get(iso) ?? 0
      cells.push({ day: iso, n, level: levelOf(n, max), label: `${shortDay(iso)}: ${n ? `${n.toLocaleString()} ${n === 1 ? "record" : "records"}` : "nothing recorded"}` })
    }
    out.push({ key: `${y}-${pad(m)}`, name: m === 1 || out.length === 0 ? `${MONTH[m - 1]} ${String(y).slice(2)}` : MONTH[m - 1], year: y, cells })
  }
  return out
}

/** The day the page opens on: the one asked for, else the busiest day (pd-facts), else the first with records. */
export function openingDay(asked: string | null, shape: PhoneShape | undefined, firstWithRecords: string | null): string | null {
  return asked ?? shape?.busiest_days[0]?.day ?? firstWithRecords
}
