import type { PhoneSummary } from "../schemas"

/**
 * A phone's short tag and name (pd-found A): "PH1 · Priya Halloran". The number is the report's place in the case's
 * capture order (server, readings.phone_tags), so it never changes when a phone is added or a report is read again.
 * The name is the owner's, else the name a person gave the phone, else "owner not known". The phone's full label
 * ("iPhone (Phone PH1) · May 2024 extraction") belongs on the phone's own page and in the tag's hover.
 */
export interface TaggedPhone {
  id: string
  /** "PH3" */
  tag: string
  /** 3; the colour is the (number - 1)th of the phone palette. */
  number: number
  /** The owner's name, else a person's name for the phone; null when neither is known. */
  name: string | null
  /** "PH1 · Priya Halloran" or "PH3 · owner not known" */
  shortName: string
  /** The report's full label, for the phone's own page and hovers. */
  label: string
  /** "iPhone 13", when the report names the model. */
  model: string | null
  active: boolean
}

export const OWNER_NOT_KNOWN = "owner not known"

/** Everything the parts need from a phone summary; ``position`` is its place in the list (only used if the server sent no number). */
export function tagPhone(p: Pick<PhoneSummary, "extraction_id" | "label" | "owner" | "standing"> & Partial<Pick<PhoneSummary, "tag" | "tag_number" | "person_label" | "device">>, position = 0): TaggedPhone {
  const number = p.tag_number ?? position + 1
  const tag = p.tag ?? `PH${number}`
  const name = p.owner?.name ?? p.person_label ?? null
  return {
    id: p.extraction_id,
    tag,
    number,
    name,
    shortName: phoneTagText(tag, name),
    label: p.label,
    model: p.device?.model ?? null,
    active: p.standing !== "superseded",
  }
}

/** "PH1 · Priya Halloran"; "PH3 · owner not known". Plain words for sentences, copied text and exports. */
export function phoneTagText(tag: string, name: string | null | undefined): string {
  return `${tag} · ${name || OWNER_NOT_KNOWN}`
}

/** The phone switcher's words: "PH1 · Priya Halloran’s iPhone 13", "PH4 · Moto G Power, owner not known". */
export function switcherText(p: TaggedPhone): string {
  if (p.name && p.model) return `${p.tag} · ${possessive(p.name)} ${p.model}`
  if (p.name) return `${p.tag} · ${p.name}`
  return p.model ? `${p.tag} · ${p.model}, ${OWNER_NOT_KNOWN}` : `${p.tag} · ${OWNER_NOT_KNOWN}`
}

function possessive(name: string): string {
  return /s$/i.test(name) ? `${name}’` : `${name}’s`
}

/** Index into the phone palette for a tagged phone: one phone, one colour, on every screen. */
export function colourIndex(p: Pick<TaggedPhone, "number">): number {
  return p.number - 1
}
