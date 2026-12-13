import type { Translation } from "../schemas"
import type { RestOfThread } from "./api"

/** Words and small rules for English beside the original (pd-trans). Pure, so they are tested on their own. */

const n = (x: number) => x.toLocaleString("en-US")

export type MarkKind = "machine" | "unsure" | "person" | "rule" | "checked"

/** The mark's classes: a person's English in the review colour, a machine's doubt in the warning colour, the
 * machine's own English in the model colour, never a verdict colour. */
export function markClass(kind: MarkKind | null | undefined): string {
  switch (kind) {
    case "person":
    case "rule":
    case "checked":
      return "border-status-review text-foreground"
    case "unsure":
      return "border-status-warning bg-status-warning/10 text-foreground"
    default:
      return "border-status-model text-muted-foreground"
  }
}

/** The mark's words, from the server when it gave them, else from the translation's own fields. */
export function markWords(t: Translation): string {
  if (t.mark?.words) return t.mark.words
  if (t.origin?.state === "corrected") return `Corrected by ${t.corrected_by ?? "a person"}`
  if (t.origin?.state === "confirmed") return `Checked by ${t.confirmed_by ?? "a person"}`
  return "Machine"
}

export function markKind(t: Translation): MarkKind {
  return (t.mark?.kind as MarkKind | null | undefined) ?? (t.origin?.state === "corrected" ? "person" : t.origin?.state === "confirmed" ? "checked" : "machine")
}

/** What a mark means, on hover. */
export function markMeaning(t: Translation): string {
  const model = [t.model ?? "a translation model", t.model_version].filter(Boolean).join(" ")
  switch (markKind(t)) {
    case "unsure":
      return `The machine's English, made by ${model} on this server. The model gave the underlined words a low chance of being right; check them against the original.`
    case "person":
      return `A person's English. The machine's English stays on record, struck through below.`
    case "rule":
      return `Changed by a word rule for this case. The machine's English stays on record, struck through below.`
    case "checked":
      return `A person checked the machine's English against the original and left it as made.`
    default:
      return `The machine's English, made by ${model} on this server and not checked by a person.`
  }
}

const day = (iso: string | null | undefined) => {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
}

/** The small sign beside a line's English (cf-trans B): a pencil when a person changed it, a tick when a person
 * checked it, nothing for the machine's own English (the footer line says once that English is a model's). */
export function signKind(t: Translation): "pencil" | "tick" | null {
  const k = markKind(t)
  return k === "person" || k === "rule" ? "pencil" : k === "checked" ? "tick" : null
}

/** Who changed or checked the line and when, and the machine's English it replaced: the sign's tooltip and the
 * line's details say the same. Null for the machine's own English. */
export function signWords(t: Translation): string | null {
  const k = markKind(t)
  const was = t.mark?.was ?? (t.corrected_text != null ? t.text : null)
  const machine = was ? ` The machine's English, kept: “${was}”.` : ""
  const named = (words: string | null | undefined, lead: string) => (words?.startsWith(lead) ? words.slice(lead.length).trim() || null : null)
  if (k === "person") {
    const on = day(t.mark?.at ?? t.corrected_at)
    return `Corrected by ${t.mark?.by ?? t.corrected_by ?? named(t.mark?.words, "Corrected by ") ?? named(t.origin?.words, "Corrected by ") ?? "a person"}${on ? ` on ${on}` : ""}.${machine}`
  }
  if (k === "rule") {
    const on = day(t.corrected_at)
    const rule = t.mark?.words?.replace(/^Rule: /, "")
    return `Changed by ${t.mark?.by ?? t.corrected_by ?? "a person"}'s word rule${rule ? ` (${rule})` : ""}${on ? ` on ${on}` : ""}.${machine}`
  }
  if (k === "checked") {
    const on = day(t.mark?.at ?? t.confirmed_at)
    return `Checked by ${t.mark?.by ?? t.confirmed_by ?? named(t.mark?.words, "Checked by ") ?? "a person"}${on ? ` on ${on}` : ""}: the machine's English stands.`
  }
  return null
}

/** A line made from an earlier text of its original, in plain words (cf-trans B kept it: the reader can act on it). */
export function staleWords(canEdit: boolean): string {
  return canEdit
    ? "This English was made before the original's text was corrected, so it may not match. Translate it again."
    : "This English was made before the original's text was corrected, so it may not match. Someone who can edit this case can translate it again."
}

/** The one line above the conversation when some messages have no English yet; null when there is nothing to say. */
export function restWords(r: RestOfThread | undefined | null): string | null {
  if (!r || r.to_translate <= 0) return null
  const have = `${n(r.with_english)} of ${n(r.messages_with_text)} ${r.messages_with_text === 1 ? "message has" : "messages have"} English.`
  const waiting = r.waiting ? ` ${n(r.waiting)} ${r.waiting === 1 ? "is" : "are"} being translated.` : ""
  const cost = r.cost_usd > 0 ? `, at about $${r.cost_usd.toFixed(2)}` : ", at no charge"
  return `${have}${waiting} Translating the other ${n(r.to_translate)} takes ${r.duration_words} on this server${cost}.`
}

/** The same at phone width, in one short line: how many, how long and the cost, nothing else. */
export function restShort(r: RestOfThread | undefined | null): string | null {
  if (!r || r.to_translate <= 0) return null
  const cost = r.cost_usd > 0 ? `about $${r.cost_usd.toFixed(2)}` : "no charge"
  return `${n(r.to_translate)} without English: ${r.duration_words}, ${cost}.`
}

/** English words the machine was unsure of, for underlining. */
export function doubtfulEnglish(t: Translation): string[] {
  if (markKind(t) !== "unsure") return []
  return (t.mark?.doubts ?? []).map((d) => (d.en ?? "").trim()).filter((w) => w.length > 0)
}

/** The text cut into plain and doubtful pieces, whole words only, any case. */
export function splitDoubtful(textIn: string, words: string[]): { text: string; doubtful: boolean }[] {
  const ws = words.filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
  if (!ws.length) return [{ text: textIn, doubtful: false }]
  const re = new RegExp(`(?<![\\p{L}\\p{N}])(${ws.join("|")})(?![\\p{L}\\p{N}])`, "giu")
  const out: { text: string; doubtful: boolean }[] = []
  let at = 0
  for (const m of textIn.matchAll(re)) {
    const i = m.index ?? 0
    if (i > at) out.push({ text: textIn.slice(at, i), doubtful: false })
    out.push({ text: m[0], doubtful: true })
    at = i + m[0].length
  }
  if (at < textIn.length) out.push({ text: textIn.slice(at), doubtful: false })
  return out
}

/** The one stretch of words that changed between two English lines: {from: "workshop", to: "garage"}. Null when
 * nothing changed, or the change is longer than a short phrase (then only the line is corrected). */
export function changedWords(before: string, after: string): { from: string; to: string } | null {
  const a = before.trim().split(/\s+/)
  const b = after.trim().split(/\s+/)
  let s = 0
  while (s < a.length && s < b.length && a[s] === b[s]) s++
  let e = 0
  while (e < a.length - s && e < b.length - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++
  const strip = (w: string[]) => w.join(" ").replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "")
  const from = strip(a.slice(s, a.length - e))
  const to = strip(b.slice(s, b.length - e))
  if (!from || !to || from === to) return null
  if (from.split(" ").length > 3 || to.split(" ").length > 4) return null
  return { from, to }
}

/** The original's words a rule can name, each once, in order. */
export function originalWords(original: string): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const m of original.matchAll(/[\p{L}\p{N}][\p{L}\p{N}'’-]*/gu)) {
    const w = m[0]
    if (w.length < 2 || seen.has(w.toLowerCase())) continue
    seen.add(w.toLowerCase())
    out.push(w)
  }
  return out
}

/** The Spanish word behind a changed English word, when the model's doubts name it. */
export function sourceWordFor(t: Translation, englishWord: string): string | null {
  const hit = (t.mark?.doubts ?? []).find((d) => (d.en ?? "").toLowerCase() === englishWord.toLowerCase())
  return hit?.es ?? null
}

export const plural = (count: number, one: string, many: string) => `${n(count)} ${count === 1 ? one : many}`

/** After "Translate the N": how far it has got, read again while lines wait (task walk 8 Dec, T05: the strip said
 * the same words for 19 minutes, and the count moved only on reload). */
export function progressWords(r: RestOfThread | undefined | null, queued: number): string {
  if (!r) return `${n(queued)} ${queued === 1 ? "message is" : "messages are"} being translated on this server. Each line shows its English when it is ready.`
  const have = `${n(r.with_english)} of ${n(r.messages_with_text)} ${r.messages_with_text === 1 ? "message has" : "messages have"} English.`
  if (r.waiting > 0) return `${have} ${n(r.waiting)} still being translated on this server; each line shows its English when it is ready.`
  return r.to_translate > 0 ? `${have} ${n(r.to_translate)} could not be translated yet.` : `${have} Translating is finished.`
}
