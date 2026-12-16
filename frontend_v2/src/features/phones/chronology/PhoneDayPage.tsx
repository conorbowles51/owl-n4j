import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import type { FeatureCollection, LineString, Point } from "geojson"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { recordPath } from "@/lib/record-links"
import { getPhones } from "../api"
import { liveCollectClient, type CollectLink } from "../collect.api"
import { PhonePageHeader } from "../common/PhonePageHeader"
import { useCasePhoneTags } from "../common/use-phone-tags"
import { useKeptScroll } from "../common/use-kept-scroll"
import { useCollectTargets } from "../hooks/use-collect"
import { AddToMenu } from "../ui/AddToMenu"
import {
  addedWords, addToCaseTimeline, CHRONO_KINDS, chronoDayQuery, chronoDaysQuery, chronoError, DEFAULT_CHRONO_KINDS,
  locateRecord, removeFromCaseTimeline, type ChronoDay, type ChronoItem, type ChronoKind,
} from "./chrono-api"
import { buildMonths, openingDay, shapeQuery, shortDay, spanWords, type CalMonth, type PhoneShape } from "./day-calendar"
import { groupRows, numberPlaces, rowKey, runWords, type ChronoRow, type DayPin } from "./group"

const PlacesMap = lazy(() => import("@/features/map/components/PlacesMap").then((m) => ({ default: m.PlacesMap })))

/** The toggles, in the design's order and words; the kinds after "Phone events" show only when the phone has some. */
const KIND_TOGGLES: { key: ChronoKind; label: string; always: boolean }[] = [
  { key: "messages", label: "Messages", always: true },
  { key: "calls", label: "Calls", always: true },
  { key: "locations", label: "Places", always: true },
  { key: "navigation", label: "Maps and directions", always: true },
  { key: "web", label: "Web and searches", always: true },
  { key: "device", label: "Phone events", always: true },
  { key: "app_use", label: "App use", always: true },
  { key: "apps", label: "Installed apps and notifications", always: false },
  { key: "emails", label: "Emails", always: false },
  { key: "media", label: "Photos and media", always: false },
  { key: "accounts", label: "Accounts and contacts", always: false },
  { key: "sensor", label: "Sensor readings", always: false },
  { key: "other", label: "Other records", always: false },
]
const KIND_SHORT: Record<ChronoKind, string> = {
  messages: "Message", calls: "Call", navigation: "Directions", locations: "Place", emails: "Email", media: "Media",
  web: "Web", app_use: "App use", apps: "App", accounts: "Account", device: "Phone event", sensor: "Sensor", other: "Other",
}
const KIND_TONE: Partial<Record<ChronoKind, string>> = {
  messages: "text-sky-700 dark:text-sky-300", calls: "text-indigo-700 dark:text-indigo-300",
  navigation: "text-emerald-700 dark:text-emerald-300", locations: "text-emerald-700 dark:text-emerald-300",
  web: "text-violet-700 dark:text-violet-300",
}
const SHADE = [
  "border border-border bg-muted/40",
  "bg-sky-200 dark:bg-sky-900",
  "bg-sky-400 dark:bg-sky-700",
  "bg-sky-600 dark:bg-sky-500",
  "bg-sky-800 dark:bg-sky-300",
]

function parseKinds(v: string | null): ChronoKind[] {
  const ks = (v ?? "").split(",").filter((k): k is ChronoKind => (CHRONO_KINDS as readonly string[]).includes(k))
  return ks.length ? ks : DEFAULT_CHRONO_KINDS
}

/** A phone, day by day (pd-day, design Day.dc.html). It opens on the phone's busiest day. A calendar shades every day
 * by its count from pd-facts, with the busiest days and the empty stretches linked. One time-ordered list holds the
 * kinds ticked above it, each row saying who and what in words. The day's places are numbered on a map in the
 * list's order, joined by a dashed line that is not a recorded route. Ticked rows go to the case timeline or a
 * finding from one bar; rows already on the timeline say so. */
export function PhoneDayPage() {
  const { id: caseId = "", extraction = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const qc = useQueryClient()
  const others = useMemo(() => (params.get("with") ?? "").split(",").filter((p) => p && p !== extraction), [params, extraction])
  const phones = useMemo(() => [extraction, ...others], [extraction, others])
  const kinds = useMemo(() => parseKinds(params.get("kinds")), [params])
  const record = params.get("record")
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [note, setNote] = useState<string | null>(null)
  // the day keeps its place when a record or the map is opened and the person comes Back
  const keptScroll = useKeptScroll("day")

  const set = (patch: Record<string, string | null>) => {
    const q = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "") q.delete(k)
      else q.set(k, v)
    }
    setParams(q, { replace: false })
  }

  const phonesQ = useQuery({ queryKey: ["phones", caseId], queryFn: () => getPhones(caseId), enabled: !!caseId && others.length > 0 })
  const shapeQ = useQuery({ ...shapeQuery(caseId, extraction), enabled: !!caseId && !!extraction })
  const daysQ = useQuery({ ...chronoDaysQuery(caseId, phones, kinds), enabled: !!caseId && !!extraction, placeholderData: (prev) => prev })
  // Show on Timeline arrives with a record and no day: find the record's day once
  const locQ = useQuery({ queryKey: ["phone-chrono-locate", caseId, record], queryFn: () => locateRecord(caseId, record!), enabled: !!record && !params.get("day"), retry: false })
  const days = useMemo(() => daysQ.data?.days ?? [], [daysQ.data])
  const noTime = params.get("day") === "none" || (!!record && !params.get("day") && locQ.data?.day === null)
  const asked = params.get("day") ?? locQ.data?.day ?? null
  const waitingForLocate = !!record && !params.get("day") && locQ.isLoading
  // the busiest day comes from pd-facts; until it answers (or if it fails) the first day with records stands in
  const waitingForShape = !asked && !record && shapeQ.isLoading
  const day = noTime ? null : record && !asked ? null : openingDay(asked, shapeQ.data, waitingForShape ? null : days[0]?.day ?? null)
  // "Several phones together" keeps the day: the same day with every other phone of the case beside this one
  const tags = useCasePhoneTags(caseId)
  const togetherHref = useMemo(() => {
    const q = new URLSearchParams(params)
    q.set("with", tags.active.map((p) => p.id).filter((p) => p !== extraction).join(","))
    q.delete("record")
    if (day) q.set("day", day)
    return `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}/day?${q.toString()}`
  }, [params, tags.active, caseId, extraction, day])
  const dayQ = useQuery({
    ...chronoDayQuery(caseId, phones, kinds, day),
    enabled: !!caseId && !waitingForLocate && (noTime || !!day),
    placeholderData: (prev) => prev,
  })
  // with placeholder data the last day stays on screen while the next loads; show a day only once it is the one asked for
  const shown = dayQ.data && (noTime ? dayQ.data.day === null : dayQ.data.day === day) ? dayQ.data : undefined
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

  const dayIndex = day ? days.findIndex((d) => d.day === day) : -1
  const prev = dayIndex > 0 ? days[dayIndex - 1].day : day ? [...days].reverse().find((d) => d.day < day)?.day ?? null : null
  const next = dayIndex >= 0 ? days[dayIndex + 1]?.day ?? null : day ? days.find((d) => d.day > day)?.day ?? null : null
  const rows = useMemo(() => (shown ? groupRows(shown.items) : []), [shown])
  const pins = useMemo(() => numberPlaces(rows), [rows])
  const pinOf = useMemo(() => new Map(pins.map((p) => [p.key, p.n])), [pins])
  const items = useMemo(() => new Map((shown?.items ?? []).map((i) => [i.record_uid, i])), [shown])
  const phoneLabel = (id: string) => phonesQ.data?.phones.find((p) => p.extraction_id === id)?.label ?? "a phone"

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
    <div className="flex h-full min-h-0 flex-col overflow-y-auto" ref={keptScroll} data-testid="day-scroll">
      <PhonePageHeader caseId={caseId} extraction={extraction} page="Day by day" togetherHref={togetherHref} />

      <div className="flex flex-col gap-3 px-4 pt-3 sm:px-7">
        <div className="flex flex-wrap items-start gap-x-7 gap-y-3">
          <div className="min-w-0 max-w-full">
            <h1 className="text-xl font-bold">Day by day</h1>
            <p className="mb-2 mt-0.5 text-sm text-muted-foreground">This phone's own record of each day. Tick what matters to put it on the case timeline.</p>
            {shapeQ.data && <Calendar shape={shapeQ.data} day={day} onDay={(d) => set({ day: d, record: null })} />}
            {shapeQ.isError && <p role="alert" className="text-sm">{chronoError(shapeQ.error, "The calendar of this phone's days could not be read. Reload the page.")}</p>}
          </div>
          <DayHeading
            shape={shapeQ.data}
            day={day}
            noTime={noTime}
            header={shown?.header ?? null}
            shown={shown?.total ?? null}
            defaultKinds={kindsKey === DEFAULT_CHRONO_KINDS.join(",")}
            prev={prev}
            next={next}
            onDay={(d) => set({ day: d, record: null })}
          />
        </div>

        <div className="-mx-4 flex items-center gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0" role="group" aria-label="What to show">
          {KIND_TOGGLES.map((t) => {
            const k = daysQ.data?.kinds.find((x) => x.key === t.key)
            const on = kinds.includes(t.key)
            if (!k || (!t.always && !k.count && !on)) return null
            return (
              <label key={t.key} className={`inline-flex h-8 shrink-0 cursor-pointer items-center gap-2 whitespace-nowrap rounded-full border px-3 text-[13px] font-medium ${on ? "border-sky-500/60 bg-sky-500/10" : "bg-background"}`}>
                <input
                  type="checkbox"
                  checked={on}
                  disabled={on && kinds.length === 1}
                  onChange={() => set({ kinds: (on ? kinds.filter((x) => x !== t.key) : [...kinds, t.key]).join(",") })}
                />
                {t.label} <span className="font-mono text-xs text-muted-foreground">{k.count.toLocaleString()}</span>
              </label>
            )
          })}
          {others.length > 0 && (
            <span className="flex items-center gap-2 text-sm">
              Also showing {others.map(phoneLabel).join(", ")}
              <Button size="sm" variant="ghost" onClick={() => set({ with: null })}>This phone only</Button>
            </span>
          )}
        </div>

        {note && <p role="status" className="text-sm">{note}</p>}
        {(add.isError || remove.isError) && (
          <p role="alert" className="text-sm">{chronoError(add.error ?? remove.error, "The case timeline could not be changed. Reload the page and try again.")}</p>
        )}
        {daysQ.isError && <p role="alert" className="text-sm">{chronoError(daysQ.error, "This phone's days could not be read. Reload the page.")}</p>}
        {daysQ.data && !days.length && !daysQ.data.no_time && (
          <p className="text-sm">This phone holds no records of the kinds ticked. Tick more kinds above.</p>
        )}
        {locQ.isError && <p role="alert" className="text-sm">{chronoError(locQ.error, "That record could not be found on this phone. Choose a day on the calendar.")}</p>}
      </div>

      <div className="mt-3 grid min-h-0 flex-1 border-t lg:grid-cols-[minmax(0,1fr)_minmax(320px,440px)]">
        <section aria-label={shown ? `Records on ${shown.header}` : "The day's records"} className="min-w-0">
          {(dayQ.isFetching || waitingForLocate || waitingForShape) && !shown && !dayQ.isError && <p role="status" className="px-7 py-3 text-sm">Reading the day</p>}
          {dayQ.isError && <p role="alert" className="px-7 py-3 text-sm">{chronoError(dayQ.error, "This day could not be read. Reload the page.")}</p>}
          {shown && (
            <DayList
              caseId={caseId}
              d={shown}
              rows={rows}
              pinOf={pinOf}
              many={phones.length > 1}
              chosen={chosen}
              focus={record}
              onToggle={toggle}
              onRemove={(key) => remove.mutate(key)}
              removing={remove.isPending}
            />
          )}
        </section>
        <aside aria-label={shown ? `Places on ${shown.header}` : "The day's places"} className="border-t bg-muted/20 px-5 py-4 lg:sticky lg:top-0 lg:self-start lg:border-l lg:border-t-0">
          {shown && <DayMap caseId={caseId} phones={phones} day={day} pins={pins} d={shown} />}
        </aside>
      </div>

      {chosen.size > 0 && (
        <ChosenBar
          caseId={caseId}
          chosen={[...chosen]}
          items={items}
          adding={add.isPending}
          onAdd={() => add.mutate([...chosen])}
          onClear={() => setChosen(new Set())}
        />
      )}
    </div>
  )
}

function Calendar({ shape, day, onDay }: { shape: PhoneShape; day: string | null; onDay: (d: string) => void }) {
  const months = useMemo(() => buildMonths(shape.days, shape.first_day, shape.last_day), [shape])
  const box = useRef<HTMLDivElement>(null)
  const month = day?.slice(0, 7)
  useEffect(() => {
    const el = month ? box.current?.querySelector<HTMLElement>(`[data-month="${month}"]`) : null
    if (el && box.current) box.current.scrollTop = el.offsetTop - box.current.offsetTop - 18
  }, [month])
  if (!months.length) return <p className="text-sm">No day on this phone has a record of these kinds, so the calendar is empty.</p>
  const first = shortDay(shape.first_day!)
  const last = shortDay(shape.last_day!)
  return (
    <div
      ref={box}
      role="grid"
      aria-label={`Records per day, ${first} to ${last}. The stronger the colour, the busier the day. Choose a day to open it.`}
      className="flex max-h-[128px] max-w-full flex-col gap-[3px] overflow-auto pr-1"
    >
      {months.map((m: CalMonth) => (
        <MonthRow key={m.key} m={m} day={day} onDay={onDay} />
      ))}
    </div>
  )
}

/** One month of the calendar. The row holds one tooltip for all its days, placed over the day pointed at or focused. */
function MonthRow({ m, day, onDay }: { m: CalMonth; day: string | null; onDay: (d: string) => void }) {
  const [at, setAt] = useState<{ label: string; left: number } | null>(null)
  const point = (el: HTMLElement, label: string) => setAt({ label, left: el.offsetLeft - (el.parentElement?.offsetLeft ?? 0) })
  return (
    <Tooltip disableHoverableContent open={at ? undefined : false}>
      <TooltipTrigger asChild>
        <div role="row" data-month={m.key} className="flex w-max items-center gap-[3px]">
          <span role="rowheader" className="w-[42px] shrink-0 text-[11px] text-muted-foreground" onPointerEnter={() => setAt(null)}>{m.name}</span>
          {m.cells.map((c, i) =>
            c.day ? (
              <button
                key={i}
                type="button"
                role="gridcell"
                aria-label={c.label}
                aria-selected={c.day === day}
                onPointerEnter={(e) => point(e.currentTarget, c.label)}
                onFocus={(e) => point(e.currentTarget, c.label)}
                onClick={() => onDay(c.day!)}
                className={`block size-[15px] shrink-0 rounded-[3px] ${SHADE[c.level]} ${c.day === day ? "outline outline-2 outline-offset-1 outline-foreground" : ""}`}
              />
            ) : (
              <span key={i} aria-hidden="true" className="block size-[15px] shrink-0" onPointerEnter={() => setAt(null)} />
            ),
          )}
        </div>
      </TooltipTrigger>
      {at && <TooltipContent align="start" alignOffset={at.left} className="pointer-events-none">{at.label}</TooltipContent>}
    </Tooltip>
  )
}

function DayHeading({ shape, day, noTime, header, shown, defaultKinds, prev, next, onDay }: {
  shape: PhoneShape | undefined
  day: string | null
  noTime: boolean
  header: string | null
  shown: number | null
  defaultKinds: boolean
  prev: string | null
  next: string | null
  onDay: (d: string) => void
}) {
  const [allGaps, setAllGaps] = useState(false)
  const n = day ? shape?.days.find((d) => d.day === day)?.count ?? 0 : shape?.no_time ?? 0
  const busiest = !!day && shape?.busiest_days[0]?.day === day
  const gaps = useMemo(() => [...(shape?.gaps ?? [])].sort((a, b) => b.days - a.days || a.first_day.localeCompare(b.first_day)), [shape])
  const GAPS_SHOWN = 2
  const gapsShown = allGaps ? gaps : gaps.slice(0, GAPS_SHOWN)
  return (
    <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-2 pt-1.5 sm:min-w-[280px]">
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" aria-label="Previous day with records" disabled={!prev} onClick={() => prev && onDay(prev)}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
        </Button>
        <h2 className="min-w-0 text-base font-bold sm:text-lg">{noTime ? "Records with no time" : header ?? (day ? shortDay(day) : "")}</h2>
        <Button size="sm" variant="outline" aria-label="Next day with records" disabled={!next} onClick={() => next && onDay(next)}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
        </Button>
      </div>
      {shape && (
        <p className="text-sm">
          {n.toLocaleString()} {n === 1 ? "record" : "records"}{noTime ? " with no time recorded" : ""}.
          {busiest ? " The busiest day on this phone." : ""}
          {!defaultKinds && shown != null ? ` ${shown.toLocaleString()} shown with the kinds ticked.` : ""}
        </p>
      )}
      {shape && (shape.busiest_days.length > 0 || gaps.length > 0 || shape.no_time > 0) && (
        <div className="text-sm leading-relaxed text-muted-foreground">
          {shape.busiest_days.length > 0 && (
            <div>
              Busiest days:{" "}
              {shape.busiest_days.slice(0, 3).map((b, i) => (
                <span key={b.day}>
                  {i > 0 && " · "}
                  <a href={`?day=${b.day}`} className="underline underline-offset-2 hover:text-foreground" onClick={(e) => (e.preventDefault(), onDay(b.day))}>
                    {shortDay(b.day, false)} ({b.count.toLocaleString()})
                  </a>
                </span>
              ))}
            </div>
          )}
          {gaps.length > 0 && (
            <div>
              Nothing recorded:{" "}
              {gapsShown.map((g, i) => (
                <span key={g.first_day}>
                  {i > 0 && " · "}
                  <a
                    href={`?day=${g.before.day}`}
                    title={`${g.words}. Opens ${shortDay(g.before.day)}, the last day with records before it.`}
                    className="underline underline-offset-2 hover:text-foreground"
                    onClick={(e) => (e.preventDefault(), onDay(g.before.day))}
                  >
                    {spanWords(g.first_day, g.last_day)}
                  </a>
                </span>
              ))}
              {gaps.length > GAPS_SHOWN && (
                <Button size="sm" variant="link" className="ml-1 h-auto p-0 text-sm" aria-expanded={allGaps} onClick={() => setAllGaps((v) => !v)}>
                  {allGaps ? "fewer" : `and ${gaps.length - GAPS_SHOWN} more`}
                </Button>
              )}
            </div>
          )}
          {shape.no_time > 0 && (
            <div>
              No time recorded:{" "}
              <a href="?day=none" className="underline underline-offset-2 hover:text-foreground" onClick={(e) => (e.preventDefault(), onDay("none"))}>
                {shape.no_time.toLocaleString()} {shape.no_time === 1 ? "record" : "records"}
              </a>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function DayList({ caseId, d, rows, pinOf, many, chosen, focus, onToggle, onRemove, removing }: {
  caseId: string
  d: ChronoDay
  rows: ChronoRow[]
  pinOf: Map<string, number>
  many: boolean
  chosen: Set<string>
  focus: string | null
  onToggle: (uids: string[], on: boolean) => void
  onRemove: (key: string) => void
  removing: boolean
}) {
  const [open, setOpen] = useState<Set<string>>(new Set())
  if (!d.items.length) return <p className="px-7 py-3 text-sm">No records of the kinds ticked on this day. Tick more kinds above, or choose another day.</p>
  return (
    <ol className="divide-y" aria-label={`Records on ${d.header}`}>
      {rows.map((r) => {
        const pin = pinOf.get(rowKey(r))
        if (r.type === "one") return <Row key={r.item.uid} caseId={caseId} it={r.item} pin={pin} many={many} chosen={chosen} focus={focus} onToggle={onToggle} onRemove={onRemove} removing={removing} />
        const w = runWords(r.items)
        const isOpen = open.has(r.key) || r.items.some((i) => i.record_uid === focus)
        const free = r.items.filter((i) => !i.on_case_timeline).map((i) => i.record_uid)
        const all = free.length > 0 && free.every((u) => chosen.has(u))
        const src = r.items[0].who_words
        return (
          <li key={r.key} className={all ? "bg-sky-500/10" : ""}>
            <div className="flex items-start gap-3 px-4 py-2.5 sm:px-7">
              <input type="checkbox" aria-label={`Tick all ${r.items.length} place records, ${w.span}`} checked={all} disabled={!free.length} onChange={() => onToggle(free, !all)} className="mt-1 size-4 shrink-0" />
              <span className="hidden w-[64px] shrink-0 pt-0.5 font-mono text-xs text-muted-foreground sm:block">{w.span}</span>
              <span className={`hidden w-[82px] shrink-0 pt-0.5 text-xs font-semibold sm:block ${KIND_TONE.locations}`}>Places</span>
              <div className="min-w-0 flex-1">
                <div className="text-xs text-muted-foreground">
                  <span className="sm:hidden">{w.span} · <span className={`font-semibold ${KIND_TONE.locations}`}>Places</span>{src ? " · " : ""}</span>
                  {src && <span>{src}</span>}
                </div>
                <div className="mt-0.5 text-sm">
                  {w.title}{" "}
                  <Button size="sm" variant="link" className="h-auto p-0" aria-expanded={isOpen} onClick={() => setOpen((s) => {
                    const n = new Set(s)
                    if (n.has(r.key)) n.delete(r.key)
                    else n.add(r.key)
                    return n
                  })}>
                    {isOpen ? "Hide them" : "Show each"}
                  </Button>
                </div>
              </div>
              {pin != null && <PinMark n={pin} />}
            </div>
            {isOpen && (
              <ol className="ml-10 divide-y border-l">
                {r.items.map((it) => <Row key={it.uid} caseId={caseId} it={it} many={many} chosen={chosen} focus={focus} onToggle={onToggle} onRemove={onRemove} removing={removing} />)}
              </ol>
            )}
          </li>
        )
      })}
    </ol>
  )
}

function PinMark({ n }: { n: number }) {
  return (
    <span aria-label={`Place ${n} on the map`} className="flex size-[22px] shrink-0 items-center justify-center rounded-full bg-blue-600 font-mono text-xs font-semibold text-white">
      {n}
    </span>
  )
}

/** Where a row opens (task walk 8 Dec, T07: "a row opens nothing"): a message or call in its chat, at it; any other
 * record on its own page with every field the report holds. */
function rowHref(caseId: string, it: ChronoItem): { to: string; words: string } {
  if (it.source === "comm" && it.thread)
    return { to: `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(it.phone.extraction_id)}/records/conversations?record=${encodeURIComponent(it.record_uid)}`, words: "Show it in the chat" }
  return { to: recordPath(caseId, it.record_uid), words: "Open the record" }
}

function Row({ caseId, it, pin, many, chosen, focus, onToggle, onRemove, removing }: {
  caseId: string
  it: ChronoItem
  pin?: number
  many: boolean
  chosen: Set<string>
  focus: string | null
  onToggle: (uids: string[], on: boolean) => void
  onRemove: (key: string) => void
  removing: boolean
}) {
  const on = chosen.has(it.record_uid)
  const who = it.who_words ?? it.who
  const what = it.what_words ?? it.what
  const open = rowHref(caseId, it)
  return (
    <li data-record={it.record_uid} className={focus === it.record_uid ? "bg-sky-500/20" : on ? "bg-sky-500/10" : ""}>
      <div className="flex items-start gap-3 px-4 py-2.5 sm:px-7">
        <input
          type="checkbox"
          aria-label={`Tick the ${KIND_SHORT[it.kind].toLowerCase()} at ${it.time.row}`}
          checked={on}
          disabled={!!it.on_case_timeline}
          onChange={() => onToggle([it.record_uid], !on)}
          className="mt-1 size-4 shrink-0"
        />
        <span className="hidden w-[64px] shrink-0 pt-0.5 font-mono text-xs text-muted-foreground sm:block" title={it.time.full}>{it.time.row}</span>
        <span className={`hidden w-[82px] shrink-0 pt-0.5 text-xs font-semibold sm:block ${KIND_TONE[it.kind] ?? "text-muted-foreground"}`}>{KIND_SHORT[it.kind]}</span>
        <div className="min-w-0 flex-1">
          <div className="text-xs text-muted-foreground">
            <span className="sm:hidden">{it.time.row} · <span className={`font-semibold ${KIND_TONE[it.kind] ?? ""}`}>{KIND_SHORT[it.kind]}</span> · </span>
            {many && <span className="mr-1 font-medium text-foreground">{it.phone.label} ·</span>}
            {who && <span>{who}</span>}
            {it.deleted && <span> · Deleted on the phone</span>}
            {it.attachments > 0 && <span> · {it.attachments === 1 ? "1 attachment" : `${it.attachments} attachments`}</span>}
          </div>
          {what && <p className="mt-0.5 line-clamp-3 whitespace-pre-wrap break-words text-sm">{what}</p>}
          <Link className="mt-0.5 inline-block text-xs font-medium underline underline-offset-2 hover:no-underline" to={open.to}
            aria-label={`${open.words}: the ${KIND_SHORT[it.kind].toLowerCase()} at ${it.time.row}`}>{open.words}</Link>
        </div>
        {pin != null && <PinMark n={pin} />}
        {it.on_case_timeline && (
          <span className="flex shrink-0 flex-col items-end gap-1 text-[11px] sm:flex-row sm:items-center sm:gap-2">
            <span className="whitespace-nowrap rounded border border-emerald-600/50 px-1.5 py-px text-emerald-700 dark:text-emerald-300">On the case timeline</span>
            <Button size="sm" variant="link" className="h-auto p-0 text-[11px]" disabled={removing} onClick={() => onRemove(it.on_case_timeline!)}>
              Remove
            </Button>
          </span>
        )}
      </div>
    </li>
  )
}

function DayMap({ caseId, phones, day, pins, d }: { caseId: string; phones: string[]; day: string | null; pins: DayPin[]; d: ChronoDay }) {
  const layers = useMemo(() => {
    const dots: FeatureCollection<Point> = {
      type: "FeatureCollection",
      features: d.places.map((p) => ({ type: "Feature", geometry: { type: "Point", coordinates: [p.lon, p.lat] }, properties: { accuracy: p.radius_m == null ? "not recorded" : "recorded" } })),
    }
    const pinFc: FeatureCollection<Point> = {
      type: "FeatureCollection",
      features: pins.map((p) => ({ type: "Feature", geometry: { type: "Point", coordinates: [p.lon, p.lat] }, properties: { n: p.n } })),
    }
    const path: FeatureCollection<LineString> = {
      type: "FeatureCollection",
      features: pins.length > 1 ? [{ type: "Feature", geometry: { type: "LineString", coordinates: pins.map((p) => [p.lon, p.lat]) }, properties: {} }] : [],
    }
    return { dots, pins: pinFc, path }
  }, [d.places, pins])
  const mapHref = `/cases/${encodeURIComponent(caseId)}/map?${new URLSearchParams({ phones: phones.join(","), ...(day ? { from: day, to: day } : {}) })}`
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-bold">Where the phone was</h2>
        <Link to={mapHref} className="text-xs underline underline-offset-2">Open on the case map</Link>
      </div>
      {!pins.length ? (
        <p className="text-sm text-muted-foreground">No record of the kinds ticked holds a position on this day. Places named only by a WiFi network or a mobile mast have none of their own.</p>
      ) : (
        <>
          <Suspense fallback={<p role="status" className="text-sm">Loading the map</p>}>
            <PlacesMap layers={layers} height={280} />
          </Suspense>
          <ol aria-label="The day's places in time order" className="max-h-[220px] list-decimal overflow-y-auto pl-5 text-[13px] leading-relaxed">
            {pins.map((p) => <li key={p.key}>{p.time}, {p.words}</li>)}
          </ol>
          <p className="text-xs text-muted-foreground">{pins.length > 1 ? "The dashed line joins the places in time order. The phone did not record the route between them." : "One place on this day."}</p>
        </>
      )}
    </div>
  )
}

function ChosenBar({ caseId, chosen, items, adding, onAdd, onClear }: {
  caseId: string
  chosen: string[]
  items: Map<string, ChronoItem>
  adding: boolean
  onAdd: () => void
  onClear: () => void
}) {
  const targets = useCollectTargets(caseId)
  const picked = chosen.map((u) => items.get(u)).filter((i): i is ChronoItem => !!i)
  const words = picked.slice(0, 3).map((i) => `${i.time.row} ${KIND_SHORT[i.kind].toLowerCase()}`).join(", ") + (picked.length > 3 ? `, and ${picked.length - 3} more` : "")
  const links: CollectLink[] = picked.map((i) => ({
    target_type: "phone_record", target_id: i.record_uid, label: `${i.time.full}: ${(i.what_words ?? i.what).slice(0, 80)}`,
    source_anchor: { extraction_id: i.phone.extraction_id, origin: "phone_day" },
  }))
  return (
    <div className="sticky bottom-0 z-10 flex flex-wrap items-center gap-2.5 border-t border-sky-500/40 bg-background px-4 py-3 sm:px-7" role="region" aria-label="Ticked records">
      <span className="text-sm font-semibold">{chosen.length} ticked</span>
      <span className="min-w-0 truncate text-sm text-muted-foreground">{words}</span>
      <span className="flex-1" />
      <Button disabled={adding} onClick={onAdd}>
        Add {chosen.length} to the case timeline
      </Button>
      <AddToMenu
        caseId={caseId}
        links={links}
        noun="records"
        targets={targets.data ?? []}
        client={liveCollectClient}
        origin="Added from Day by day"
        kinds={["finding"]}
        label="Add to a finding"
        keys={false}
        corroborate={false}
        buttonClassName="h-9 border border-input bg-background text-foreground shadow-none hover:bg-muted"
      />
      <Button variant="outline" onClick={onClear}>
        Clear
      </Button>
      {adding && <span role="status" className="text-sm">Adding</span>}
    </div>
  )
}

export default PhoneDayPage
