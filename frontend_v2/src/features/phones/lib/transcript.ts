import type { DerivedText } from "../api"

/** The reading in use for a voice note: a person's latest, else the latest finished one. */
export function transcriptInUse(items: DerivedText[]): DerivedText | null {
  const done = items.filter((d) => d.kind === "transcript" && d.state === "done")
  return done.find((d) => d.in_use) ?? done[done.length - 1] ?? null
}
