import type { AutomaticReading as Facts } from "../api"

const fmt = (n: number) => n.toLocaleString("en-US")

export function timeLeftWords(hours: number | null): string | null {
  if (hours == null) return null
  if (hours < 1) return "under an hour left"
  if (hours < 48) return `about ${fmt(Math.round(hours))} ${Math.round(hours) === 1 ? "hour" : "hours"} left`
  return `about ${fmt(Math.round(hours / 24))} days left`
}

export function transcriptionWords(t: Facts["transcription"]): string[] {
  const out: string[] = []
  const withSound = t.files - t.no_sound_track
  const left = timeLeftWords(t.left ? t.hours_left : null)
  out.push(`Voice notes and videos: ${fmt(t.done)} of ${fmt(withSound)} transcribed${t.left && left ? `, ${left} at the pace of the last hour` : ""}.`)
  if (t.left && !t.per_hour && t.automatic && !t.stopped_by_person)
    out.push(`None finished in the last hour. Cases are read in turn: synthetic cases first, then the newest case, then the oldest. This case is ${fmt(t.position ?? 0)} of ${fmt(t.cases_in_order)}.`)
  if (t.no_sound_track) out.push(`${fmt(t.no_sound_track)} ${t.no_sound_track === 1 ? "file has" : "files have"} no sound track, so there is nothing to transcribe.`)
  if (t.failed) out.push(`${fmt(t.failed)} could not be read. Open them on Media to see why and to try again.`)
  if (t.stopped_by_person) out.push("A person stopped the automatic transcription of this case. Start it again from Media with Transcribe all.")
  if (!t.automatic) out.push("Automatic reading is switched off on this server; transcripts are made when someone asks for them.")
  return out
}

export function translationWords(t: Facts["translation"]): string[] {
  const out = [`Messages and transcripts checked for their language: ${fmt(t.identified)}. Messages with text in this case: ${fmt(t.messages_with_text)}.`]
  for (const l of t.languages) {
    if (!l.model_installed) out.push(l.words ?? `${fmt(l.items)} in ${l.name}: no translation model on this server`)
    else out.push(`${fmt(l.items)} in ${l.name}: ${fmt(l.translated)} translated${l.waiting ? `, ${fmt(l.waiting)} waiting` : ""}${l.how ? ` (${l.how})` : ""}.`)
  }
  const pages = t.by_outcome.web_page ?? 0
  if (pages) out.push(`${fmt(pages)} ${pages === 1 ? "mail is" : "mails are"} written as a web page: not checked for language or translated by itself. Anyone can ask for one from its conversation.`)
  return out
}
