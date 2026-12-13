/**
 * Which kind a map point is (cf-map, 13 Dec 2026): recorded in the evidence, looked up by Loupe, or placed by a
 * person. The server stamps every point (services.map_point_kind); a point without a stamp is a graph pin from an
 * older server, which is never recorded, so it counts as looked up.
 */
export type PointKind = "recorded" | "looked_up" | "placed_by_person"

export interface LookedUpFrom {
  words?: string | null
  files?: { name: string; page?: number | null; evidence_file_id?: string | null }[]
  files_total?: number
}

export const KIND_LABEL: Record<PointKind, string> = {
  recorded: "Recorded in the evidence",
  looked_up: "Looked up by Loupe",
  placed_by_person: "Placed by a person",
}

export const KIND_EXPLAIN: Record<PointKind, string> = {
  recorded: "The phone or file holds these coordinates itself.",
  looked_up:
    "Loupe placed these from words, a name or an address in the evidence. The evidence holds no coordinates for them, so some may be the wrong place.",
  placed_by_person: "A person on the case placed or confirmed these points.",
}

export function pointKind(point: { point_kind?: string | null; evidence_file_id?: string | null }): PointKind {
  if (point.point_kind === "recorded" || point.point_kind === "looked_up" || point.point_kind === "placed_by_person") {
    return point.point_kind
  }
  return point.evidence_file_id ? "recorded" : "looked_up"
}

/** Splits points into those shown by default (recorded, placed by a person) and those looked up by Loupe. */
export function splitByKind<T extends { point_kind?: string | null; evidence_file_id?: string | null }>(points: T[]) {
  const shown: T[] = []
  const lookedUp: T[] = []
  for (const p of points) (pointKind(p) === "looked_up" ? lookedUp : shown).push(p)
  return { shown, lookedUp }
}

function fileWords(f: { name: string; page?: number | null }) {
  return f.page ? `${f.name} (page ${f.page})` : f.name
}

/** "From the words "12 Main St" in a.pdf (page 4) and 2 other files." The words are the evidence's, unchanged. */
export function lookedUpFromWords(from: LookedUpFrom | null | undefined): string {
  const words = from?.words?.trim()
  const files = from?.files ?? []
  const total = Math.max(from?.files_total ?? files.length, files.length)
  const where = files.length
    ? ` in ${files.map(fileWords).join(", ")}${total > files.length ? ` and ${total - files.length} other ${total - files.length === 1 ? "file" : "files"}` : ""}`
    : ""
  if (!words) return `The words it was looked up from were not kept${where ? `. They were read from a file: ${where.slice(4)}` : ""}.`
  return `From the words "${words}"${where}.`
}
