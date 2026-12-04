import { formatDayLong } from "@/lib/evidence-time"
import type { FactsOtherPhone, PhoneFactsCounts, PhoneFactsPeople, PhoneFactsShape } from "../common/facts"

/** One step in "Next for this phone": what to do, the fact it rests on, and the list it opens. */
export interface NextStep {
  key: "deleted" | "busiest" | "phone"
  title: string
  why: string
  action: string
  link: string
}

const n = (x: number) => x.toLocaleString("en-US")
const plural = (x: number, one: string, many: string) => `${n(x)} ${x === 1 ? one : many}`

/** A phone tag and name for a sentence ("PH4 · Orrin Ravensworth"); "another phone in this case" when unknown. */
export type PhoneWords = (extractionId: string) => string | null

/**
 * Up to 3 steps, worked out from the phone's facts and ranked in a fixed order: the deleted messages the report
 * still holds, the busiest day, then the other phone of the case this phone exchanged the most messages with.
 * A step whose fact is missing is left out; nothing is guessed. Each step states only what is counted, never what
 * opening it will find.
 */
export function nextSteps(
  counts: PhoneFactsCounts | undefined,
  shape: PhoneFactsShape | undefined,
  people: PhoneFactsPeople | undefined,
  phoneWords: PhoneWords,
): NextStep[] {
  const out: NextStep[] = []
  const deleted = counts?.tiles.find((t) => t.key === "deleted")
  const msgs = deleted?.parts.find((p) => p.key === "messages" || p.label === "Messages")
  if (msgs && msgs.count > 0 && msgs.link) {
    out.push({
      key: "deleted",
      title: `Read the ${plural(msgs.count, "deleted message", "deleted messages")} Loupe recovered`,
      why: `The report marks ${msgs.count === 1 ? "it" : "them"} deleted.`,
      action: msgs.count === 1 ? "Open it" : `Open the ${n(msgs.count)}`,
      link: msgs.link,
    })
  }
  const busiest = shape?.busiest_days?.[0]
  if (busiest && busiest.count > 0 && busiest.link) {
    const k = busiest.by_kind
    const places = k.locations + k.navigation
    const bits = [k.messages ? plural(k.messages, "message", "messages") : null, k.calls ? plural(k.calls, "call", "calls") : null,
      places ? plural(places, "place", "places") : null].filter(Boolean) as string[]
    const list = bits.length > 1 ? `${bits.slice(0, -1).join(", ")} and ${bits[bits.length - 1]}` : bits[0]
    out.push({
      key: "busiest",
      title: `Look at ${formatDayLong(busiest.day)}, the busiest day`,
      why: `${plural(busiest.count, "record", "records")}${list ? `: ${list}` : ""}.`,
      action: "Open that day",
      link: busiest.link,
    })
  }
  const other: FactsOtherPhone | undefined = people?.phones?.find((p) => p.messages > 0)
  if (other) {
    const who = phoneWords(other.extraction_id) ?? "another phone in this case"
    out.push({
      key: "phone",
      title: `Line this phone up with ${who}`,
      why: `This phone holds ${plural(other.messages, "message", "messages")}${other.calls ? ` and ${plural(other.calls, "call", "calls")}` : ""} with that phone's owner, the most of any phone in this case.`,
      action: `Open the ${plural(other.messages, "message", "messages")}`,
      link: other.messages_link,
    })
  }
  return out
}
