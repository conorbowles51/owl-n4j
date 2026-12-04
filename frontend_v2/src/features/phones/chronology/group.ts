import type { ChronoItem } from "./chrono-api"

/** A row of the chronology: one record, or a run of place records in a row (a phone can log hundreds an hour). */
export type ChronoRow = { type: "one"; item: ChronoItem } | { type: "run"; key: string; items: ChronoItem[] }

/** Runs of at least `min` place records in a row on the same phone become one row; everything else stays itself.
 * Navigation, messages and calls are never folded. Every record stays in exactly one row. */
export function groupRows(items: ChronoItem[], min = 3): ChronoRow[] {
  const out: ChronoRow[] = []
  let run: ChronoItem[] = []
  const flush = () => {
    if (run.length >= min) out.push({ type: "run", key: run[0].uid, items: run })
    else for (const item of run) out.push({ type: "one", item })
    run = []
  }
  for (const item of items) {
    if (item.kind === "locations" && (!run.length || run[0].phone.extraction_id === item.phone.extraction_id)) {
      run.push(item)
      continue
    }
    flush()
    if (item.kind === "locations") run.push(item)
    else out.push({ type: "one", item })
  }
  flush()
  return out
}

/** The words of a run: how many, from when to when, and the place when every record names the same one. */
export function runWords(items: ChronoItem[]): { title: string; span: string } {
  const names = new Set(items.map((i) => i.what_words || i.what))
  const first = items[0].time.row
  const last = items[items.length - 1].time.row
  return {
    title: names.size === 1 ? `${items.length} place records: ${items[0].what_words || items[0].what}` : `${items.length} place records`,
    span: first === last ? first : `${first} to ${last}`,
  }
}

export interface DayPin { n: number; key: string; lat: number; lon: number; time: string; words: string }

/** The key of a row: its record's uid, or the run's key. */
export function rowKey(r: ChronoRow): string {
  return r.type === "one" ? r.item.uid : r.key
}

/** Numbers for the day's map, in the list's own order: every row holding a position gets the next number, a run
 * of place records one number at its first position. The map's pins and the list's numbers are the same. */
export function numberPlaces(rows: ChronoRow[]): DayPin[] {
  const pins: DayPin[] = []
  for (const r of rows) {
    const items = r.type === "one" ? [r.item] : r.items
    const at = items.find((i) => i.where && i.where.lat != null && i.where.lon != null)
    if (!at || !at.where) continue
    const words = r.type === "one"
      ? (at.what_words || at.where.text)
      : runWords(r.items).title.includes(":") || !at.what_words
        ? runWords(r.items).title
        : `${runWords(r.items).title}, first ${at.what_words.replace(/^Near /, "near ")}`
    pins.push({ n: pins.length + 1, key: rowKey(r), lat: at.where.lat, lon: at.where.lon, time: r.type === "one" ? at.time.row : runWords(r.items).span, words })
  }
  return pins
}
