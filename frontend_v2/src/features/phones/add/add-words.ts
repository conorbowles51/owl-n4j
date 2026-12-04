/** The words of Add a phone report (pd-list B). Pure, so the tests read them. */

export interface AddTerms {
  /** The measured cost and time of reading 1,000 messages for people, places and money. */
  per_thousand: { usd: number; seconds: number; basis: string }
  auto_usd: number
  auto_seconds: number
}

export interface AddedChoices {
  label: string | null
  owner_name: string | null
  read_mentions: boolean
  user_name: string | null
  at: string | null
  applied: null | {
    at: string
    label?: string
    owner_name?: string
    mentions?: string
    mentions_estimate?: { usd: number; seconds: number; basis: string }
  }
}

const money = (usd: number) => (usd < 0.01 ? "under 1 cent" : usd < 1 ? `about ${Math.max(1, Math.round(usd * 100))} cents` : `about $${usd.toFixed(2)}`)
const minutes = (s: number) => (s < 90 ? `about ${Math.max(1, Math.round(s / 60))} minute${Math.round(s / 60) > 1 ? "s" : ""}` : `about ${Math.round(s / 60)} minutes`)

/** COMMON rule 7: how many, how long and what it costs, before it starts. */
export function addTermsWords(t: AddTerms | undefined): string {
  if (!t) return "Its time and cost show here once Loupe has answered."
  const p = t.per_thousand
  return `Loupe's model reads them once the report is read: ${minutes(p.seconds)} and ${money(p.usd)} per 1,000 messages (measured). ` +
    `If the phone holds so many that it would take over ${Math.round(t.auto_seconds / 60)} minutes or cost over $${t.auto_usd.toFixed(0)}, it waits for you to start it. ` +
    `What it finds is marked "Read by Loupe" until someone checks it.`
}

export function choicesBody(c: AddedChoices | null): string {
  if (!c) return "No name or owner was given. Name the phone and say whose it is on its own page or on Set up."
  const parts = [
    c.label ? `Name: ${c.label}.` : "No name given: it is named from the report.",
    c.owner_name ? `Whose phone: ${c.owner_name}, given by ${c.user_name ?? "the person who added it"}.` : "Whose phone: not known yet.",
    c.read_mentions ? "People, places and money in its messages: to be read once the report is read." : "People, places and money in its messages: not asked for.",
  ]
  return parts.join(" ")
}

/** What became of each choice once the report was read. */
export function appliedWords(a: NonNullable<AddedChoices["applied"]>): string {
  const out: string[] = []
  const say = (what: string, v?: string) => {
    if (!v) return
    out.push(v === "applied" ? `${what} set.` : `${what} ${v.replace(/\.$/, "")}.`)
  }
  say("Name", a.label)
  say("Owner", a.owner_name)
  if (a.mentions === "started") out.push("Reading the messages started.")
  else if (a.mentions === "waiting") out.push("Reading the messages waits for you: see below.")
  else if (a.mentions) out.push(`Reading the messages ${a.mentions.replace(/\.$/, "")}.`)
  return out.join(" ")
}

export function mentionsWaitingWords(e: { usd: number; seconds: number } | undefined): string {
  if (!e) return "Reading people, places and money in its messages waits for you to start it."
  return `Reading people, places and money in its messages would take ${minutes(e.seconds)} and cost ${money(e.usd)}, so it waits for you to start it.`
}
