/**
 * The words of the "Read by Loupe" marker (pd-found B), for the screen, copied text and exports alike, so a model's
 * reading prints the same everywhere until a person confirms it.
 *
 * - ``not_checked``: no person has looked at this reading yet.
 * - ``not_confirmed``: it is waiting for a person's decision (a suggestion offered to someone who can confirm it).
 * - ``confirmed``: a person confirmed it; the model's reading stays on record beside their confirmation.
 */
export type LoupeReadingState = "not_checked" | "not_confirmed" | "confirmed"

export interface LoupeReading {
  state: LoupeReadingState
  /** Who confirmed it (``confirmed`` only). */
  by?: string | null
  /** When they confirmed it, already written for people ("2 Dec 2026"). */
  on?: string | null
}

export const READ_BY_LOUPE = "Read by Loupe"

/** "Read by Loupe · not checked"; "Read by Loupe · confirmed by Neil Byrne". */
export function readByLoupeWords(r: LoupeReading): string {
  switch (r.state) {
    case "not_checked":
      return `${READ_BY_LOUPE} · not checked`
    case "not_confirmed":
      return `${READ_BY_LOUPE} · not confirmed`
    case "confirmed":
      return `${READ_BY_LOUPE} · confirmed by ${r.by || "a person"}`
  }
}

/** The explanation shown on hover or tap. */
export function readByLoupeExplanation(r: LoupeReading): string {
  const base = "Loupe’s model read this from the evidence. A model can be wrong."
  switch (r.state) {
    case "not_checked":
      return `${base} No one has checked it yet, so treat it as a lead and check the record it cites.`
    case "not_confirmed":
      return `${base} It waits for someone who can confirm it. Until then it is not used as fact.`
    case "confirmed":
      return `${base} ${r.by || "A person"} confirmed it${r.on ? ` on ${r.on}` : ""}. The model’s reading stays on record beside the confirmation.`
  }
}
