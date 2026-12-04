import { dayOf, dayStart, formatRowTime } from "@/lib/evidence-time"
import type { MomentRecord } from "../person/person-api"

/**
 * Around a moment (pd-multi): the page's address and window. The address names the moment and how long either side
 * (`at`, `either` in minutes or `day`), the phones (`phones`, empty for every phone that covers it) and the record it
 * was opened from (`from_record`). Older addresses with `from` and `to` still open: their middle is the moment.
 */
export const EITHER_CHOICES: { value: string; label: string }[] = [
  { value: "15", label: "15 minutes either side" },
  { value: "30", label: "30 minutes either side" },
  { value: "60", label: "1 hour either side" },
  { value: "120", label: "2 hours either side" },
  { value: "360", label: "6 hours either side" },
  { value: "day", label: "the whole day" },
]
export const DEFAULT_EITHER = "120"

export interface MomentAddress {
  at: string | null
  either: string
  phones: string[]
  fromRecord: string | null
}

const valid = (s: string | null): s is string => !!s && !Number.isNaN(Date.parse(s))

export function readAddress(params: URLSearchParams): MomentAddress {
  const phones = (params.get("phones") ?? "").split(",").filter(Boolean)
  const fromRecord = params.get("from_record")
  const at = params.get("at")
  if (valid(at)) {
    const e = params.get("either") ?? DEFAULT_EITHER
    return { at, either: e === "day" || /^\d{1,4}$/.test(e) ? e : DEFAULT_EITHER, phones, fromRecord }
  }
  const from = params.get("from")
  const to = params.get("to")
  if (valid(from) && valid(to) && Date.parse(to) > Date.parse(from)) {
    const half = Math.max(1, Math.round((Date.parse(to) - Date.parse(from)) / 120000))
    return { at: new Date((Date.parse(from) + Date.parse(to)) / 2).toISOString(), either: String(half), phones, fromRecord }
  }
  return { at: null, either: DEFAULT_EITHER, phones, fromRecord }
}

export function momentAddress(caseId: string, a: MomentAddress): string {
  const q = new URLSearchParams()
  if (a.at) q.set("at", a.at)
  q.set("either", a.either)
  if (a.phones.length) q.set("phones", a.phones.join(","))
  if (a.fromRecord) q.set("from_record", a.fromRecord)
  return `/cases/${encodeURIComponent(caseId)}/phones/moment?${q}`
}

/** The window around the moment: the whole day in the zone shown, or the minutes either side. */
export function windowOf(at: string, either: string, zone: string): { from: string; to: string } {
  const t = Date.parse(at)
  if (either === "day") {
    const day = dayOf(at, zone)!
    const start = dayStart(day, zone)
    const [y, m, d] = day.split("-").map(Number)
    const next = new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10)
    return { from: new Date(start).toISOString(), to: new Date(dayStart(next, zone)).toISOString() }
  }
  const ms = Math.min(Number(either), 3.5 * 24 * 60) * 60000
  return { from: new Date(t - ms).toISOString(), to: new Date(t + ms).toISOString() }
}

/** The moment from the picker's day ("2024-01-12") and time ("09:31") read in the zone shown. */
export function instantOf(day: string, time: string, zone: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !/^\d{2}:\d{2}$/.test(time)) return null
  const [h, m] = time.split(":").map(Number)
  return new Date(dayStart(day, zone) + (h * 60 + m) * 60000).toISOString()
}

/** The picker's time box value ("09:31") for an instant in the zone shown. */
export function timeOf(at: string, zone: string): string {
  const words = formatRowTime(at, zone)
  const m = /^(\d{1,2}):(\d{2}) (AM|PM)$/.exec(words)
  if (!m) return "00:00"
  const h = (Number(m[1]) % 12) + (m[3] === "PM" ? 12 : 0)
  return `${String(h).padStart(2, "0")}:${m[2]}`
}

/** The records "Add this moment to the case timeline" adds: every message, call and place in the window, once. */
export function timelineRecords(records: MomentRecord[]): string[] {
  const out: string[] = []
  const seen = new Set<string>()
  for (const r of records) {
    if (r.kind === "not_recording") continue
    const uid = r.record_uids[0]
    if (uid && !seen.has(uid)) {
      seen.add(uid)
      out.push(uid)
    }
  }
  return out
}

/** "Call, 2 min, answered" / "WhatsApp, Nell Ashby → Priya Halloran" / "Place": the row's first line. */
export function recordWhat(r: MomentRecord): string {
  if (r.kind === "place") return "Place"
  if (r.kind === "not_recording") return "Not recording"
  const app = r.kind === "call" ? "Call" : r.app ?? "Message"
  return r.who ? `${app}, ${r.who}` : app
}
