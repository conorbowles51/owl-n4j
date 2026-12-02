import { abbreviation, dayOf, formatFull, formatRowTime } from "@/lib/evidence-time"
import type { TimelineEvent } from "../api"
import type { EntityType } from "@/lib/theme"

/** Validate the calendar day without silently rolling impossible dates forward. */
export function isValidDate(dateStr: string | null | undefined): boolean {
  const dateKey = normaliseDateKey(dateStr)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateKey)) return false
  const date = new Date(`${dateKey}T00:00:00Z`)
  return (
    Number.isFinite(date.getTime()) &&
    date.toISOString().slice(0, 10) === dateKey
  )
}

function normaliseDateKey(dateStr: string | null | undefined): string {
  if (typeof dateStr !== "string") return ""
  return dateStr.includes("T") ? dateStr.split("T")[0] : dateStr.slice(0, 10)
}

function normaliseTimeValue(timeStr: string | null | undefined): string | null {
  if (!timeStr) return null
  const match = String(timeStr)
    .trim()
    .match(/^(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/)
  if (
    !match ||
    Number(match[1]) > 23 ||
    Number(match[2]) > 59 ||
    Number(match[3] ?? 0) > 59
  )
    return null
  return `${match[1]}:${match[2]}`
}

function getEmbeddedIsoTime(dateStr: string | null | undefined): string | null {
  if (!dateStr?.includes("T")) return null
  return normaliseTimeValue(dateStr.split("T")[1])
}

export function getEventDateKey(event: Pick<TimelineEvent, "date">): string {
  return normaliseDateKey(event.date)
}

export function getEventTimeValue(
  event: Pick<TimelineEvent, "date" | "time">
): string | null {
  return normaliseTimeValue(event.time) ?? getEmbeddedIsoTime(event.date)
}

export function formatEventTime(
  event: Pick<TimelineEvent, "date" | "time">
): string {
  return getEventTimeValue(event) ?? "No time"
}

export function getEventTimestamp(
  event: TimelineEvent,
  unknownTimeAtEnd = false
): number {
  const date = getEventDateKey(event)
  if (!isValidDate(date)) return Number.NaN
  const time =
    getEventTimeValue(event) || (unknownTimeAtEnd ? "23:59:59" : "00:00:00")
  const normalizedTime = time.length === 5 ? `${time}:00` : time
  return new Date(`${date}T${normalizedTime}`).getTime()
}

// A sort compares each event about log2(n) times (BNB2: 30,449 events, sorted on every load and filter),
// and each comparison parsed both dates again. The sort timestamp is kept per event object and reused
// while that object's date and time are the ones it was computed from.
const sortTimestamps = new WeakMap<
  TimelineEvent,
  { date: TimelineEvent["date"]; time: TimelineEvent["time"]; ts: number }
>()

function sortTimestamp(event: TimelineEvent): number {
  const kept = sortTimestamps.get(event)
  if (kept && kept.date === event.date && kept.time === event.time) return kept.ts
  const ts = getEventTimestamp(event, true)
  sortTimestamps.set(event, { date: event.date, time: event.time, ts })
  return ts
}

export function compareTimelineEvents(
  a: TimelineEvent,
  b: TimelineEvent
): number {
  const aTs = sortTimestamp(a)
  const bTs = sortTimestamp(b)
  if (!Number.isFinite(aTs))
    return Number.isFinite(bTs) ? 1 : a.key.localeCompare(b.key)
  if (!Number.isFinite(bTs)) return -1
  const delta = aTs - bTs
  if (delta !== 0) return delta
  return a.key.localeCompare(b.key)
}

export interface DateRange {
  min: string
  max: string
}

export interface DerivedEntity {
  key: string
  name: string
  type: EntityType
  eventCount: number
}

export interface TimelineCluster {
  startDate: string
  endDate: string
  eventCount: number
  label: string
}

/** Get date range from events with 5% padding on each side */
export function getDateRange(events: TimelineEvent[]): DateRange {
  if (events.length === 0) return { min: "", max: "" }

  let minTs = Infinity
  let maxTs = -Infinity
  for (const event of events) {
    const ts = getEventTimestamp(event)
    if (!Number.isFinite(ts)) continue
    minTs = Math.min(minTs, ts)
    maxTs = Math.max(maxTs, ts)
  }
  if (!Number.isFinite(minTs) || !Number.isFinite(maxTs))
    return { min: "", max: "" }
  const span = maxTs - minTs || 86400000 // at least 1 day
  const padding = span * 0.05

  return {
    min: new Date(minTs - padding).toISOString().split("T")[0],
    max: new Date(maxTs + padding).toISOString().split("T")[0],
  }
}

/** Derive unique entities from event connections, grouped by type */
export function deriveEntities(events: TimelineEvent[]): DerivedEntity[] {
  const map = new Map<string, DerivedEntity>()

  for (const event of events) {
    for (const conn of event.connections) {
      const existing = map.get(conn.key)
      if (existing) {
        existing.eventCount++
      } else {
        map.set(conn.key, {
          key: conn.key,
          name: conn.name,
          type: conn.type.toLowerCase() as EntityType,
          eventCount: 1,
        })
      }
    }
  }

  return Array.from(map.values()).sort((a, b) => b.eventCount - a.eventCount)
}

// ---------------------------------------------------------------------------
// Cluster detection
// ---------------------------------------------------------------------------

const DAY_MS = 86400000

/** Calculate auto gap threshold: median inter-event interval x3, clamped to [30d, 365d] */
function autoGapThreshold(events: TimelineEvent[]): number {
  if (events.length < 2) return 90 * DAY_MS

  const sorted = events
    .map((e) => getEventTimestamp(e, true))
    .filter(Number.isFinite)
    .sort((a, b) => a - b)

  const intervals: number[] = []
  for (let i = 1; i < sorted.length; i++) {
    const gap = sorted[i] - sorted[i - 1]
    if (gap > 0) intervals.push(gap)
  }

  if (intervals.length === 0) return 90 * DAY_MS

  intervals.sort((a, b) => a - b)
  const median = intervals[Math.floor(intervals.length / 2)]
  return Math.max(30 * DAY_MS, Math.min(365 * DAY_MS, median * 3))
}

/** Detect clusters of events separated by gaps */
export function detectClusters(
  events: TimelineEvent[],
  minGapMs?: number
): TimelineCluster[] {
  if (events.length === 0) return []

  const threshold = minGapMs ?? autoGapThreshold(events)
  const sorted = events
    .filter((event) => isValidDate(event.date))
    .sort(compareTimelineEvents)
  if (sorted.length === 0) return []

  const clusters: TimelineCluster[] = []
  let clusterStartDate = getEventDateKey(sorted[0])
  let clusterEndDate = getEventDateKey(sorted[0])
  let previousEvent = sorted[0]
  let count = 1

  for (let i = 1; i < sorted.length; i++) {
    const event = sorted[i]
    const gap =
      getEventTimestamp(event, true) - getEventTimestamp(previousEvent, true)
    if (gap > threshold) {
      clusters.push({
        startDate: clusterStartDate,
        endDate: clusterEndDate,
        eventCount: count,
        label: formatClusterLabel(clusterStartDate, clusterEndDate, count),
      })
      clusterStartDate = getEventDateKey(event)
      clusterEndDate = getEventDateKey(event)
      count = 1
    } else {
      clusterEndDate = getEventDateKey(event)
      count++
    }
    previousEvent = event
  }

  clusters.push({
    startDate: clusterStartDate,
    endDate: clusterEndDate,
    eventCount: count,
    label: formatClusterLabel(clusterStartDate, clusterEndDate, count),
  })

  return clusters
}

function formatClusterLabel(start: string, end: string, count: number): string {
  const s = parseDateKey(start)
  const e = parseDateKey(end)
  const startStr = s.toLocaleDateString("en-US", {
    month: "short",
    year: "2-digit",
  })
  const endStr = e.toLocaleDateString("en-US", {
    month: "short",
    year: "2-digit",
  })
  if (startStr === endStr) return `${startStr} (${count})`
  return `${startStr} - ${endStr} (${count})`
}

// ---------------------------------------------------------------------------
// Date grouping for vertical event stream
// ---------------------------------------------------------------------------

export interface DateGroup {
  date: string
  label: string
  events: TimelineEvent[]
}

/** Parse a calendar-day key without applying UTC timezone offsets. */
function parseDateKey(dateStr: string): Date {
  const dateKey = normaliseDateKey(dateStr)
  const [year, month, day] = dateKey.split("-").map(Number)
  if (!year || !month || !day) return new Date(dateStr)
  return new Date(year, month - 1, day)
}

function formatDateHeader(dateStr: string): string {
  if (!isValidDate(dateStr)) return "Date unavailable"
  return parseDateKey(dateStr).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
  })
}

/** Group sorted events by calendar day. */
export function groupEventsByDate(events: TimelineEvent[]): DateGroup[] {
  if (events.length === 0) return []

  const sorted = [...events].sort(compareTimelineEvents)

  const groups: DateGroup[] = []
  let currentKey = ""
  let currentGroup: DateGroup | null = null

  for (const event of sorted) {
    const groupKey = getEventDateKey(event)

    if (!currentGroup || groupKey !== currentKey) {
      if (currentGroup) groups.push(currentGroup)
      currentKey = groupKey
      currentGroup = {
        date: groupKey,
        label: formatDateHeader(groupKey),
        events: [event],
      }
    } else {
      currentGroup!.events.push(event)
    }
  }
  if (currentGroup) groups.push(currentGroup)

  return groups
}

// ---------------------------------------------------------------------------
// Density histogram for overview bar
// ---------------------------------------------------------------------------

export interface DensityBucket {
  startDate: string
  endDate: string
  totalCount: number
  filteredCount: number
}

/** Build a density histogram with `bucketCount` buckets across the date range */
export function buildDensityHistogram(
  allEvents: TimelineEvent[],
  filteredEvents: TimelineEvent[],
  bucketCount = 100
): DensityBucket[] {
  if (allEvents.length === 0) return []

  const range = getDateRange(allEvents)
  if (!range.min || !range.max) return []
  const minTs = new Date(range.min).getTime()
  const maxTs = new Date(range.max).getTime()
  const span = maxTs - minTs || DAY_MS
  const bucketWidth = span / bucketCount

  const buckets: DensityBucket[] = Array.from(
    { length: bucketCount },
    (_, i) => ({
      startDate: new Date(minTs + i * bucketWidth).toISOString(),
      endDate: new Date(minTs + (i + 1) * bucketWidth).toISOString(),
      totalCount: 0,
      filteredCount: 0,
    })
  )

  for (const event of allEvents) {
    const ts = getEventTimestamp(event, true)
    if (!Number.isFinite(ts)) continue
    const idx = Math.min(
      Math.floor((ts - minTs) / bucketWidth),
      bucketCount - 1
    )
    if (idx >= 0) buckets[idx].totalCount++
  }

  const filteredSet = new Set(filteredEvents.map((e) => e.key))
  for (const event of allEvents) {
    if (!filteredSet.has(event.key)) continue
    const ts = getEventTimestamp(event, true)
    if (!Number.isFinite(ts)) continue
    const idx = Math.min(
      Math.floor((ts - minTs) / bucketWidth),
      bucketCount - 1
    )
    if (idx >= 0) buckets[idx].filteredCount++
  }

  return buckets
}

/**
 * The time an existing event shows (03 section 15.6): an event that carries a full instant (a date with a time and a
 * zone or offset) shows 12-hour time in the case time zone (`zone`, UTC when none is given) with the zone's
 * abbreviation, and the day first when that zone puts it on another day than the one it is listed under; one that
 * carries only a date and HH:MM keeps its text, marked "time as entered"; otherwise "No time".
 */
export function displayEventTime(event: Pick<TimelineEvent, "date" | "time">, zone = "UTC"): { text: string; title: string | null } {
  const date = event.date ?? ""
  if (/T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/.test(date) && !Number.isNaN(Date.parse(date))) {
    const local = dayOf(date, zone)
    const day = local && local !== getEventDateKey(event) ? `${MONTHS_SHORT[Number(local.slice(5, 7)) - 1]} ${Number(local.slice(8, 10))}, ` : ""
    return { text: `${day}${formatRowTime(date, zone)} ${abbreviation(Date.parse(date), zone)}`, title: formatFull(date, zone) }
  }
  const t = getEventTimeValue(event)
  return t ? { text: t, title: "Time as entered" } : { text: "No time", title: null }
}

const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

const OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/

/**
 * The event's moment as an instant (ISO with its offset), for the window around it; null when the event has no
 * time or its time carries no offset, because the zone of a bare "14:30" is not known and is never guessed.
 */
export function getEventInstant(event: Pick<TimelineEvent, "date" | "time">): string | null {
  const candidates = [
    event.date?.includes("T") ? event.date : null,
    event.time && event.date && !event.date.includes("T") ? `${event.date.slice(0, 10)}T${event.time.trim()}` : null,
  ]
  for (const c of candidates) {
    if (c && OFFSET.test(c) && Number.isFinite(Date.parse(c))) return new Date(c).toISOString()
  }
  return null
}

/** What the window around a moment needs of a Timeline event: its instant, its day, and whether it is a payment
 * (a ledger row, read from the ledger or projected from it as a FinancialTransaction item), which has a date and no
 * time, so its window is its whole day. */
export function toWindowEvent(e: TimelineEvent) {
  return {
    key: e.key, name: e.name, type: e.type, at: getEventInstant(e),
    date: e.date ? getEventDateKey(e) : null,
    payment: e.source?.kind === "transaction" || e.type === "FinancialTransaction",
  }
}
