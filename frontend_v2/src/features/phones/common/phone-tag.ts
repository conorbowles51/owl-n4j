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
  /** False when the name is an owner suggested from the phone's own records that no person has confirmed. */
  confirmed: boolean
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
  // a person set the owner ("manual"), or the name is a person's own name for the phone: confirmed
  const confirmed = !p.owner?.name || p.owner?.owner_basis === "manual"
  return {
    id: p.extraction_id,
    tag,
    number,
    name,
    confirmed,
    shortName: phoneTagText(tag, name, confirmed),
    label: p.label,
    model: p.device?.model ?? null,
    active: p.standing !== "superseded",
  }
}

/** "PH1 · Priya Halloran"; "PH1 · Priya Halloran?" for an owner no person has confirmed; "PH3 · owner not known".
 * Plain words for sentences, copied text and exports. */
export function phoneTagText(tag: string, name: string | null | undefined, confirmed = true): string {
  return name ? `${tag} · ${name}${confirmed ? "" : "?"}` : `${tag} · ${OWNER_NOT_KNOWN}`
}

/** The hover of an owner no person has confirmed. */
export const OWNER_SUGGESTED = "Suggested from the phone’s own records. No one has confirmed whose phone this is."

/** The phone switcher's words: "PH1 · Priya Halloran’s iPhone 13", "PH4 · Moto G Power, owner not known". */
export function switcherText(p: TaggedPhone): string {
  // a model name that carries a phone tag of its own ("Phone PH3", in reports named by tag) would put two tags in
  // one name, so it is left out
  const model = p.model && !/\bPH\d+\b/i.test(p.model) ? p.model : null
  if (p.name && !p.confirmed) return model ? `${p.tag} · ${p.name}? (${model})` : `${p.tag} · ${p.name}?`
  if (p.name && model) return `${p.tag} · ${possessive(p.name)} ${model}`
  if (p.name) return `${p.tag} · ${p.name}`
  return model ? `${p.tag} · ${model}, ${OWNER_NOT_KNOWN}` : `${p.tag} · ${OWNER_NOT_KNOWN}`
}

/** The report's label without a device name that carries another phone's tag: a report that names its device
 * "Phone PH2" would otherwise call phone PH9 "Phone PH2 · June 2024 extraction" under PH9's own tag. */
export function labelWithoutOtherTag(label: string, own: string): string {
  const parts = label.split(" · ")
  const other = (part: string) => (part.match(/\bPH\d+\b/gi) ?? []).some((t) => t.toUpperCase() !== own.toUpperCase())
  if (parts.length < 2 || !other(parts[0])) return label
  return parts.slice(1).join(" · ")
}

function possessive(name: string): string {
  return /s$/i.test(name) ? `${name}’` : `${name}’s`
}

/** Index into the phone palette for a tagged phone: one phone, one colour, on every screen. */
export function colourIndex(p: Pick<TaggedPhone, "number">): number {
  return p.number - 1
}

/** A phone's tag from a screen's own response, used until the case phone list arrives: "PH3" alone (the owner's name
 * comes with the list), never the report's full label, so a slow list never shows "C3 (report 1 of 2)" in a tag's place. */
export function responseTag(p: { extraction_id: string; label: string; tag?: string | null; tag_number?: number | null }): TaggedPhone | null {
  if (!p.tag || !p.tag_number) return null
  return { id: p.extraction_id, tag: p.tag, number: p.tag_number, name: null, confirmed: true, shortName: p.tag, label: p.label, model: null, active: true }
}

/** ``byId`` with every phone it lacks taken from a response's phones (``responseTag``). */
export function withResponseTags(byId: Map<string, TaggedPhone>, phones: readonly { extraction_id: string; label: string; tag?: string | null; tag_number?: number | null }[]): Map<string, TaggedPhone> {
  const missing = phones.filter((p) => !byId.has(p.extraction_id))
  if (!missing.length) return byId
  const out = new Map(byId)
  for (const p of missing) {
    const t = responseTag(p)
    if (t) out.set(p.extraction_id, t)
  }
  return out
}
