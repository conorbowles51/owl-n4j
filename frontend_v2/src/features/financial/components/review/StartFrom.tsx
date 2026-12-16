import { useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import type { Matter } from "../../lib/matters"
import { waysInUrl } from "../../lib/ways-in"
import type { WayIn, WayInSubject } from "../../stores/way-in"
import { FromAccount } from "./FromAccount"
import { FromPerson } from "./FromPerson"
import { FromProduction } from "./FromProduction"
import { FromStated, StatedLines } from "./FromStated"

const WAYS: { way: WayIn; label: string; words: string }[] = [
  { way: "person", label: "A person or business", words: "Their accounts, the money that reached them and who they dealt with." },
  { way: "account", label: "An account", words: "Its holders, and who it paid and was paid by." },
  { way: "stated", label: "A stated figure", words: "A loss someone else has put a number on, tested line by line." },
  { way: "production", label: "The whole production", words: "Every account and its holder, and the largest sums between them." },
]

/** "Or start from": the ways in besides a brief. Each reads the whole case; nothing is saved until the investigator
 * starts a matter with what they chose. */
export function StartFrom({ caseId, matters, matter, canEdit, heading, way, subject, onWay, onStarted }: {
  caseId: string
  matters: Matter[]
  matter?: Matter
  canEdit: boolean
  heading: string
  way: WayIn | null
  subject?: WayInSubject
  onWay: (way: WayIn | null) => void
  onStarted: (matter: Matter, way: WayIn) => void
}) {
  const started = (from: WayIn) => (m: Matter) => onStarted(m, from)
  const shared = { caseId, matters, canEdit }
  return (
    <section aria-labelledby="start-from-title" className="space-y-3" data-tour="ways-in" data-guide="embezzlement-ways-in">
      <h3 id="start-from-title" className="text-sm font-semibold">
        {heading}
      </h3>
      <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {WAYS.map((w) => (
          <li key={w.way}>
            <button
              type="button"
              aria-expanded={way === w.way}
              data-tour={`way-in-choose-${w.way}`}
              onClick={() => onWay(way === w.way ? null : w.way)}
              className={`h-full w-full rounded border p-3 text-left text-sm hover:bg-muted focus-visible:outline focus-visible:outline-2 ${way === w.way ? "border-foreground bg-muted" : "bg-card"}`}
            >
              <span className="block font-semibold">{w.label}</span>
              <span className="text-xs text-muted-foreground">{w.words}</span>
            </button>
          </li>
        ))}
      </ul>
      {way && (
        <div className="rounded border p-3" role="region" aria-label={WAYS.find((w) => w.way === way)?.label}>
          {way === "person" && <FromPerson {...shared} subject={subject} onStarted={started("person")} />}
          {way === "account" && <FromAccount {...shared} subject={subject} onStarted={started("account")} />}
          {way === "stated" && (
            <div className="space-y-4">
              {matter && <StatedLines caseId={caseId} matter={matter} canEdit={canEdit} />}
              <FromStated {...shared} onStarted={started("stated")} />
            </div>
          )}
          {way === "production" && <FromProduction caseId={caseId} />}
        </div>
      )}
    </section>
  )
}

/** The first screen of a case with no matter: a brief in the investigator's own words. Saving it starts the matter. */
export function FirstBrief({ caseId, canEdit, onStarted }: { caseId: string; canEdit: boolean; onStarted: (matter: Matter) => void }) {
  const client = useQueryClient()
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  if (!canEdit) return <p className="text-sm text-muted-foreground">No matter is started in this case yet.</p>
  return (
    <div className="space-y-2 rounded border p-3" data-tour="way-in-first-brief">
      <h3 className="text-sm font-semibold">Write a brief</h3>
      <p className="text-xs text-muted-foreground">
        Say in your own words what this investigation is about: whose money, who had access to it, when, and what is said to be missing.
        Every check still runs on the whole production, so money your brief does not mention is shown too.
      </p>
      <textarea
        aria-label="Your brief"
        className="min-h-28 w-full rounded border bg-background px-2 py-1 text-sm"
        value={text}
        maxLength={20000}
        placeholder="For example: who trusted whom with which money, since when, and what is missing."
        onChange={(e) => setText(e.target.value)}
      />
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      <Button
        size="sm"
        disabled={busy || !text.trim()}
        onClick={async () => {
          setBusy(true)
          setError("")
          try {
            const matter = (await fetchAPI(waysInUrl(caseId, "start"), { method: "POST", body: { way: "brief", brief: text.trim() } })) as Matter
            await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
            onStarted(matter)
          } catch (e) {
            setError(e instanceof Error ? e.message : "The brief could not be saved.")
          } finally {
            setBusy(false)
          }
        }}
      >
        {busy ? "Saving…" : "Save the brief"}
      </Button>
    </div>
  )
}
