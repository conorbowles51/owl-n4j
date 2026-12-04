import { useMutation, useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { openCorroborate } from "@/features/leads/open"
import { dayOf, formatDayLong, formatRowTime } from "@/lib/evidence-time"
import { failureText, saveView } from "../api"
import { addedWords, addToCaseTimeline, chronoError } from "../chronology/chrono-api"
import { PhonePageHeader, PhoneTag, useCasePhoneTags, useViewZone } from "../common"
import { phoneMark } from "../lib/phone-palette"
import { NextSteps } from "../person/parts"
import { phoneFill, usePhoneIndex } from "../person/screen-lib"
import { momentPickerQuery, momentQuery, type Moment, type MomentRecord, type NextStep, type StripState } from "../person/person-api"
import { EITHER_CHOICES, instantOf, momentAddress, readAddress, recordWhat, timelineRecords, timeOf, windowOf, type MomentAddress } from "./moment-logic"

const STRIP_CLASS: Record<StripState, string> = {
  together: "bg-emerald-700 dark:bg-emerald-600",
  maybe: "bg-emerald-700/40 dark:bg-emerald-600/40",
  apart: "bg-slate-500 dark:bg-slate-400",
  unknown: "bg-muted",
}
const HATCH = { backgroundImage: "repeating-linear-gradient(135deg, hsl(var(--muted-foreground) / 0.35) 0 2px, transparent 2px 7px)" }
const n = (x: number) => x.toLocaleString("en-US")

/**
 * Around a moment, every phone (pd-multi, design Moment): its own picker (day, time, how long either side, phones)
 * and where it was opened from; which phones cover the time and why the others do not; a lane per phone with the
 * moment marked; every record in time order; where each phone was, from its own records; and the whole moment added
 * to the case timeline in one click. Opened on its own, it starts inside the time the most phones cover.
 */
export function MomentPage() {
  const { id: caseId = "" } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const { zone, loaded: zoneLoaded } = useViewZone(caseId)
  const tags = useCasePhoneTags(caseId)
  const caseQ = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQ.data)
  const addr = readAddress(params)
  const bad = !!(params.get("at") || params.get("from")) && !addr.at
  const picker = useQuery({ ...momentPickerQuery(caseId), enabled: !!caseId })
  // opened on its own: start on the picker's suggestion, inside the time the most phones cover
  useEffect(() => {
    if (!addr.at && !bad && picker.data?.suggest) navigate(momentAddress(caseId, { ...addr, at: picker.data.suggest }), { replace: true })
  }, [addr.at, bad, picker.data?.suggest]) // eslint-disable-line react-hooks/exhaustive-deps -- the address is read each render
  const win = addr.at && zoneLoaded ? windowOf(addr.at, addr.either, zone) : null
  const q = useQuery({ ...momentQuery(caseId, win?.from ?? "", win?.to ?? "", addr.phones, { at: addr.at, fromRecord: addr.fromRecord }), enabled: !!caseId && !!win, retry: false })
  const go = (a: MomentAddress) => navigate(momentAddress(caseId, a))
  const d = q.data

  const header = <PhonePageHeader caseId={caseId} page="Around a moment" />
  const pickerRow = (
    <Picker key={`${addr.at}|${addr.either}|${addr.phones.join(",")}|${zone}`} addr={addr} zone={zone} d={d}
      phones={tags.active.map((t) => ({ id: t.id, tag: t.tag }))} onGo={go} canEdit={canEdit} caseId={caseId}
      savePath={`${location.pathname}${location.search}`} />
  )
  if (bad)
    return (
      <div className="flex min-h-full flex-col">
        {header}
        {pickerRow}
        <p role="alert" className="px-4 py-4 text-sm sm:px-7">The moment in this address is not a date and time. Choose a day and time above.</p>
      </div>
    )
  return (
    <div className="flex min-h-full flex-col">
      {header}
      {pickerRow}
      {!addr.at && picker.isPending && <p role="status" className="px-4 py-4 text-sm sm:px-7">Finding a time the phones cover</p>}
      {!addr.at && picker.isError && <p role="alert" className="px-4 py-4 text-sm sm:px-7">{failureText(picker.error, "The phones' dates could not be read.")} Choose a day and time above.</p>}
      {!addr.at && picker.data && !picker.data.suggest && <p className="px-4 py-4 text-sm sm:px-7">No phone in this case holds dated records yet, so there is no moment to show. Add a phone report, or wait for one being read.</p>}
      {win && q.isLoading && <p role="status" className="px-4 py-4 text-sm sm:px-7">Reading every phone around this moment</p>}
      {win && q.isError && <p role="alert" className="px-4 py-4 text-sm sm:px-7">{failureText(q.error, "This window could not be read.")} Reload the page, or choose a shorter time either side.</p>}
      {d && d.outside && (
        <div className="flex flex-col gap-2 px-4 py-4 text-sm sm:px-7" data-testid="moment-outside">
          <p role="alert">No phone in this case holds records in this window, so it shows nothing. {d.coverage?.line}</p>
          {!!d.coverage?.phones.length && (
            <ul className="flex flex-wrap gap-x-4 gap-y-0.5 text-[13px] text-muted-foreground" aria-label="Each phone's time">
              {d.coverage.phones.map((p) => <li key={p.extraction_id}><span className="font-medium text-foreground">{p.tag}</span> {p.words}</li>)}
            </ul>
          )}
          {d.suggest && <Button size="sm" className="self-start" onClick={() => go({ ...addr, at: d.suggest!, fromRecord: null })}>Go to {formatDayLong(dayOf(d.suggest, zone)!)}, {formatRowTime(d.suggest, zone)}, inside the phones' time</Button>}
        </div>
      )}
      {d && !d.outside && <Body d={d} caseId={caseId} zone={zone} addr={addr} tags={tags} />}
    </div>
  )
}

function Picker({ addr, zone, d, phones, onGo, canEdit, caseId, savePath }: {
  addr: MomentAddress
  zone: string
  d: Moment | undefined
  phones: { id: string; tag: string }[]
  onGo: (a: MomentAddress) => void
  canEdit: boolean
  caseId: string
  savePath: string
}) {
  const [day, setDay] = useState(addr.at ? dayOf(addr.at, zone) ?? "" : "")
  const [time, setTime] = useState(addr.at ? timeOf(addr.at, zone) : "")
  const apply = (next: Partial<MomentAddress>, dayV = day, timeV = time) => {
    const at = instantOf(dayV, timeV, zone)
    if (at) onGo({ ...addr, ...next, at, fromRecord: next.fromRecord !== undefined ? next.fromRecord : at === addr.at ? addr.fromRecord : null })
  }
  const records = d && !d.outside ? timelineRecords(d.records) : []
  const add = useMutation({ mutationFn: () => addToCaseTimeline(caseId, records) })
  const save = useMutation({
    mutationFn: (m: Moment) => saveView({ case_id: caseId, phones: m.phones.map((p) => p.extraction_id), from_instant: m.from, to_instant: m.to },
      savePath, `Key moment: ${formatDayLong(dayOf(m.at ?? m.from, zone)!)}, ${formatRowTime(m.from, zone)} to ${formatRowTime(m.to, zone)}, on ${m.phones.map((p) => p.tag ?? p.label).join(", ")}`),
  })
  const phoneValue = addr.phones.length ? addr.phones.join(",") : ""
  const options = [{ value: "", label: "every phone that covers it" }]
  if (addr.phones.length > 1) options.push({ value: phoneValue, label: `${addr.phones.map((id) => phones.find((p) => p.id === id)?.tag ?? "a phone").join(" and ")} only` })
  for (const p of phones) options.push({ value: p.id, label: `${p.tag} only` })
  const seen = new Set<string>()
  const unique = options.filter((o) => (seen.has(o.value) ? false : (seen.add(o.value), true)))
  const cov = d?.coverage
  const missing = cov?.phones.filter((p) => !p.covers) ?? []
  return (
    <header className="flex flex-col gap-2 border-b px-4 py-3 sm:px-7" data-testid="moment-picker">
      <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); apply({}) }}>
        <span className="font-semibold">Around</span>
        <label htmlFor="moment-day" className="sr-only">Day</label>
        <input id="moment-day" type="date" value={day} onChange={(e) => setDay(e.target.value)} onBlur={() => apply({})} className="h-9 rounded-md border bg-background px-2" />
        <label htmlFor="moment-time" className="sr-only">Time</label>
        <input id="moment-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} onBlur={() => apply({})} className="h-9 rounded-md border bg-background px-2" />
        <label htmlFor="moment-either" className="sr-only">How long either side</label>
        <select id="moment-either" value={addr.either} onChange={(e) => apply({ either: e.target.value })} className="h-9 rounded-md border bg-background px-2">
          {!EITHER_CHOICES.some((c) => c.value === addr.either) && <option value={addr.either}>{addr.either} minutes either side</option>}
          {EITHER_CHOICES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </select>
        <span>on</span>
        <label htmlFor="moment-phones" className="sr-only">Phones</label>
        <select id="moment-phones" value={phoneValue} onChange={(e) => apply({ phones: e.target.value ? e.target.value.split(",") : [] })} className="h-9 max-w-[16rem] rounded-md border bg-background px-2">
          {unique.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        <Button type="submit" size="sm" variant="outline" className="h-9">Show</Button>
        <span className="flex-1" />
        {d && !d.outside && (
          <>
            <Button size="sm" variant="ghost" className="h-9" onClick={() => save.mutate(d)} disabled={save.isPending || save.isSuccess}>{save.isSuccess ? "Saved as a key moment" : "Save as a key moment"}</Button>
            <Button size="sm" className="h-9" onClick={() => add.mutate()} disabled={!records.length || add.isPending || add.isSuccess}
              disabledReason={!records.length ? "Nothing in this window to add." : undefined}
              title={canEdit ? `Adds the ${n(records.length)} messages, calls and places in this window to the case timeline, each linked to its record.` : "Adding to the case timeline needs edit access to the case."}>
              {add.isSuccess ? "Added to the case timeline" : `Add this moment to the case timeline (${n(records.length)} ${records.length === 1 ? "record" : "records"})`}
            </Button>
          </>
        )}
      </form>
      {(d?.opened_from || (cov && !d?.outside)) && (
        <p className="text-[13px] text-muted-foreground" data-testid="moment-coverage">
          {d?.opened_from && <span className="text-foreground">{d.opened_from.words} </span>}
          {cov && !d?.outside && <>{cov.line}{missing.length > 0 && <> <span className="sr-only">Why: </span>{missing.map((p) => <span key={p.extraction_id} title={p.words} className="ml-1 rounded border px-1 text-xs">{p.tag}: {p.words}</span>)}</>}</>}
        </p>
      )}
      {add.isSuccess && <p role="status" className="text-[13px]">{addedWords(add.data)}</p>}
      {add.isError && <p role="alert" className="text-[13px]">{chronoError(add.error, "The moment could not be added. You need edit access to the case.")}</p>}
      {save.isSuccess && <p role="status" className="text-[13px]">Saved to the case's Workspace as a note; opening it brings back this window on these phones.</p>}
      {save.isError && <p role="alert" className="text-[13px]">{failureText(save.error, "This moment could not be saved. You need edit access to the case.")}</p>}
    </header>
  )
}

function Body({ d, caseId, zone, addr, tags }: { d: Moment; caseId: string; zone: string; addr: MomentAddress; tags: ReturnType<typeof useCasePhoneTags> }) {
  const indexOf = usePhoneIndex(caseId)
  const a = Date.parse(d.from)
  const b = Date.parse(d.to)
  const len = b - a
  const at = d.at ?? new Date((a + b) / 2).toISOString()
  const pct = (iso: string) => `${Math.min(100, Math.max(0, ((Date.parse(iso) - a) / len) * 100)).toFixed(2)}%`
  const tagOf = (id: string) => d.phones.find((p) => p.extraction_id === id)?.tag ?? tags.byId.get(id)?.tag ?? "A phone"
  // a pair is drawn only when its strip says something: with nine phones, 36 strips of "not known" would push the
  // records far down the page
  const shownPairs = d.pairs.filter((pr) => pr.strip.some((x) => x.state !== "unknown"))
  const quietPairs = d.pairs.length - shownPairs.length
  const ticks = Array.from({ length: 5 }, (_, i) => new Date(a + (len * i) / 4).toISOString())
  const act = (s: NextStep): { to?: string; onClick?: () => void } => {
    if (s.code === "wider" && s.from && s.to) return { to: momentAddress(caseId, { ...addr, either: "day" }) }
    if (s.code === "search_gap" && s.from && s.to) return { to: `/cases/${encodeURIComponent(caseId)}/phone-analyses/incident-window?${new URLSearchParams({ start: s.from, end: s.to })}` }
    if (s.code === "open_deleted" && s.record_uid) return { to: `/cases/${encodeURIComponent(caseId)}/records/${encodeURIComponent(s.record_uid)}` }
    if (s.code === "corroborate" && s.phones) {
      const both = s.phones
      return { onClick: () => openCorroborate({ caseId, screen: "Around a moment", kind: "together", label: both.map(tagOf).join(" and "), members: both.map((id) => ({ type: "phone", id })) }) }
    }
    if (s.code === "compare") return { onClick: () => document.getElementById("moment-records")?.scrollIntoView({ block: "start" }) }
    return {}
  }
  const shown = d.records.filter((r) => r.kind !== "not_recording").length
  const holding = new Set(d.records.filter((r) => r.kind !== "not_recording").flatMap((r) => r.on)).size
  return (
    <>
      <section aria-label={`Each phone from ${formatRowTime(d.from, zone)} to ${formatRowTime(d.to, zone)}`} className="overflow-x-auto border-b px-4 py-3 sm:px-7">
        <div className="sm:min-w-[640px]">
          <div className="relative h-4 text-xs text-muted-foreground sm:ml-[180px]" aria-hidden>
            {ticks.map((t, i) => <span key={t} className="absolute -translate-x-1/2 whitespace-nowrap first:translate-x-0 last:-translate-x-full" style={{ left: `${i * 25}%` }}>{formatRowTime(t, zone)}</span>)}
          </div>
          {d.phones.map((p) => {
            const t = tags.byId.get(p.extraction_id)
            return (
              <div key={p.extraction_id} className="mt-1.5 flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
                <div className="shrink-0 truncate text-[13px] sm:w-[168px]">{t ? <PhoneTag phone={t} className="text-[13px]" /> : p.label}</div>
                <div className="relative h-8 w-full rounded-md border bg-card sm:flex-1" role="img"
                  aria-label={`${p.tag ?? p.label}: ${n(p.counts.messages)} messages, ${n(p.counts.calls)} calls, ${n(p.counts.places)} places, ${n(p.counts.use)} uses of the phone${p.not_recording.length ? `; not recording ${p.not_recording.map((g) => `${formatRowTime(g.start, zone)} to ${formatRowTime(g.end, zone)}`).join(", ")}` : ""}`}>
                  {p.not_recording.map((g) => (
                    <span key={g.start} className="absolute inset-y-0 rounded" style={{ left: pct(g.start), width: `calc(${pct(g.end)} - ${pct(g.start)})`, ...HATCH }} title={`Not recording ${formatRowTime(g.start, zone)} to ${formatRowTime(g.end, zone)}`} />
                  ))}
                  <span aria-hidden className="absolute inset-y-0 w-0.5 bg-primary" style={{ left: pct(at) }} data-testid="moment-line" />
                  {p.marks.map((m, i) => <Mark key={`${m.kind}:${m.at}:${i}`} kind={m.kind} left={pct(m.at)} index={indexOf(p.extraction_id)} title={`${m.kind === "use" ? "Phone in use" : m.kind === "place" ? "Place" : m.kind === "call" ? "Call" : "Message"} at ${formatRowTime(m.at, zone)}`} />)}
                </div>
              </div>
            )
          })}
          {shownPairs.map((pr) => (
            <div key={pr.phones.join(",")} className="mt-1.5 flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
              <div className="shrink-0 text-xs text-muted-foreground sm:w-[168px]">{tagOf(pr.phones[0])} and {tagOf(pr.phones[1])}</div>
              <div className="grid h-2.5 w-full gap-0.5 sm:flex-1" style={{ gridTemplateColumns: `repeat(${pr.strip.length}, 1fr)` }} role="img" aria-label={pr.words}>
                {pr.strip.map((s, i) => <span key={`${s.start}-${i}`} className={`block rounded-sm ${STRIP_CLASS[s.state]}`} title={`${formatRowTime(s.start, zone)} to ${formatRowTime(s.end, zone)}: ${d.strip_words[s.state]}`} />)}
              </div>
            </div>
          ))}
          <p className="mt-2 text-xs text-muted-foreground sm:ml-[180px]">
            Dots are messages and calls, diamonds are places, ticks below are the phone in use, hatching is time a phone was not recording. The line is {formatRowTime(at, zone)}.{shownPairs.length > 0 && ` The thin strips say whether two phones were together: ${d.strip_words.together.toLowerCase()} is green.`}{quietPairs > 0 && ` ${quietPairs === 1 ? "One other pair of phones has" : `${n(quietPairs)} other pairs of phones have`} no places close enough in time to say whether they were together, so ${quietPairs === 1 ? "it is" : "they are"} not drawn.`}
          </p>
        </div>
      </section>

      <div className="flex flex-wrap">
        <section id="moment-records" aria-label="Everything in this window, in time order" className="min-w-0 flex-[999_1_520px]">
          <p className="border-b px-4 py-2.5 text-[13px] sm:px-6">
            <span className="font-semibold">{n(shown)} {shown === 1 ? "record" : "records"}</span> on {n(holding)} {holding === 1 ? "phone" : "phones"} between {formatRowTime(d.from, zone)} and {formatRowTime(d.to, zone)}{dayOf(d.from, zone) !== dayOf(d.to, zone) ? ` (${formatDayLong(dayOf(d.from, zone)!)} to ${formatDayLong(dayOf(d.to, zone)!)})` : `, ${formatDayLong(dayOf(d.from, zone)!)}`}. A message on two phones is shown once.
          </p>
          {shown === 0 && <p className="px-4 py-4 text-sm sm:px-6">No phone in scope holds a message, call or place in this window. Choose more time either side, or another moment.</p>}
          <ol>
            {d.records.map((r, i) => <RecordRow key={`${r.kind}:${r.at}:${i}`} r={r} caseId={caseId} zone={zone} tags={tags} tagOf={tagOf} chosen={!!addr.fromRecord && r.record_uids.includes(addr.fromRecord)} />)}
          </ol>
        </section>
        <aside aria-label={`Where each phone was at ${formatRowTime(at, zone)}`} className="flex flex-[1_1_320px] flex-col gap-3 border-l p-5">
          <h2 className="text-sm font-semibold">Where each phone was at {formatRowTime(at, zone)}</h2>
          <table className="text-[13px]">
            <caption className="sr-only">Last known place of each phone at {formatRowTime(at, zone)}</caption>
            <tbody>
              {(d.where ?? []).map((w) => {
                const t = tags.byId.get(w.extraction_id)
                return (
                  <tr key={w.extraction_id} className="border-t align-top">
                    <th scope="row" className="py-1.5 pr-3 text-left font-normal">{t ? <PhoneTag phone={t} tagOnly /> : w.tag}</th>
                    <td className="py-1.5">{w.words}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="text-xs text-muted-foreground">Each place is the phone's own record, with its time. Where a phone recorded nothing, it says so.</p>
          <Link className="self-start text-sm underline underline-offset-2" to={`/cases/${encodeURIComponent(caseId)}/map`}>Show them on the map</Link>
        </aside>
      </div>

      <div className="border-t px-4 py-4 sm:px-7">
        <NextSteps steps={d.next_steps} intro="Most useful first, from the gaps and overlaps in this window." act={act} />
      </div>
    </>
  )
}

function RecordRow({ r, caseId, zone, tags, tagOf, chosen }: { r: MomentRecord; caseId: string; zone: string; tags: ReturnType<typeof useCasePhoneTags>; tagOf: (id: string) => string; chosen: boolean }) {
  const inner = (
    <>
      <span className="w-[68px] shrink-0 text-xs text-muted-foreground">{formatRowTime(r.at, zone)}</span>
      <span className="flex w-[92px] shrink-0 flex-wrap gap-1">
        {r.on.map((id) => { const t = tags.byId.get(id); return t ? <PhoneTag key={id} phone={t} tagOnly className="text-xs" /> : <span key={id} className="text-xs">{tagOf(id)}</span> })}
      </span>
      <span className="min-w-0 flex-1 text-[13px]">
        <span className="block text-xs text-muted-foreground">{recordWhat(r)}</span>
        <span className="break-words">{r.text}</span>
        {r.deleted_on.length > 0 && <span className="ml-1 rounded border border-status-warning/60 px-1 text-xs">Deleted on {r.deleted_on.map(tagOf).join(" and ")}{r.on.length > r.deleted_on.length ? `, kept on ${r.on.filter((e) => !r.deleted_on.includes(e)).map(tagOf).join(" and ")}` : ""}</span>}
      </span>
    </>
  )
  const cls = `flex gap-3 border-b px-4 py-2 sm:px-6 ${chosen ? "bg-accent shadow-[inset_3px_0_0_hsl(var(--primary))]" : ""}`
  return (
    <li data-chosen={chosen || undefined}>
      {r.record_uids[0] ? (
        <Link to={`/cases/${encodeURIComponent(caseId)}/records/${encodeURIComponent(r.record_uids[0])}`} className={`${cls} hover:bg-accent/50`}>{inner}</Link>
      ) : (
        <div className={`${cls} italic text-muted-foreground`}>{r.kind === "not_recording" && <span aria-hidden className="w-3 shrink-0 self-stretch rounded" style={HATCH} />}{inner}</div>
      )}
    </li>
  )
}

function Mark({ kind, left, index, title }: { kind: string; left: string; index: number; title: string }) {
  if (kind === "message") return <span title={title} {...phoneFill(index, "absolute top-[11px] -ml-[5px] size-2.5 rounded-full", { left })} />
  if (kind === "call") return <span title={title} {...phoneFill(index, "absolute top-[12px] h-1.5 w-[18px] rounded", { left })} />
  if (kind === "place") {
    const m = phoneMark(index)
    return <span title={title} className="absolute top-1 -ml-1 size-[7px] rotate-45 border-2 border-[var(--phone-light)] dark:border-[var(--phone-dark)]" style={{ left, ["--phone-light" as string]: m.light, ["--phone-dark" as string]: m.dark }} />
  }
  return <span title={title} className="absolute bottom-0 h-2 w-0.5 bg-muted-foreground" style={{ left }} />
}
