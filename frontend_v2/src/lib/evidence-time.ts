/**
 * How a phone time is written, everywhere (docs/cellebrite/03 section 3.2). The same rules as
 * backend/services/phone/time_display.py; both are tested against backend/tests/fixtures/time_cases.json so the
 * screen, copied text and the PDF agree byte for byte.
 *
 * Row "3:07 PM"; day header "Tuesday, March 14, 2023"; zone label "Eastern Time (UTC-4)", or
 * "Eastern Time (UTC-5 until 2:00 AM, then UTC-4)" on a day the offset changes; full form
 * "Tue, Mar 14, 2023, 3:07:12 PM EDT". Words are written here, never taken from the browser's locale, and zone
 * names come from the table below (D-30): a zone not listed is "<City> time" and its abbreviation is its offset.
 * Intl is used only to read the offset of a zone at an instant (numbers, not names).
 */

export const NO_TIME = "No time recorded"
export const NO_OFFSET_FLAG = "No offset in report"

/** Same as backend/services/phone/data/zone_names.json (a unit test asserts they are equal). */
export const ZONE_TABLE: Record<string, { name: string; std: string; dst: string; std_offset: number }> = {
  "America/New_York": { name: "Eastern Time", std: "EST", dst: "EDT", std_offset: -300 },
  "America/Detroit": { name: "Eastern Time", std: "EST", dst: "EDT", std_offset: -300 },
  "America/Chicago": { name: "Central Time", std: "CST", dst: "CDT", std_offset: -360 },
  "America/Denver": { name: "Mountain Time", std: "MST", dst: "MDT", std_offset: -420 },
  "America/Phoenix": { name: "Mountain Time", std: "MST", dst: "MDT", std_offset: -420 },
  "America/Los_Angeles": { name: "Pacific Time", std: "PST", dst: "PDT", std_offset: -480 },
  "America/Anchorage": { name: "Alaska Time", std: "AKST", dst: "AKDT", std_offset: -540 },
  "Pacific/Honolulu": { name: "Hawaii Time", std: "HST", dst: "HDT", std_offset: -600 },
  "America/Puerto_Rico": { name: "Atlantic Time", std: "AST", dst: "ADT", std_offset: -240 },
}

const UTC_NAMES = new Set(["UTC", "Etc/UTC", "Etc/GMT", "GMT", "Z"])
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

export function isUtc(zone: string): boolean {
  return UTC_NAMES.has(zone)
}

const formatters = new Map<string, Intl.DateTimeFormat>()
function partsFormatter(zone: string): Intl.DateTimeFormat {
  const key = isUtc(zone) ? "UTC" : zone
  let f = formatters.get(key)
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: key,
      hourCycle: "h23",
      year: "numeric",
      month: "numeric",
      day: "numeric",
      hour: "numeric",
      minute: "numeric",
      second: "numeric",
    })
    formatters.set(key, f)
  }
  return f
}

export function validZone(zone: unknown): boolean {
  if (typeof zone !== "string" || !zone || zone.length > 64) return false
  try {
    partsFormatter(zone)
    return true
  } catch {
    return false
  }
}

interface Local {
  year: number
  month: number // 1-12
  day: number
  hour: number
  minute: number
  second: number
  weekday: number // 0 Sunday
}

function parseInstant(iso: string): number {
  if (!/(Z|[+-]\d{2}:?\d{2})$/.test(iso)) throw new Error("an instant must carry an offset")
  const ms = Date.parse(iso)
  if (Number.isNaN(ms)) throw new Error(`not an instant: ${iso}`)
  return ms
}

function localAt(ms: number, zone: string): Local {
  const parts = partsFormatter(zone).formatToParts(new Date(ms))
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? "0")
  const year = get("year")
  const month = get("month")
  const day = get("day")
  const hour = get("hour") % 24
  const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay()
  return { year, month, day, hour, minute: get("minute"), second: get("second"), weekday }
}

/** Minutes east of UTC for ``zone`` at the instant ``ms``. */
export function offsetMinutes(ms: number, zone: string): number {
  if (isUtc(zone)) return 0
  const l = localAt(Math.floor(ms / 1000) * 1000, zone)
  const asUtc = Date.UTC(l.year, l.month - 1, l.day, l.hour, l.minute, l.second)
  return Math.round((asUtc - Math.floor(ms / 1000) * 1000) / 60000)
}

export function offsetText(minutes: number): string {
  const sign = minutes >= 0 ? "+" : "-"
  const m = Math.abs(minutes)
  const h = Math.floor(m / 60)
  const r = m % 60
  return `UTC${sign}${h}${r ? `:${String(r).padStart(2, "0")}` : ""}`
}

export function zoneName(zone: string): string {
  if (isUtc(zone)) return "UTC"
  const entry = ZONE_TABLE[zone]
  if (entry) return entry.name
  const city = zone.split("/").pop() ?? zone
  return `${city.replace(/_/g, " ")} time`
}

export function abbreviation(ms: number, zone: string): string {
  if (isUtc(zone)) return "UTC"
  const off = offsetMinutes(ms, zone)
  const entry = ZONE_TABLE[zone]
  if (entry) return off === entry.std_offset ? entry.std : entry.dst
  return off === 0 ? "UTC" : offsetText(off)
}

function clock(h: number, m: number, s: number | null): string {
  const hh = h % 12 || 12
  return `${hh}:${String(m).padStart(2, "0")}${s === null ? "" : `:${String(s).padStart(2, "0")}`} ${h < 12 ? "AM" : "PM"}`
}

/** "3:07 PM" ("3:07:12 PM" with seconds); "No time recorded" when there is no instant. */
export function formatRowTime(iso: string | null | undefined, zone: string, seconds = false): string {
  if (!iso) return NO_TIME
  const l = localAt(parseInstant(iso), zone)
  return clock(l.hour, l.minute, seconds ? l.second : null)
}

/** "Tue, Mar 14, 2023, 3:07:12 PM EDT". */
export function formatFull(iso: string | null | undefined, zone: string): string {
  if (!iso) return NO_TIME
  const ms = parseInstant(iso)
  const l = localAt(ms, zone)
  return `${WEEKDAYS[l.weekday].slice(0, 3)}, ${MONTHS[l.month - 1].slice(0, 3)} ${l.day}, ${l.year}, ${clock(l.hour, l.minute, l.second)} ${abbreviation(ms, zone)}`
}

/** A time the report wrote without an offset: "Tue, Mar 14, 2023, 3:07:12 PM, no offset in report". */
export function formatWall(wall: string | null | undefined): string {
  if (!wall) return NO_TIME
  const m = wall.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/)
  if (!m) return wall
  const [y, mo, d, h, mi, s] = [m[1], m[2], m[3], m[4], m[5], m[6] ?? "0"].map(Number)
  const wd = new Date(Date.UTC(y, mo - 1, d)).getUTCDay()
  return `${WEEKDAYS[wd].slice(0, 3)}, ${MONTHS[mo - 1].slice(0, 3)} ${d}, ${y}, ${clock(h, mi, s)}, no offset in report`
}

/** The calendar day ("2023-03-14") of an instant in ``zone``; null when there is no instant. */
export function dayOf(iso: string | null | undefined, zone: string): string | null {
  if (!iso) return null
  const l = localAt(parseInstant(iso), zone)
  return `${l.year}-${String(l.month).padStart(2, "0")}-${String(l.day).padStart(2, "0")}`
}

/** "Tuesday, March 14, 2023". */
export function formatDayHeader(day: string): string {
  const [y, m, d] = day.split("-").map(Number)
  const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay()
  return `${WEEKDAYS[wd]}, ${MONTHS[m - 1]} ${d}, ${y}`
}

/** The instant (ms) a calendar day starts in ``zone``. */
export function dayStart(day: string, zone: string): number {
  const [y, m, d] = day.split("-").map(Number)
  let guess = Date.UTC(y, m - 1, d)
  for (let i = 0; i < 3; i++) {
    guess = Date.UTC(y, m - 1, d) - offsetMinutes(guess, zone) * 60000
  }
  return guess
}

function nextDay(day: string): string {
  const [y, m, d] = day.split("-").map(Number)
  const n = new Date(Date.UTC(y, m - 1, d + 1))
  return `${n.getUTCFullYear()}-${String(n.getUTCMonth() + 1).padStart(2, "0")}-${String(n.getUTCDate()).padStart(2, "0")}`
}

/** "UTC-4", or "UTC-5 until 2:00 AM, then UTC-4" on a day the offset changes (the wall clock before the change). */
export function dayOffsets(day: string, zone: string): string {
  const start = dayStart(day, zone)
  const last = dayStart(nextDay(day), zone) - 1000
  const a = offsetMinutes(start, zone)
  const b = offsetMinutes(last, zone)
  if (a === b) return offsetText(a)
  let lo = start
  let hi = last
  while (hi - lo > 1000) {
    const mid = lo + Math.floor((hi - lo) / 2000) * 1000
    if (offsetMinutes(mid, zone) === a) lo = mid
    else hi = mid
  }
  const before = new Date(hi + a * 60000)
  return `${offsetText(a)} until ${clock(before.getUTCHours(), before.getUTCMinutes(), null)}, then ${offsetText(b)}`
}

/** "Eastern Time (UTC-4)"; "UTC" for UTC. */
export function zoneLabel(day: string, zone: string): string {
  if (isUtc(zone)) return "UTC"
  return `${zoneName(zone)} (${dayOffsets(day, zone)})`
}

/** Converts a date picked in ``zone`` to the instants of that day's start and end (03 section 4.3). */
export function dayRange(day: string, zone: string): { from: string; to: string } {
  return { from: new Date(dayStart(day, zone)).toISOString(), to: new Date(dayStart(nextDay(day), zone) - 1).toISOString() }
}

/*
 * The phone screens' reading forms (pd-found D, the redesign of 3 Dec 2026): words never numbers, no seconds and no
 * zone abbreviation, because the page header states the zone once ("Times in Eastern Time"). The order is en-US,
 * month before day, as the server writes days (03 decision D-6, reversed only if Neil asks for another locale), so a
 * date reads the same on every screen and in every export. Detail views, copied text and exports keep formatFull,
 * which carries seconds and the zone.
 */

/** "Fri, Jan 12, 2024, 9:31 AM"; "No time recorded" when there is no instant. */
export function formatWhen(iso: string | null | undefined, zone: string): string {
  if (!iso) return NO_TIME
  const l = localAt(parseInstant(iso), zone)
  return `${WEEKDAYS[l.weekday].slice(0, 3)}, ${MONTHS[l.month - 1].slice(0, 3)} ${l.day}, ${l.year}, ${clock(l.hour, l.minute, null)}`
}

/** "Jan 12, 2024" for an instant in ``zone``, or for a calendar day ("2024-01-12") when no zone is given. */
export function formatDate(isoOrDay: string | null | undefined, zone?: string): string {
  if (!isoOrDay) return NO_TIME
  const day = zone ? dayOf(isoOrDay, zone) : isoOrDay.slice(0, 10)
  const [y, m, d] = (day as string).split("-").map(Number)
  return `${MONTHS[m - 1].slice(0, 3)} ${d}, ${y}`
}

/** "Friday, January 12, 2024", a day header on the phone screens, from a calendar day ("2024-01-12"): the server's
 * day words (time_display.format_day_header). */
export function formatDayLong(day: string): string {
  return formatDayHeader(day)
}

/** "Jan 3 to May 14, 2024"; "Dec 3, 2023 to May 14, 2024" across a year; one date when both are the same day. */
export function formatDateSpan(from: string | null | undefined, to: string | null | undefined, zone?: string): string {
  if (!from || !to) return formatDate(from ?? to, zone)
  const a = formatDate(from, zone)
  const b = formatDate(to, zone)
  if (a === b) return a
  const [ay, by] = [a.slice(-4), b.slice(-4)]
  return ay === by ? `${a.slice(0, -6)} to ${b}` : `${a} to ${b}`
}

/** The calendar day ("2026-12-01") of the server's day words ("Tuesday, December 1, 2026", time_display
 * .format_day_header) or of an ISO time ("2026-12-01T09:30:00Z", its written day); null when neither. The one
 * reader of the server's day words: a screen that shows one writes it again with formatDate. */
export function parseDayWords(words: string | null | undefined): string | null {
  if (!words) return null
  const iso = words.match(/^(\d{4})-(\d{2})-(\d{2})(?:$|[T ])/)
  if (iso) return `${iso[1]}-${iso[2]}-${iso[3]}`
  const m = words.match(/(?:^|, )([A-Z][a-z]+) (\d{1,2}), (\d{4})$/)
  const month = m ? MONTHS.indexOf(m[1]) : -1
  return m && month >= 0 ? `${m[3]}-${String(month + 1).padStart(2, "0")}-${m[2].padStart(2, "0")}` : null
}

/**
 * Reads a time as a phone report prints it ("05/20/2024 09:30:00 AM +00:00", "2024-05-20 09:30:00 +00:00") into an
 * ISO instant, so a raw stamp is never shown as it is. Null when the text carries no offset (the instant is unknown),
 * is not a time, or writes a slash date whose day and month cannot be told apart (both 12 or under and different):
 * reports from other countries write the day first, so such a date is shown as the report wrote it, the same rule
 * as the phone's extraction month (backend readings.extraction_month).
 */
export function parseReportStamp(raw: string | null | undefined): string | null {
  if (!raw) return null
  const s = raw.trim()
  const off = s.match(/(Z|[+-]\d{2}:?\d{2})$/)
  if (!off) return null
  const z = off[1] === "Z" ? "+00:00" : off[1].replace(/^([+-]\d{2})(\d{2})$/, "$1:$2")
  let m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)?/i)
  let y: number, mo: number, d: number, h: number, mi: number, sec: number
  if (m) {
    const [a, b] = [Number(m[1]), Number(m[2])]
    if (a <= 12 && b <= 12 && a !== b) return null
    ;[mo, d, y, h, mi, sec] = (a > 12 ? [m[2], m[1], m[3], m[4], m[5], m[6] ?? "0"] : [m[1], m[2], m[3], m[4], m[5], m[6] ?? "0"]).map(Number)
    if (m[7]) h = (h % 12) + (m[7].toUpperCase() === "PM" ? 12 : 0)
  } else {
    m = s.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/)
    if (!m) return null
    ;[y, mo, d, h, mi, sec] = [m[1], m[2], m[3], m[4], m[5], m[6] ?? "0"].map(Number)
  }
  const pad = (n: number) => String(n).padStart(2, "0")
  const iso = `${y}-${pad(mo)}-${pad(d)}T${pad(h)}:${pad(mi)}:${pad(sec)}${z}`
  return Number.isNaN(Date.parse(iso)) ? null : iso
}
