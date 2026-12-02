import type { PhoneSummary } from "../schemas"

/** Whose phone, in the words the list shows: a person's choice, Loupe's suggestion marked as one, or nobody yet. */
export function ownerWords(p: Pick<PhoneSummary, "owner">): { name: string | null; mark: string } {
  const o = p.owner
  if (o?.owner_basis === "manual") return { name: o.name ?? o.identifier?.display ?? null, mark: "Set by a person" }
  if (o?.name || o?.identifier?.display) return { name: o.name ?? o.identifier?.display ?? null, mark: "Suggested by Loupe" }
  return { name: null, mark: "No owner yet" }
}

/** How whole the reading is, in a few words (lx-phonecheck builds the full check; the overview places it). */
export function readShort(p: Pick<PhoneSummary, "state" | "reconciliation" | "ingest_progress">): string {
  if (p.state === "partial") return "Only part of the report was read"
  if (p.state !== "ingested") return p.ingest_progress != null ? `Still being read (${Math.round(p.ingest_progress * 100)}%)` : "Still being read"
  if (p.reconciliation === "exact") return "Read in full, counts match the report"
  if (p.reconciliation === "failed") return "Read, but some counts differ from the report"
  return "Read in full, counts not compared yet"
}
