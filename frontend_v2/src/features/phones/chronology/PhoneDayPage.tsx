import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import type { FeatureCollection, Point } from "geojson"
import { Button } from "@/components/ui/button"
import { getPhones } from "../api"
import { CaseZonePicker } from "../ui/CaseZonePicker"
import { phoneMark } from "../lib/phone-palette"
import {
  addedWords, addToCaseTimeline, CHRONO_KINDS, chronoDayQuery, chronoDaysQuery, chronoError, DEFAULT_CHRONO_KINDS,
  locateRecord, removeFromCaseTimeline, zoneWords, type ChronoDay, type ChronoItem, type ChronoKind,
} from "./chrono-api"
import { groupRows, runWords } from "./group"

const PlacesMap = lazy(() => import("@/features/map/components/PlacesMap").then((m) => ({ default: m.PlacesMap })))

const MAIN = new Set<ChronoKind>(DEFAULT_CHRONO_KINDS)
const KIND_SHORT: Record<ChronoKind, string> = {
  messages: "Message", calls: "Call", navigation: "Navigation", locations: "Place", emails: "Email", media: "Media",
  web: "Web", apps: "App", accounts: "Account", device: "Device", sensor: "Sensor", other: "Other",
}

function parseKinds(v: string | null): ChronoKind[] {
  const ks = (v ?? "").split(",").filter((k): k is ChronoKind => (CHRONO_KINDS as readonly string[]).includes(k))
  return ks.length ? ks : DEFAULT_CHRONO_KINDS
}

/** One phone's day (lx-phonechrono): messages, calls, navigation and places in time order in the case time zone,
 * grouped by day, with a small map of the day's places. A person chooses records and adds them to the case timeline;
 * a record already there is marked and comes off in one click. Other phones are one choice away ("Add a phone"). */
export function PhoneDayPage() {
  const { id: caseId = "", extraction = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const qc = useQueryClient()
  const others = useMemo(() => (params.get("with") ?? "").split(",").filter((p) => p && p !== extraction), [params, extraction])
  const phones = useMemo(() => [extraction, ...others], [extraction, others])
  const kinds = useMemo(() => parseKinds(params.get("kinds")), [params])
  const record = params.get("record")
  const [moreKinds, setMoreKinds] = useState(() => kinds.some((k) => !MAIN.has(k)))
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [note, setNote] = useState<string | null>(null)

  const set = (patch: Record<string, string | null>) => {
    const q = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "") q.delete(k)
      else q.set(k, v)
    }
    setParams(q, { replace: false })
  }

  const phonesQ = useQuery({ queryKey: ["phones", caseId], queryFn: () => getPhones(caseId), enabled: !!caseId })
  const daysQ = useQuery({ ...chronoDaysQuery(caseId, phones, kinds), enabled: !!caseId && !!extraction, placeholderData: (prev) => prev })
  // Show on Timeline arrives with a record and no day: find the record's day once
  const locQ = useQuery({ queryKey: ["phone-chrono-locate", caseId, record], queryFn: () => locateRecord(caseId, record!), enabled: !!record && !params.get("day"), retry: false })
  const days = daysQ.data?.days ?? []
  const noTime = params.get("day") === "none" || (!!record && !params.get("day") && locQ.data?.day === null)
  const day = noTime ? null : params.get("day") ?? locQ.data?.day ?? (record ? null : days[0]?.day ?? null)
  const waitingForLocate = !!record && !params.get("day") && locQ.isLoading
  const dayQ = useQuery({
    ...chronoDayQuery(caseId, phones, kinds, day),
    enabled: !!caseId && !waitingForLocate && (noTime || !!day),
    placeholderData: (prev) => prev,
  })
  const kindsKey = kinds.join(",")
  const phonesKey = phones.join(",")
  useEffect(() => setChosen(new Set()), [day, kindsKey, phonesKey])

  // scroll the record a Show on Timeline link opened into view, once its day has loaded
  useEffect(() => {
    if (!record || !dayQ.data) return
    const el = document.querySelector(`[data-record="${CSS.escape(record)}"]`)
    if (el) el.scrollIntoView({ block: "center" })
  }, [record, dayQ.data])

  const add = useMutation({
    mutationFn: (uids: string[]) => addToCaseTimeline(caseId, uids),
    onSuccess: (r) => {
      setNote(addedWords(r))
      setChosen(new Set())
      void qc.invalidateQueries({ queryKey: ["phone-chrono-day", caseId] })
      void qc.invalidateQueries({ queryKey: ["timeline", caseId] })
    },
  })
  const remove = useMutation({
    mutationFn: (key: string) => removeFromCaseTimeline(caseId, key),
    onSuccess: () => {
      setNote("Taken off the case timeline. The phone record itself is unchanged.")
      void qc.invalidateQueries({ queryKey: ["phone-chrono-day", caseId] })
      void qc.invalidateQueries({ queryKey: ["timeline", caseId] })
    },
  })

  const phoneList = useMemo(() => phonesQ.data?.phones ?? [], [phonesQ.data])
  const me = phoneList.find((p) => p.extraction_id === extraction)
  const indexOf = useCallback((id: string) => Math.max(0, phoneList.findIndex((p) => p.extraction_id === id)), [phoneList])
  const dayIndex = day ? days.findIndex((d) => d.day === day) : -1
  const prev = dayIndex > 0 ? days[dayIndex - 1].day : null
  const next = dayIndex >= 0 && dayIndex < days.length - 1 ? days[dayIndex + 1].day : null
  const title = me ? `${me.label}${me.owner?.name ? ` · ${me.owner.name}` : ""}` : "This phone"

  const toggle = (uids: string[], on: boolean) =>
    setChosen((s) => {
      const n = new Set(s)
      for (const u of uids) {
        if (on) n.add(u)
        else n.delete(u)
      }
      return n
    })

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b px-4 py-3">
        <h1 className="text-lg font-semibold">Day by day</h1>
        <span className="text-sm">{others.length ? `${phones.length} phones` : title}</span>
        <Link className="text-sm underline" to={`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}`}>About this phone</Link>
        <Link className="text-sm underline" to={`/cases/${encodeURIComponent(caseId)}/timeline`}>Case timeline</Link>
        <CaseZonePicker
          caseId={caseId}
          className="ml-auto"
          onChanged={() => {
            void qc.invalidateQueries({ queryKey: ["phone-chrono-days", caseId] })
            void qc.invalidateQueries({ queryKey: ["phone-chrono-day", caseId] })
          }}
        />
      </header>

      <div className="flex flex-col gap-3 px-4 py-3">
        {daysQ.data && (
          <p className="text-sm text-muted-foreground">
            {zoneWords(daysQ.data.zone)} Navigation means searches and trips in maps, ride and navigation apps, picked out by the app's name.
          </p>
        )}

        <DayPicker
          days={days}
          day={day}
          noTime={noTime}
          noTimeCount={daysQ.data?.no_time ?? 0}
          prev={prev}
          next={next}
          onDay={(d) => set({ day: d, record: null })}
        />

        <fieldset className="flex flex-wrap items-center gap-2" aria-label="Kinds of record">
          <legend className="sr-only">Kinds of record</legend>
          {(daysQ.data?.kinds ?? []).filter((k) => moreKinds || MAIN.has(k.key) || kinds.includes(k.key)).map((k) => {
            const on = kinds.includes(k.key)
            return (
              <label key={k.key} className="flex items-center gap-1.5 rounded border px-2 py-1 text-sm">
                <input
                  type="checkbox"
                  checked={on}
                  disabled={on && kinds.length === 1}
                  onChange={() => set({ kinds: (on ? kinds.filter((x) => x !== k.key) : [...kinds, k.key]).join(",") })}
                />
                {k.label} <span className="text-muted-foreground">{k.count.toLocaleString()}</span>
              </label>
            )
          })}
          <Button size="sm" variant="ghost" aria-expanded={moreKinds} onClick={() => setMoreKinds((v) => !v)}>
            {moreKinds ? "Fewer kinds" : "More kinds"}
          </Button>
        </fieldset>

        <PhonesChoice
          phones={phoneList.map((p) => ({ id: p.extraction_id, label: p.label }))}
          current={extraction}
          others={others}
          onChange={(ids) => set({ with: ids.filter((x) => x !== extraction).join(",") || null })}
        />

        {note && <p role="status" className="text-sm">{note}</p>}
        {(add.isError || remove.isError) && (
          <p role="alert" className="text-sm">{chronoError(add.error ?? remove.error, "The case timeline could not be changed. Reload the page and try again.")}</p>
        )}
      </div>

      {daysQ.isError && <p role="alert" className="px-4 text-sm">{chronoError(daysQ.error, "This phone's days could not be read. Reload the page.")}</p>}
      {daysQ.data && !days.length && !daysQ.data.no_time && (
        <p className="px-4 text-sm">This phone holds no records of the kinds chosen. Choose more kinds above.</p>
      )}
      {locQ.isError && <p role="alert" className="px-4 text-sm">{chronoError(locQ.error, "That record could not be found on this phone. Choose a day above.")}</p>}

      <div className="grid min-h-0 gap-4 px-4 pb-24 lg:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="The day's records" className="min-w-0">
          {(dayQ.isLoading || waitingForLocate) && <p role="status" className="text-sm">Reading the day</p>}
          {dayQ.isError && <p role="alert" className="text-sm">{chronoError(dayQ.error, "This day could not be read. Reload the page.")}</p>}
          {dayQ.data && (
            <DayList
              d={dayQ.data}
              many={phones.length > 1}
              indexOf={indexOf}
              chosen={chosen}
              focus={record}
              onToggle={toggle}
              onRemove={(key) => remove.mutate(key)}
              removing={remove.isPending}
            />
          )}
        </section>
        <aside aria-label="The day's places" className="lg:sticky lg:top-0 lg:self-start">
          {dayQ.data && <DayMap d={dayQ.data} indexOf={indexOf} />}
        </aside>
      </div>

      {chosen.size > 0 && (
        <div className="sticky bottom-0 z-10 flex flex-wrap items-center gap-2 border-t bg-background px-4 py-2" role="region" aria-label="Chosen records">
          <span className="text-sm">{chosen.size} chosen</span>
          <Button size="sm" disabled={add.isPending} onClick={() => add.mutate([...chosen])}>
            Add to case timeline
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setChosen(new Set())}>
            Clear
          </Button>
          {add.isPending && <span role="status" className="text-sm">Adding</span>}
        </div>
      )}
    </div>
  )
}

function DayPicker({ days, day, noTime, noTimeCount, prev, next, onDay }: {
  days: { day: string; header: string; count: number }[]
  day: string | null
  noTime: boolean
  noTimeCount: number
  prev: string | null
  next: string | null
  onDay: (d: string) => void
}) {
  if (!days.length && !noTimeCount) return null
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" disabled={!prev} onClick={() => prev && onDay(prev)}>
        Day before
      </Button>
      <label className="flex items-center gap-2 text-sm">
        <span className="sr-only">Day</span>
        <select className="rounded border bg-background px-2 py-1" value={noTime ? "none" : day ?? ""} onChange={(e) => onDay(e.target.value)}>
          {!day && !noTime && <option value="">Choose a day</option>}
          {days.map((d) => (
            <option key={d.day} value={d.day}>
              {d.header} ({d.count.toLocaleString()})
            </option>
          ))}
          {noTimeCount > 0 && <option value="none">No time recorded ({noTimeCount.toLocaleString()})</option>}
        </select>
      </label>
      <Button size="sm" variant="outline" disabled={!next} onClick={() => next && onDay(next)}>
        Next day
      </Button>
      <span className="text-sm text-muted-foreground">{days.length.toLocaleString()} days with records</span>
    </div>
  )
}

function PhonesChoice({ phones, current, others, onChange }: {
  phones: { id: string; label: string }[]
  current: string
  others: string[]
  onChange: (ids: string[]) => void
}) {
  const rest = phones.filter((p) => p.id !== current)
  if (!rest.length) return null
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {others.length ? (
        <>
          <span>With {others.map((o) => phones.find((p) => p.id === o)?.label ?? "a phone").join(", ")}</span>
          <Button size="sm" variant="ghost" onClick={() => onChange([])}>
            This phone only
          </Button>
        </>
      ) : null}
      <label className="flex items-center gap-1.5">
        <span>Add a phone</span>
        <select
          className="rounded border bg-background px-2 py-1"
          value=""
          onChange={(e) => e.target.value && onChange([...others, e.target.value])}
        >
          <option value="">Choose</option>
          {rest.filter((p) => !others.includes(p.id)).map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}

function DayList({ d, many, indexOf, chosen, focus, onToggle, onRemove, removing }: {
  d: ChronoDay
  many: boolean
  indexOf: (id: string) => number
  chosen: Set<string>
  focus: string | null
  onToggle: (uids: string[], on: boolean) => void
  onRemove: (key: string) => void
  removing: boolean
}) {
  const rows = useMemo(() => groupRows(d.items), [d.items])
  const [open, setOpen] = useState<Set<string>>(new Set())
  if (!d.items.length) return <p className="text-sm">No records of the kinds chosen on this day.</p>
  return (
    <div>
      <h2 className="sticky top-0 z-[1] bg-background py-1 text-base font-semibold">
        {d.header} <span className="text-sm font-normal text-muted-foreground">{d.total.toLocaleString()} records</span>
      </h2>
      <ol className="divide-y" aria-label={`Records on ${d.header}`}>
        {rows.map((r) => {
          if (r.type === "one") return <Row key={r.item.uid} it={r.item} many={many} indexOf={indexOf} chosen={chosen} focus={focus} onToggle={onToggle} onRemove={onRemove} removing={removing} />
          const w = runWords(r.items)
          const isOpen = open.has(r.key) || r.items.some((i) => i.record_uid === focus)
          const uids = r.items.map((i) => i.record_uid)
          const all = uids.every((u) => chosen.has(u))
          return (
            <li key={r.key} className="py-1.5">
              <div className="grid grid-cols-[1.5rem_5.5rem_minmax(0,1fr)] items-start gap-2 text-sm">
                <input type="checkbox" aria-label={`Choose all ${r.items.length} place records`} checked={all} onChange={() => onToggle(uids, !all)} className="mt-1" />
                <span className="tabular-nums text-muted-foreground">{w.span}</span>
                <span>
                  <span className="mr-2 rounded bg-muted px-1.5 py-0.5 text-xs">Places</span>
                  {w.title}{" "}
                  <Button size="sm" variant="link" className="h-auto p-0" aria-expanded={isOpen} onClick={() => setOpen((s) => {
                    const n = new Set(s)
                    if (n.has(r.key)) n.delete(r.key)
                    else n.add(r.key)
                    return n
                  })}>
                    {isOpen ? "Hide them" : "Show each"}
                  </Button>
                </span>
              </div>
              {isOpen && (
                <ol className="ml-8 divide-y border-l pl-2">
                  {r.items.map((it) => <Row key={it.uid} it={it} many={many} indexOf={indexOf} chosen={chosen} focus={focus} onToggle={onToggle} onRemove={onRemove} removing={removing} />)}
                </ol>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function Row({ it, many, indexOf, chosen, focus, onToggle, onRemove, removing }: {
  it: ChronoItem
  many: boolean
  indexOf: (id: string) => number
  chosen: Set<string>
  focus: string | null
  onToggle: (uids: string[], on: boolean) => void
  onRemove: (key: string) => void
  removing: boolean
}) {
  const on = chosen.has(it.record_uid)
  const m = phoneMark(indexOf(it.phone.extraction_id))
  return (
    <li data-record={it.record_uid} className={`py-1.5 ${focus === it.record_uid ? "bg-amber-500/15" : ""}`}>
      <div className="grid grid-cols-[1.5rem_5.5rem_minmax(0,1fr)] items-start gap-2 text-sm">
        <input
          type="checkbox"
          aria-label={`Choose the ${KIND_SHORT[it.kind].toLowerCase()} at ${it.time.row}`}
          checked={on}
          disabled={!!it.on_case_timeline}
          onChange={() => onToggle([it.record_uid], !on)}
          className="mt-1"
        />
        <span className="tabular-nums" title={it.time.full}>{it.time.row}</span>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2">
            <span className="rounded bg-muted px-1.5 py-0.5 text-xs">{KIND_SHORT[it.kind]}</span>
            {many && (
              <span className="text-xs font-medium" style={{ color: m.light }}>
                {it.phone.label}
              </span>
            )}
            {it.who && <span className="font-medium">{it.who}</span>}
            {it.app && <span className="text-xs text-muted-foreground">{it.app}</span>}
            {it.deleted && <span className="text-xs">Deleted on the phone</span>}
          </div>
          <p className="line-clamp-3 whitespace-pre-wrap break-words">{it.what}</p>
          {it.where && <p className="text-xs text-muted-foreground">{it.where.text}</p>}
          {it.attachments > 0 && <p className="text-xs text-muted-foreground">{it.attachments === 1 ? "1 attachment" : `${it.attachments} attachments`}</p>}
          {it.on_case_timeline && (
            <p className="flex items-center gap-2 text-xs">
              <span className="font-medium">On the case timeline</span>
              <Button size="sm" variant="link" className="h-auto p-0 text-xs" disabled={removing} onClick={() => onRemove(it.on_case_timeline!)}>
                Remove
              </Button>
            </p>
          )}
        </div>
      </div>
    </li>
  )
}

function DayMap({ d, indexOf }: { d: ChronoDay; indexOf: (id: string) => number }) {
  const dots = useMemo<FeatureCollection<Point>>(() => ({
    type: "FeatureCollection",
    features: d.places.map((p) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [p.lon, p.lat] },
      properties: { colour: phoneMark(indexOf(p.phone)).light, accuracy: p.radius_m == null ? "not recorded" : "recorded" },
    })),
  }), [d.places, indexOf])
  if (!d.places.length)
    return <p className="text-sm text-muted-foreground">No record shown for this day holds a position, so there is no map. Places named only by a Wi-Fi network or a cell tower have no position of their own.</p>
  return (
    <Suspense fallback={<p role="status" className="text-sm">Loading the map</p>}>
      <PlacesMap layers={{ dots }} height={300} />
      <p className="mt-1 text-xs text-muted-foreground">{d.places.length.toLocaleString()} {d.places.length === 1 ? "position" : "positions"} on this day.</p>
    </Suspense>
  )
}

export default PhoneDayPage
