import { useEffect, useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { goToDay, validTime } from "./timeline-tools"

const input = "h-8 min-w-0 rounded-md border bg-background px-1.5 text-sm"

/**
 * The phones timeline's dates (cf-phonetime): From and To, each a day with an optional time in the case's zone, and
 * Go to date, which moves the list to a day without narrowing it. ``days``: the list's days, for Go to date.
 */
export function TimelineDates({ window, ft, tt, zoneLabel, days, onApply, onGo }: {
  window: { from: string; to: string } | null
  ft: string | null
  tt: string | null
  zoneLabel: string
  days: string[]
  onApply: (v: { from: string; to: string; ft: string | null; tt: string | null } | null) => void
  onGo: (day: string) => void
}) {
  const [from, setFrom] = useState(window?.from ?? "")
  const [to, setTo] = useState(window?.to ?? "")
  const [fromT, setFromT] = useState(ft ?? "")
  const [toT, setToT] = useState(tt ?? "")
  const [go, setGo] = useState("")
  const [note, setNote] = useState<string | null>(null)
  // a window chosen elsewhere (the week strip, That day) shows here
  useEffect(() => { setFrom(window?.from ?? ""); setTo(window?.to ?? ""); setFromT(ft ?? ""); setToT(tt ?? "") }, [window?.from, window?.to, ft, tt])

  const a = from || to
  const b = to || from
  const wrong = !a ? null : a > b ? "The From date is after the To date." : a === b && validTime(fromT) && validTime(toT) && fromT > toT ? "The From time is after the To time." : null
  const apply = (e: FormEvent) => {
    e.preventDefault()
    if (!a || wrong) return
    onApply({ from: a, to: b, ft: validTime(fromT) ? fromT : null, tt: validTime(toT) ? toT : null })
  }
  const goTo = (e: FormEvent) => {
    e.preventDefault()
    if (!go) return
    const r = goToDay(days, go)
    setNote(r.words)
    if (r.day) onGo(r.day)
  }
  return (
    <div className="flex flex-col gap-1.5 px-2" role="group" aria-label="Dates">
      <p className="pb-0.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">Dates</p>
      <form onSubmit={apply} className="flex flex-col gap-1.5" aria-label="Show only these dates">
        <label className="grid grid-cols-[2.5rem_1fr_5.5rem] items-center gap-1 text-sm">
          <span>From</span>
          <input type="date" className={input} value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date" />
          <input type="time" className={input} value={fromT} onChange={(e) => setFromT(e.target.value)} aria-label="From time" />
        </label>
        <label className="grid grid-cols-[2.5rem_1fr_5.5rem] items-center gap-1 text-sm">
          <span>To</span>
          <input type="date" className={input} value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date" />
          <input type="time" className={input} value={toT} onChange={(e) => setToT(e.target.value)} aria-label="To time" />
        </label>
        {wrong && <p role="alert" className="text-xs">{wrong}</p>}
        <div className="flex flex-wrap gap-1.5">
          <Button type="submit" size="sm" variant="outline" disabled={!a || !!wrong} disabledReason={!a ? "Choose a From or To date first." : wrong ?? undefined}>Show these dates</Button>
          {window && <Button type="button" size="sm" variant="ghost" onClick={() => onApply(null)}>Every date</Button>}
        </div>
        <p className="text-xs text-muted-foreground">Times are {zoneLabel}. A time left empty means the whole day.</p>
      </form>
      <form onSubmit={goTo} className="flex items-center gap-1.5 pt-1" aria-label="Go to a date">
        <input type="date" className={`${input} flex-1`} value={go} onChange={(e) => setGo(e.target.value)} aria-label="Day to go to" />
        <Button type="submit" size="sm" variant="outline" disabled={!go} disabledReason="Choose a date to go to.">Go to date</Button>
      </form>
      {note && <p role="status" className="text-xs">{note}</p>}
    </div>
  )
}
