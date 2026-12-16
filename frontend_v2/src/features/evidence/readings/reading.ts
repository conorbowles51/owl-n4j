/** The layered reading of a file (triage/READING-FORMAT.md): what each reader found, and where in the original. */

export type Box = [number, number, number, number]

export interface Anchor {
  page?: number
  start_ms?: number
  end_ms?: number
  frame_ms?: number
  box?: Box
  whole?: boolean
}

export interface ParsedValue {
  type: string
  value?: string
  printed: string
  unclear?: boolean
  could_be?: string[]
  why?: string
}

export interface ItemReview {
  verdict: "confirmed" | "corrected"
  words: string | null
  by: string | null
  at: string | null
}

export interface ReadingItem {
  id: string
  anchor: Anchor
  confidence?: number
  text?: string
  label?: string
  person?: string
  speaker?: string | null
  number?: number
  overlay?: boolean
  parsed?: ParsedValue[]
  sightings?: { anchor: Anchor }[]
  rests_on?: string[]
  reads_again?: string
  name?: string
  source?: string
  field?: string
  printed?: string
  review?: ItemReview
}

export interface ReadingLayer {
  id: string
  kind: string
  state: "read" | "partial" | "failed" | "not_run"
  reason: string | null
  notes?: string[]
  producer: { made_by: "model" | "program"; name: string; version?: string; digest?: string; prompt_version?: string }
  items: ReadingItem[]
}

export interface Reading {
  id: string
  file: { kind: string; name: string; width?: number; height?: number; duration_ms?: number }
  made_at: string | null
  layers: ReadingLayer[]
  earlier_reviews: { kind: string; item: ReadingItem; review: ItemReview }[]
  readings: number
}

/** The groups a person switches on and off. Plates are read by their own reader, so they are a group of their own. */
export type Group = "events" | "scenes" | "speech" | "sound" | "ocr" | "plates" | "people" | "objects" | "description" | "metadata" | "checks"

export const GROUPS: Record<Group, { name: string; one: string }> = {
  events: { name: "Events", one: "Event" },
  scenes: { name: "Scenes", one: "Scene" },
  speech: { name: "Speech", one: "Speech" },
  sound: { name: "Sounds", one: "Sound" },
  ocr: { name: "Text", one: "Text" },
  plates: { name: "Plates", one: "Number plate" },
  people: { name: "People", one: "Person, not identified" },
  objects: { name: "Objects", one: "Object" },
  description: { name: "Descriptions", one: "Description" },
  metadata: { name: "File details", one: "File detail" },
  checks: { name: "Differences", one: "Difference to settle" },
}
export const GROUP_ORDER = Object.keys(GROUPS) as Group[]
export const BOX_GROUPS: Group[] = ["ocr", "plates", "people", "objects"]

/** One line of the list: an item, or one object seen on stills next to each other. */
export interface Row {
  key: string
  group: Group
  words: string
  start: number | null
  end: number | null
  /** the item shown when the row is chosen: for an object, its surest sighting */
  item: ReadingItem
  layer: ReadingLayer
  items: ReadingItem[]
}

export function groupOf(layer: ReadingLayer): Group | null {
  if (layer.kind === "ocr" && isPlates(layer)) return "plates"
  return layer.kind in GROUPS ? (layer.kind as Group) : null
}

function isPlates(layer: ReadingLayer) {
  return layer.items.length > 0 && layer.items.every((item) => item.parsed?.some((value) => value.type === "plate"))
}

/** The words of an item as the reader gave them. */
export function readWords(kind: string, item: ReadingItem): string {
  if (kind === "objects" || kind === "sound") return [item.label, item.text].filter(Boolean).join(", ")
  if (kind === "people") return [item.person, item.text].filter(Boolean).join(", ")
  if (kind === "scenes") return `Scene ${item.number ?? ""}`.trim()
  if (kind === "metadata") return `${item.name}: ${item.printed}`
  return item.text ?? ""
}

/** The words that count: a person's correction where there is one. */
export function wordsNow(kind: string, item: ReadingItem): string {
  return item.review?.verdict === "corrected" && item.review.words ? item.review.words : readWords(kind, item)
}

export function clock(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  const two = (n: number) => String(n).padStart(2, "0")
  const hours = Math.floor(seconds / 3600)
  return `${hours ? `${hours}:` : ""}${two(Math.floor((seconds % 3600) / 60))}:${two(seconds % 60)}`
}

const NEXT_STILL_MS = 10_500 // stills are 5 s apart: one still without the object does not split its line

/** What has a time comes first, in time order; what is true of the whole file comes after it. */
const compare = (a: number | null, b: number | null) => a === b ? 0 : a === null ? 1 : b === null ? -1 : a - b

/** Every item as a line of the list, in time order. Seen on stills next to each other, one object is one line. */
export function rowsOf(reading: Reading): Row[] {
  const rows: Row[] = []
  for (const layer of reading.layers) {
    const group = groupOf(layer)
    if (!group) continue
    const open = new Map<string, Row>()
    for (const item of layer.items) {
      const start = item.anchor.start_ms ?? null
      const end = item.anchor.end_ms ?? null
      const words = wordsNow(layer.kind, item)
      const run = layer.kind === "objects" && start !== null && !item.review ? open.get(words) : undefined
      if (run && start! - (run.end ?? 0) <= NEXT_STILL_MS) {
        run.items.push(item)
        run.end = Math.max(run.end ?? 0, end ?? 0)
        if ((item.confidence ?? 0) > (run.item.confidence ?? 0)) run.item = item
        continue
      }
      const row: Row = { key: item.id, group, words, start, end, item, layer, items: [item] }
      rows.push(row)
      if (layer.kind === "objects" && !item.review) open.set(words, row)
    }
  }
  return rows
    .map((row, at) => ({ row, at }))
    .sort((a, b) => compare(a.row.start, b.row.start) || GROUP_ORDER.indexOf(a.row.group) - GROUP_ORDER.indexOf(b.row.group) || a.at - b.at)
    .map(({ row }) => row)
}

export interface ShownBox {
  key: string
  group: Group
  words: string
  box: Box
  item: ReadingItem
}

/** A box holds for the frame it was read from. It is drawn this close to that frame and no further. */
export const FRAME_REACH_MS = 400

/** The boxes to draw: all of a picture's, or those read from the frame on screen at `ms`. */
export function boxesAt(reading: Reading, groups: ReadonlySet<Group>, ms: number | null): ShownBox[] {
  const shown: ShownBox[] = []
  for (const layer of reading.layers) {
    const group = groupOf(layer)
    if (!group || !groups.has(group) || !BOX_GROUPS.includes(group)) continue
    for (const item of layer.items) {
      const near = nearest(item, ms)
      if (near?.box) shown.push({ key: item.id, group, words: wordsNow(layer.kind, item), box: near.box, item })
    }
  }
  // largest first, so that a small box inside a large one can be clicked
  return shown.sort((a, b) => area(b.box) - area(a.box))
}

const area = ([left, top, right, bottom]: Box) => (right - left) * (bottom - top)

function nearest(item: ReadingItem, ms: number | null): Anchor | null {
  if (ms === null) return item.anchor
  // the camera's own line stays where it is for as long as it reads the same
  if (item.overlay && within(item.anchor, ms)) return item.anchor
  let best: Anchor | null = null
  for (const anchor of [item.anchor, ...(item.sightings ?? []).map((one) => one.anchor)]) {
    if (anchor.frame_ms === undefined || Math.abs(anchor.frame_ms - ms) > FRAME_REACH_MS) continue
    if (!best || Math.abs(anchor.frame_ms - ms) < Math.abs(best.frame_ms! - ms)) best = anchor
  }
  return best
}

function within(anchor: Anchor, ms: number) {
  return anchor.start_ms !== undefined && ms >= anchor.start_ms && ms <= (anchor.end_ms ?? anchor.start_ms)
}

/** Where to look at an item: the frame it was read from, else where it starts. */
export function momentOf(item: ReadingItem): number | null {
  return item.anchor.frame_ms ?? item.sightings?.[0]?.anchor.frame_ms ?? item.anchor.start_ms ?? null
}

export function boxOf(item: ReadingItem): Box | null {
  return item.anchor.box ?? item.sightings?.[0]?.anchor.box ?? null
}

export function findItem(reading: Reading, id: string): { layer: ReadingLayer; item: ReadingItem } | null {
  for (const layer of reading.layers) {
    const item = layer.items.find((one) => one.id === id)
    if (item) return { layer, item }
  }
  return null
}

/** The item whose box a search hit names, to the third decimal. */
export function itemAtBox(reading: Reading, box: readonly number[]): string | null {
  const same = (one?: Box) => !!one && one.every((value, n) => Math.abs(value - box[n]) < 0.001)
  for (const layer of reading.layers) for (const item of layer.items) if (same(item.anchor.box)) return item.id
  return null
}

/** What a person may say about an item. The file's own data and the cross-checks are not theirs to reword. */
export function canReview(kind: string) {
  return !["scenes", "checks", "embedding"].includes(kind)
}
export function canCorrect(kind: string, item: ReadingItem) {
  return canReview(kind) && kind !== "metadata" && !(kind === "people" && !item.text)
}

const READER_NAMES: Record<string, string> = {
  text: "text", ocr: "words in the picture", description: "description", objects: "objects", people: "people", speech: "speech",
  sound: "sounds", scenes: "scenes", metadata: "file details", embedding: "image search", checks: "cross-checks", events: "events",
}

/** What was not read, or only partly, in words. */
export function gapsOf(reading: Reading): { id: string; words: string; state: string }[] {
  return reading.layers
    .filter((layer) => layer.state !== "read")
    .map((layer) => ({ id: layer.id, state: layer.state, words: `${sentence(READER_NAMES[layer.kind] ?? layer.kind)}: ${layer.reason ?? "no reason given"}` }))
}

const sentence = (words: string) => words.charAt(0).toUpperCase() + words.slice(1)
