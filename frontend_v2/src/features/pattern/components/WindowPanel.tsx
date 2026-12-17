import { useState } from "react"
import { SourceExport } from "@/features/phones/analysis/SourceExport"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { phoneLinkHref } from "@/features/phones/phone-links"
import { patternAPI, type LaneItem } from "../api"
import { Lanes, type LaneRow } from "./Lanes"
import { bandsFromHours, splitPassive } from "../lanes-lib"
import { errorWords, keyDateWords } from "../lanes-lib"
import { KeepResult } from "./CollectBar"
import { useFinancialPresence } from "@/features/phones/financial-presence"

/** An amount in the currency's own minor unit (JPY has none), never a fixed hundredth. */
function minorWords(minor: number, currency: string) {
  let digits = 2
  try {
    digits = new Intl.NumberFormat("en-US", { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 2
  } catch {
    /* an unknown code keeps two places */
  }
  return `${(minor / 10 ** digits).toFixed(digits)} ${currency}`
}

/**
 * The window around a moment (07 J-5; 04 section 8.6): one lane per phone with its availability, a Case events lane
 * and a payments lane, drawn by the shared Lanes component. Used by the Case Timeline and the incident window.
 */
export interface CaseEventLike {
  key: string
  name: string
  type: string
  at: string | null
  /** The calendar day (YYYY-MM-DD) of an event with a date and no time. */
  date?: string | null
  /** A ledger payment: it has a date and no time, so its window is its whole day. */
  payment?: boolean
}

export const DATE_ONLY_WORDS = "This payment has a date but no time. Showing the whole day."

export function WindowPanel({ caseId, at, day, range, caseEvents, zone = "case", onClose, exportable = false, phones }: {
  /** Only these phones' lanes (phone layers); absent, every phone. */
  phones?: string[]
  caseId: string
  /** The moment the window is around; for a date-only anchor, the start of its day. */
  at: string
  /** A date-only anchor (YYYY-MM-DD): the window is that whole day in the zone, never a time of day. */
  day?: string | null
  /** A window with its own start and end (a statement's window); the span choices then do not apply. */
  range?: { start: string; end: string } | null
  /** Offer the export of every message and call in the window as shown (07 J-14b, incident window source). */
  exportable?: boolean
  caseEvents: CaseEventLike[]
  zone?: string
  onClose?: () => void
}) {
  const [span, setSpan] = useState("1h")
  const presence = useFinancialPresence(caseId)
  const q = useQuery({ queryKey: ["pattern-window", caseId, range ? `range:${range.start}:${range.end}` : day ? `day:${day}` : at, range ? "custom" : day ? "day" : span, zone],
    queryFn: () => range ? patternAPI.windowCustom(caseId, range.start, range.end, zone)
      : day ? patternAPI.windowDay(caseId, day, zone) : patternAPI.window(caseId, at, span, zone) })
  let rows: LaneRow[] = []
  if (q.data) {
    const a = new Date(q.data.start).getTime()
    const b = new Date(q.data.end).getTime()
    const mark = (i: LaneItem) => ({ key: `${i.ref_kind}:${i.id}`, at: i.at, label: i.ref_kind === "comm_event" ? `${i.kind} ${i.direction}` : `${i.record_type} · ${i.field}`,
      tone: (i.strength as never) || "none", href: i.record_uid ? phoneLinkHref(caseId, { target_type: "phone_record", target_id: i.record_uid }) : null })
    rows = q.data.phones.filter((p) => !phones?.length || phones.includes(p.extraction_id)).flatMap((p): LaneRow[] => {
      const name = p.label || "Phone"
      const items: LaneItem[] = ["interaction", "communications", "places", "others"].flatMap((k) => p.lanes[k] || [])
      const main: LaneRow = {
        id: p.extraction_id, label: name, bands: bandsFromHours(p.availability[0]?.hours || []),
        total: (p.totals.interaction || 0) + (p.totals.communications || 0) + (p.totals.places || 0) + (p.totals.others || 0),
        marks: items.map(mark),
      }
      if (p.passive_as_hourly_counts) {
        // a crowded window returns its passive items as hourly counts: they stay counted together, one click away
        return [main, { id: `${p.extraction_id}-device`, label: `${name}: device events, sensor readings and records made without use`,
          total: (p.totals.device_state || 0) + (p.totals.passive || 0), collapsible: true, hiddenAs: ["device event, sensor reading or record made without use", "device events, sensor readings and records made without use"] as [string, string],
          note: p.limit_words || undefined, marks: (p.lanes.device_state || []).map(mark) }]
      }
      const parts = splitPassive(p.lanes.passive || [])
      const device = [...(p.lanes.device_state || []), ...parts.device]
      return [main, ...(parts.recorded.length ? [{
        id: `${p.extraction_id}-recorded`, label: `${name}: recorded without use`, total: parts.recorded.length,
        note: "notifications, cookies, app installs: the phone recorded them, no one needed to use it", marks: parts.recorded.map(mark),
      }] : []), {
        id: `${p.extraction_id}-device`, label: `${name}: device events and sensor readings`, total: device.length, collapsible: true,
        marks: device.map(mark),
      }, ...(parts.copies.length ? [{
        id: `${p.extraction_id}-copies`, label: `${name}: times of messages and calls already in its lane`, total: parts.copies.length,
        collapsible: true, hiddenAs: ["time of a message or call already shown", "times of messages and calls already shown"] as [string, string], marks: parts.copies.map(mark),
      }] : [])]
    })
    const inWindow = caseEvents.filter((e) => e.at && new Date(e.at).getTime() >= a && new Date(e.at).getTime() < b)
    rows.push({ id: "case", label: "Case events", total: inWindow.length,
      marks: inWindow.map((e) => ({ key: e.key, at: e.at as string, label: `${e.type} · ${e.name}`, tone: "case" })) })
    rows.push({ id: "money", label: "Money", total: q.data.money_total, marks: [],
      absent: presence.data && !presence.data.has_financial_evidence ? presence.data.phone_sentence ?? undefined : undefined,
      allDay: q.data.money.map((m) => ({ key: m.transaction_id, label: `${minorWords(m.amount_minor, m.currency)}${m.counterparty ? ` · ${m.counterparty}` : ""}`, detail: m.date_words })) })
  }
  return (
    <section aria-label="Window around this moment" className="rounded border bg-card p-3">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-medium">{range ? `From ${range.start.replace("T", " ").slice(0, 16)} to ${range.end.replace("T", " ").slice(0, 16)} UTC` : day ? `The whole of ${day}` : Number.isFinite(Date.parse(at)) ? `Around ${new Date(at).toISOString().replace("T", " ").slice(0, 16)} UTC` : `Around ${at}`}</h3>
        <span className="flex items-center gap-1">
          {/* a whole day's moment is its start in the window's zone (the server's midnight), never midnight UTC */}
          {(!day || q.data) && <SaveMoment caseId={caseId} at={day ? (q.data as { start: string }).start : at} zone={q.data?.zone || "UTC"} />}
          {exportable && q.data && <SourceExport caseId={caseId} source="incident_window" refBody={{ start: q.data.start, end: q.data.end }} label="Export the messages and calls…" />}
          {onClose && <Button size="sm" variant="ghost" onClick={onClose}>Close</Button>}
        </span>
      </div>
      {q.isLoading && <p className="text-sm text-muted-foreground">Opening the window…</p>}
      {q.isError && <p role="alert" className="text-sm text-destructive">{errorWords(q.error)}</p>}
      {day && <p className="text-sm" data-testid="date-only-anchor">{DATE_ONLY_WORDS}</p>}
      {q.data?.zone_note && <p className="text-xs text-muted-foreground">{q.data.zone_note}</p>}
      {q.data && <Lanes start={q.data.start} end={q.data.end} zone={q.data.zone} zoneBasis={q.data.zone_basis} rows={rows}
        span={day || range ? undefined : span} onSpan={day || range ? undefined : setSpan}
        header={<KeepResult caseId={caseId} origin="Added from the window around a moment"
          request={{ kind: "window", start: q.data.start, end: q.data.end, zone: q.data.zone }} />} />}
    </section>
  )
}

/** Save the window's moment as a key date (07 J-5 "Save the anchor as a case key date"). */
function SaveMoment({ caseId, at, zone }: { caseId: string; at: string; zone: string }) {
  const qc = useQueryClient()
  const [said, setSaid] = useState<string | null>(null)
  async function save() {
    const label = window.prompt("Name this key date")
    if (!label || !label.trim()) return
    try {
      await patternAPI.createKeyDate(caseId, { kind: "date", label: label.trim(), instant: at, zone })
      setSaid("Saved as a key date in Workspace.")
      await qc.invalidateQueries({ queryKey: ["pattern-key-dates", caseId] })
    } catch (e) { setSaid(errorWords(e)) }
  }
  return said ? <span className="text-xs" aria-live="polite">{said}</span>
    : <Button size="sm" variant="ghost" onClick={save}>Save this moment as a key date</Button>
}

/**
 * The Timeline's entry to the window: "Open the window around this" opens the lanes around the chosen event, or the
 * latest timed event, or, when the case's timeline has no timed event, the latest moment on the case's phones.
 */
export function TimelineWindowBar({ caseId, events, selectedKey }: {
  caseId: string
  events: CaseEventLike[]
  selectedKey?: string | null
}) {
  const [open, setOpen] = useState<{ at: string; day: string | null } | null>(null)
  const subjects = useQuery({ queryKey: ["pattern-subjects", caseId], queryFn: () => patternAPI.subjects(caseId) })
  const keys = useQuery({ queryKey: ["pattern-key-dates", caseId], queryFn: () => patternAPI.keyDates(caseId, "date") })
  const timed = events.filter((e) => e.at)
  // a selected payment has a date and no time: its window is its whole day (07 J-5, a ledger payment start)
  const selected = events.find((e) => e.key === selectedKey)
  const payment = selected && !selected.at && selected.payment && selected.date && /^\d{4}-\d{2}-\d{2}$/.test(selected.date) ? selected : null
  const chosen = payment || timed.find((e) => e.key === selectedKey) || timed[timed.length - 1]
  const phoneLast = subjects.data?.extractions.map((e) => e.last).filter(Boolean).sort().pop() || null
  const anchor = payment ? { at: `${payment.date}T00:00:00Z`, day: payment.date as string }
    : (chosen?.at || phoneLast) ? { at: (chosen?.at || phoneLast) as string, day: null } : null
  if (!anchor || (subjects.data && subjects.data.total_extractions === 0)) return null
  return (
    <div className="flex flex-col gap-2 border-b px-4 py-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Button size="sm" variant="outline" onClick={() => setOpen(anchor)}>Open the window around this</Button>
        <span className="text-xs text-muted-foreground">
          {payment ? `The day of "${payment.name}", ${payment.date}` : chosen ? `Around "${chosen.name}"` : "Around the latest moment on the case's phones"}
        </span>
        {(keys.data?.items || []).length > 0 && <span className="text-xs">Or a key date:</span>}
        {(keys.data?.items || []).map((k) => k.instant_utc && (
          <Button key={k.entry_id} size="sm" variant="ghost" onClick={() => setOpen({ at: k.instant_utc as string, day: null })}>{keyDateWords(k)}</Button>
        ))}
      </div>
      {open && <WindowPanel key={open.day ?? open.at} caseId={caseId} at={open.at} day={open.day} caseEvents={events} onClose={() => setOpen(null)} />}
    </div>
  )
}
