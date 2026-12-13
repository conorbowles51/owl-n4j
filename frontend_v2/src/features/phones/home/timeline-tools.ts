import { offsetMinutes } from "@/lib/evidence-time"

/**
 * The phones timeline's own controls (cf-phonetime, 13 Dec 2026): a time of day on the From and To dates, Go to
 * date, the Apps choice and the count per phone. The dates themselves stay the phone scope's window (from and to
 * days, carried between the phone screens); the times are this screen's ``ft`` and ``tt``.
 */

const HHMM = /^([01]\d|2[0-3]):([0-5]\d)$/

/** The instant (ms) of a wall clock time ("14:30") on a day ("2024-05-03") in ``zone``. */
export function wallInstant(day: string, hhmm: string, zone: string): number {
  const [y, m, d] = day.split("-").map(Number)
  const [h, mi] = hhmm.split(":").map(Number)
  const wall = Date.UTC(y, m - 1, d, h, mi)
  let guess = wall
  for (let i = 0; i < 3; i++) guess = wall - offsetMinutes(guess, zone) * 60000
  return guess
}

export const validTime = (t: string | null | undefined): t is string => !!t && HHMM.test(t)

/**
 * The filter's from and to instants when a time narrows the window's first or last day: from the start of the From
 * minute to the end of the To minute, both in the case's zone. Null for a side with no time, which keeps the day's
 * own bound.
 */
export function timeBounds(window: { from: string; to: string } | null, ft: string | null, tt: string | null, zone: string) {
  if (!window) return { from_instant: null, to_instant: null }
  return {
    from_instant: validTime(ft) ? new Date(wallInstant(window.from, ft, zone)).toISOString() : null,
    to_instant: validTime(tt) ? new Date(wallInstant(window.to, tt, zone) + 59999).toISOString() : null,
  }
}

/** Go to date: the day the list opens at (the day asked for, else the next day with records, else the last one) and
 * the words saying where it went when that is not the day asked for. ``days`` are the list's days in its order. */
export function goToDay(days: string[], want: string): { day: string | null; words: string | null } {
  if (!days.length) return { day: null, words: "Nothing is shown, so there is no day to go to." }
  if (days.includes(want)) return { day: want, words: null }
  const sorted = [...days].sort()
  const next = sorted.find((d) => d > want)
  if (next) return { day: next, words: `Nothing on ${want}. This is the next day with records, ${next}.` }
  const last = sorted[sorted.length - 1]
  return { day: last, words: `Nothing on or after ${want}. This is the last day with records, ${last}.` }
}

/** The Apps choice in the address: app names separated by commas; "-" stands for "app not named in the report". */
export const NO_APP = "-"
export function parseApps(param: string | null): (string | null)[] {
  if (!param) return []
  return param.split(",").filter(Boolean).map((a) => (a === NO_APP ? null : decodeURIComponent(a)))
}
export function formatApps(apps: (string | null)[]): string | null {
  return apps.length ? apps.map((a) => (a === null ? NO_APP : encodeURIComponent(a))).join(",") : null
}
export function toggleApp(apps: (string | null)[], app: string | null): (string | null)[] {
  return apps.includes(app) ? apps.filter((a) => a !== app) : [...apps, app]
}

/** The rows shown under each phone (the index's lanes by phone): exact, and summing to the list's total. */
export function countsByPhone(lanes: { key: string; count: number }[] | undefined | null): Map<string, number> {
  return new Map((lanes ?? []).map((l) => [l.key, l.count]))
}
