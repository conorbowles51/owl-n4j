import { lazy, Suspense, useState, type ComponentType, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useLocation, useNavigate } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { formatDate, formatDateSpan, formatDayLong, formatWhen, parseReportStamp } from "@/lib/evidence-time"
import { failureText } from "../api"
import { extractedWords } from "./extracted-words"
import { PhoneTag } from "../common/PhoneTag"
import { ReadByLoupe } from "../common/ReadByLoupe"
import { StatusPill } from "../common/StatusPill"
import { readStatusOf } from "../common/read-status"
import { useCasePhoneTags } from "../common/use-phone-tags"
import { useViewZone } from "../common/use-view-zone"
import { phoneFactsQuery, type FactsTile, type PhoneFactsOwner } from "../common/facts"
import { mentionsAPI, type MentionList } from "../mentions/api"
import { folderWords, getOverview, readWords, renamePhone, setPhoneOwner, zoneWaitWords, type Overview } from "./overview-api"
import { nextSteps } from "./next-steps"
import { bothReadings, CLUES_SHOWN, dayWords, rankClues } from "./page-words"
import { cn } from "@/lib/cn"

/**
 * A phone's own page (pd-phone; headless/phones-design/designs/Phone.dc.html). Left: what the phone holds, week by
 * week, and who it is in touch with most. Right: whose phone it is with each clue's source, whether it is complete,
 * the extraction, and whether people, places and money in its messages were read. Below: three ranked next steps.
 * Every number comes from the phone's facts (pd-facts) and opens the records it counts.
 */

const n = (x: number) => x.toLocaleString("en-US")

/** pd-trust's "Is it complete?" page, linked once it is in this build (agreed by tell.sh, 3 Dec). */
const HAS_COMPLETE_PAGE = Object.keys(import.meta.glob("/src/features/phones/check/CompletePage.tsx")).length > 0
type CheckPart = ComponentType<{ caseId: string; extraction: string }>
const CHECK = import.meta.glob<Record<string, CheckPart>>("/src/features/phones/check/PhoneCheck.tsx")
const checkLoader = Object.values(CHECK)[0]
const CellebriteTable = checkLoader ? lazy(() => checkLoader().then((m) => ({ default: m.CellebriteTable }))) : null

function Card({ label, children, className, id }: { label: string; children: ReactNode; className?: string; id?: string }) {
  return (
    <section id={id} aria-label={label} className={cn("min-w-0 rounded-xl border bg-card p-4 text-sm", className)}>
      {children}
    </section>
  )
}

function CardLabel({ children }: { children: ReactNode }) {
  return <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{children}</h2>
}

function Waiting({ q, what }: { q: { isPending: boolean; isError: boolean; error: unknown }; what: string }) {
  if (q.isPending) return <p role="status" className="text-muted-foreground">Reading {what}. A large phone takes up to a minute the first time it is opened.</p>
  if (q.isError) return <p role="alert">{failureText(q.error, `The ${what} could not be read. Reload the page to try again.`)}</p>
  return null
}

function RenameInPlace({ caseId, extraction, label, canEdit }: { caseId: string; extraction: string; label: string; canEdit: boolean }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(label)
  const save = useMutation({
    mutationFn: () => renamePhone(caseId, extraction, name.trim()),
    onSuccess: () => {
      setEditing(false)
      void qc.invalidateQueries({ queryKey: ["phone-overview", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-profile", caseId] })
      void qc.invalidateQueries({ queryKey: ["phones", caseId] })
    },
  })
  if (!editing)
    return (
      <>
        <h1 className="min-w-0 text-2xl font-bold tracking-tight [overflow-wrap:anywhere]">{label}</h1>
        <Button size="sm" variant="outline" onClick={() => { setName(label); setEditing(true) }} disabled={!canEdit}
          disabledReason="A case member who can edit can rename a phone.">Rename</Button>
      </>
    )
  return (
    <form aria-label="Rename this phone" className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => { e.preventDefault(); if (name.trim() === label) setEditing(false); else if (name.trim()) save.mutate() }}>
      <label htmlFor="phone-name" className="sr-only">Phone name</label>
      <input id="phone-name" autoFocus maxLength={40} value={name} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape") setEditing(false) }}
        className="min-w-[16rem] rounded border bg-background px-2 py-1 text-lg font-semibold" />
      <Button type="submit" size="sm" disabled={!name.trim() || save.isPending}>Save name</Button>
      <Button type="button" size="sm" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
      {save.isPending && <span role="status" className="text-xs">Saving</span>}
      {save.isError && <p role="alert" className="w-full text-xs">{failureText(save.error, "The name could not be saved. Try again.")}</p>}
      <p className="w-full text-xs text-muted-foreground">Every screen, conversation and export uses the new name. Up to 40 characters.</p>
    </form>
  )
}

function SearchThisPhone({ caseId, extraction }: { caseId: string; extraction: string }) {
  const navigate = useNavigate()
  const [q, setQ] = useState("")
  return (
    <form role="search" aria-label="Search this phone" className="flex h-10 w-full max-w-[340px] items-center gap-2 rounded-lg border bg-card px-3"
      onSubmit={(e) => {
        e.preventDefault()
        if (q.trim()) navigate(`/cases/${encodeURIComponent(caseId)}/phones/search?q=${encodeURIComponent(q.trim())}&phones=${encodeURIComponent(extraction)}`)
      }}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className="shrink-0 text-muted-foreground"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
      <label htmlFor="search-this-phone" className="sr-only">Search this phone</label>
      <input id="search-this-phone" type="search" placeholder="Search this phone" value={q} onChange={(e) => setQ(e.target.value)}
        className="min-w-0 flex-1 bg-transparent text-sm outline-none" />
    </form>
  )
}

// ---- left column ------------------------------------------------------------------------------------------------

function Tile({ t: tile }: { t: FactsTile }) {
  // a tile of separate lists has no list of its own; with one part, its count is that part's list
  const t = !tile.link && tile.parts.length === 1 ? { ...tile, link: tile.parts[0].link } : tile
  const count = <span className="font-mono text-xl font-semibold tabular-nums">{n(t.count)}</span>
  return (
    <div className="min-w-0 rounded-lg border bg-background px-3.5 py-3" data-testid={`tile-${t.key}`}>
      <div className="flex items-baseline justify-between gap-2">
        {t.link && t.count > 0 ? (
          <Link to={t.link} className="flex w-full items-baseline justify-between gap-2 hover:underline" aria-label={`${t.label}: ${n(t.count)}`}>
            <span className="text-[13px]">{t.label}</span>{count}
          </Link>
        ) : (
          <><span className="text-[13px]">{t.label}</span>{count}</>
        )}
      </div>
      {t.parts.length > 0 && (
        <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
          {t.parts.map((p, i) => (
            <span key={p.key}>
              {i > 0 && " · "}
              {p.link && p.count > 0 ? (
                <Link to={p.link} className="underline-offset-2 hover:underline" aria-label={`${t.label}, ${p.label}: ${n(p.count)}`}>{p.label} {n(p.count)}</Link>
              ) : `${p.label} ${n(p.count)}`}
            </span>
          ))}
        </p>
      )}
      {t.overlap_words && <p className="mt-1 text-xs text-muted-foreground">{t.overlap_words}</p>}
      {t.count === 0 && t.parts.length === 0 && <p className="mt-1.5 text-xs text-muted-foreground">None in the report</p>}
    </div>
  )
}

function HoldsCard({ caseId, extraction }: { caseId: string; extraction: string }) {
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "counts"), enabled: !!caseId && !!extraction })
  return (
    <Card label="What it holds">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="text-base font-bold">What it holds</h2>
        <span className="text-xs text-muted-foreground">Every number opens its records.</span>
      </div>
      <Waiting q={q} what="what this phone holds" />
      {q.data?.partial_words && <p className="mb-2 text-xs">{q.data.partial_words}</p>}
      {q.data && (
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {q.data.tiles.map((t) => <Tile key={t.key} t={t} />)}
        </div>
      )}
    </Card>
  )
}

function WeeksCard({ caseId, extraction }: { caseId: string; extraction: string }) {
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "shape"), enabled: !!caseId && !!extraction })
  const s = q.data
  const weeks = s?.weeks ?? []
  const top = Math.max(1, ...weeks.map((w) => w.count))
  const busiest = s?.busiest_days?.[0]
  const gap = [...(s?.gaps ?? [])].sort((a, b) => b.days - a.days)[0]
  return (
    <Card label="Week by week">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="text-base font-bold">Week by week</h2>
        <span className="text-xs text-muted-foreground">Messages, calls and places together. Click a week to open its days.</span>
      </div>
      <Waiting q={q} what="the weeks" />
      {s && weeks.length === 0 && <p className="mt-2">No dated messages, calls or places on this phone.</p>}
      {weeks.length > 0 && (
        <>
          <div className="mt-3.5 flex h-16 items-end gap-[3px]" role="list" aria-label={`Records per week, ${formatDateSpan(s?.first_day, s?.last_day)}`}>
            {weeks.map((w) => {
              const h = w.count === 0 ? 2 : Math.max(4, Math.round((w.count / top) * 60))
              const bar = cn("block w-full rounded-sm", w.count === 0 ? "bg-muted" : busiest && busiest.day >= w.week && busiest.day <= w.last_day ? "bg-status-info" : "bg-status-info/50")
              return (
                <span key={w.week} role="listitem" className="flex h-full min-w-0 flex-1 items-end">
                  {w.link && w.count > 0 ? (
                    <Link to={w.link} className="flex h-full w-full items-end hover:opacity-80" aria-label={`Week of ${formatDate(w.week)}: ${n(w.count)} records`} title={`Week of ${formatDate(w.week)}: ${n(w.count)} records`}>
                      <span className={bar} style={{ height: h }} />
                    </Link>
                  ) : (
                    <span className={bar} style={{ height: h }} title={`Week of ${formatDate(w.week)}: nothing recorded`} />
                  )}
                </span>
              )
            })}
          </div>
          <div className="mt-1.5 flex justify-between font-mono text-[11px] text-muted-foreground">
            <span>{formatDate(weeks[0].week)}</span><span>{formatDate(weeks[weeks.length - 1].last_day)}</span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2.5">
            {busiest?.link && (
              <Button asChild size="sm" variant="outline"><Link to={busiest.link}>Busiest day: {formatDayLong(busiest.day)}, {n(busiest.count)} records</Link></Button>
            )}
            {gap?.before?.link && (
              <Button asChild size="sm" variant="outline">
                <Link to={gap.before.link}>Nothing recorded {formatDateSpan(gap.first_day, gap.last_day)}: see the days around it</Link>
              </Button>
            )}
            {s && s.no_time > 0 && s.no_time_link && (
              <Link to={s.no_time_link} className="self-center text-xs underline underline-offset-2">{n(s.no_time)} {s.no_time === 1 ? "record has" : "records have"} no time</Link>
            )}
          </div>
        </>
      )}
    </Card>
  )
}

const initials = (name: string) => name.replace(/\(.*?\)/g, "").trim().split(/\s+/).filter((w) => /^[\p{L}]/u.test(w)).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?"

function PeopleCard({ caseId, extraction, zone }: { caseId: string; extraction: string; zone: string }) {
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "people"), enabled: !!caseId && !!extraction })
  const p = q.data
  return (
    <Card label="Who this phone is in touch with most">
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="text-base font-bold">Who this phone is in touch with most</h2>
        {p && p.total > 0 && <Link to={p.everyone_link} className="text-[13px] underline underline-offset-2">Everyone on this phone ({n(p.total)})</Link>}
      </div>
      <Waiting q={q} what="the people" />
      {p && p.items.length === 0 && <p className="mt-2">No one else takes part in this phone's messages or calls.</p>}
      <ul>
        {p?.items.slice(0, 5).map((x) => {
          const name = x.saved_as && x.text.startsWith(x.saved_as) && !x.person_linked ? x.saved_as : x.text
          return (
            <li key={x.identity_key} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t py-2.5">
              <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{initials(name)}</span>
              <span className="min-w-0 flex-[1_1_220px]">
                <Link to={x.link} className="font-semibold hover:underline">{name}</Link>
                {x.identifier && !name.includes(x.identifier) && <span className="ml-1.5 text-xs text-muted-foreground">{x.identifier}</span>}
                {x.saved_as && x.saved_as !== name && <span className="ml-1.5 text-xs text-muted-foreground">saved as “{x.saved_as}”</span>}
              </span>
              <span className="shrink-0 font-mono text-xs sm:w-[230px]">
                {x.messages > 0 ? <Link to={x.messages_link} className="hover:underline">{n(x.messages)} {x.messages === 1 ? "message" : "messages"}</Link> : "0 messages"}
                {" · "}
                {x.calls > 0 ? <Link to={x.calls_link} className="hover:underline">{n(x.calls)} {x.calls === 1 ? "call" : "calls"}</Link> : "0 calls"}
              </span>
              <span className="shrink-0 text-xs text-muted-foreground sm:w-[150px]">{x.last_instant ? `Last on ${formatDate(x.last_instant, zone)}` : "No date"}</span>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

// ---- right column -----------------------------------------------------------------------------------------------

function SetOwnerForm({ caseId, extraction, owner, onDone }: { caseId: string; extraction: string; owner: PhoneFactsOwner; onDone: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(owner.confirmed?.name ?? "")
  const [useNumber, setUseNumber] = useState(false)
  const [reason, setReason] = useState("")
  const num = owner.suggested_number
  const save = useMutation({
    mutationFn: () => setPhoneOwner(caseId, extraction, { name: name.trim() || undefined, identityKey: useNumber && num ? num.identity_key : undefined }, reason.trim()),
    onSuccess: () => {
      onDone()
      for (const key of ["phone-overview", "phone-facts", "phone-profile", "phones"]) void qc.invalidateQueries({ queryKey: [key, caseId] })
    },
  })
  const ready = (name.trim() || useNumber) && reason.trim()
  return (
    <form aria-label="Set the owner" className="mt-3 flex flex-col gap-2 rounded border bg-background p-3 text-sm"
      onSubmit={(e) => { e.preventDefault(); if (ready) save.mutate() }}>
      <label className="flex flex-col gap-0.5">
        <span className="font-medium">Owner's name</span>
        <input id="set-owner-number" className="rounded border bg-background px-2 py-1" maxLength={120} value={name} onChange={(e) => setName(e.target.value)}
          placeholder={owner.suggested ? `For example ${owner.suggested.name}` : "The person this phone belongs to"} />
      </label>
      {num && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={useNumber} onChange={(e) => setUseNumber(e.target.checked)} />
          <span>The owner's number is {num.text}</span>
        </label>
      )}
      <label className="flex flex-col gap-0.5">
        <span className="font-medium">How you know, in your own words</span>
        <textarea className="rounded border bg-background px-2 py-1" rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="For example: the account and the folder label both name this person" />
      </label>
      <span className="flex items-center gap-2">
        <Button type="submit" size="sm" disabled={!ready || save.isPending}
          disabledReason={!(name.trim() || useNumber) ? "Type the owner's name or tick the number." : !reason.trim() ? "Say how you know." : undefined}>Save owner</Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Cancel</Button>
        {save.isPending && <span role="status" className="text-xs">Saving</span>}
      </span>
      {save.isError && <p role="alert" className="text-xs">{failureText(save.error, "The owner could not be saved. Try again.")}</p>}
    </form>
  )
}

function WhoseCard({ caseId, extraction, canEdit, phoneLink, overview }: { caseId: string; extraction: string; canEdit: boolean; phoneLink: (id: string) => string; overview: Overview }) {
  const location = useLocation()
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "owner"), enabled: !!caseId && !!extraction })
  const [setting, setSetting] = useState(location.hash === "#set-owner")
  const [allClues, setAllClues] = useState(false)
  const o = q.data
  const clues = rankClues(o?.clues ?? [])
  const shown = allClues ? clues : clues.slice(0, CLUES_SHOWN)
  const suggestion = [o?.suggested?.name, o?.suggested_number?.text].filter(Boolean).join(" · ")
  return (
    <Card label="Whose phone" id="set-owner">
      <CardLabel>Whose phone</CardLabel>
      <Waiting q={q} what="the owner's clues" />
      {o && (o.confirmed ? (
        <>
          <p className="mt-1.5 text-lg font-bold">{[o.confirmed.name, o.confirmed.number].filter(Boolean).join(" · ") || "Owner set"}</p>
          <p className="mt-0.5 text-[13px] text-status-success">Confirmed by {o.confirmed.by ?? "a person"}{o.confirmed.on ? ` on ${dayWords(o.confirmed.on)}` : ""}{o.confirmed.reason ? `: “${o.confirmed.reason}”` : ""}</p>
          {suggestion && <p className="mt-1 text-xs text-muted-foreground">Loupe suggested {suggestion}.</p>}
        </>
      ) : suggestion ? (
        <>
          <p className="mt-1.5 flex flex-wrap items-center gap-2 text-lg font-bold">{suggestion} <ReadByLoupe reading={{ state: "not_confirmed" }} /></p>
          <p className="mt-0.5 text-xs text-muted-foreground">{o.suggested?.words ?? o.suggested_number?.words} Weigh the clues, then set the owner.</p>
        </>
      ) : (
        <p className="mt-1.5">No owner yet. Nothing on the phone names one: use the clues below to set it.</p>
      ))}
      {o && clues.length > 0 && (
        <ul className="mt-3 flex flex-col gap-2">
          {shown.map((c) => (
            <li key={`${c.kind}:${c.what}:${c.value}`} className="flex justify-between gap-2.5 border-t pt-2 text-[13px]">
              <span className="min-w-0 [overflow-wrap:anywhere]">{c.what}: {c.value}</span>
              {c.kind === "saved_elsewhere" && (c as { phone?: string }).phone ? (
                <Link to={phoneLink((c as { phone?: string }).phone!)} className="shrink-0 text-xs underline underline-offset-2" title={c.where}>{c.source}</Link>
              ) : (
                <span className="shrink-0 text-xs text-muted-foreground" title={c.where}>{c.source}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {o && clues.length > CLUES_SHOWN && (
        <button type="button" className="mt-2 text-xs underline underline-offset-2" aria-expanded={allClues} onClick={() => setAllClues((v) => !v)}>
          {allClues ? "Show the first 4 clues" : `Show all ${n(clues.length)} clues`}
        </button>
      )}
      {o && clues.length === 0 && <p className="mt-2 text-xs text-muted-foreground">The report names no account, device name or number for this phone.</p>}
      {(overview.clues.app_entries_total ?? 0) > 0 && (
        <details className="mt-2 text-xs text-muted-foreground" data-testid="clues-app-entries">
          <summary className="cursor-pointer">
            {n(overview.clues.app_entries_total ?? 0)} {overview.clues.app_entries_total === 1 ? "entry" : "entries"} the phone's apps saved for themselves (keys, tokens, Wi-Fi and device names). They rarely point to a person.
          </summary>
          <p className="mt-1 [overflow-wrap:anywhere]">
            {(overview.clues.app_entries ?? []).join(" · ")}
            {(overview.clues.app_entries_total ?? 0) > (overview.clues.app_entries ?? []).length ? ` · and ${n((overview.clues.app_entries_total ?? 0) - (overview.clues.app_entries ?? []).length)} more` : ""}
          </p>
        </details>
      )}
      {o && !setting && (
        <div><Button size="sm" variant="outline" className="mt-3" onClick={() => setSetting(true)} disabled={!canEdit}
          disabledReason="A case member who can edit can set the owner.">{o.confirmed ? "Change the owner" : "Set the owner"}</Button></div>
      )}
      {o && setting && <SetOwnerForm caseId={caseId} extraction={extraction} owner={o} onDone={() => setSetting(false)} />}
    </Card>
  )
}

function CompleteCard({ caseId, extraction, overview }: { caseId: string; extraction: string; overview: Overview }) {
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "completeness"), enabled: !!caseId && !!extraction })
  const [table, setTable] = useState(false)
  const c = q.data
  const status = readStatusOf(overview)
  const page = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}/complete`
  return (
    <Card label="Is it complete?" className={c ? (c.whole ? "border-status-success/50" : "border-status-warning/60") : undefined}>
      <CardLabel>Is it complete?</CardLabel>
      <div className="mt-1.5"><StatusPill status={status} /></div>
      {q.isPending && <p className="mt-1.5 text-muted-foreground">{readWords(overview)}</p>}
      {q.isError && <p role="alert" className="mt-1.5">{failureText(q.error, "The comparison with the report could not be read.")} {readWords(overview)}</p>}
      {c && <p className="mt-1.5 text-[13px] leading-relaxed">{c.line}</p>}
      {c?.stop && <p className="mt-1 text-[13px] leading-relaxed">{c.stop.words} {c.stop.missing_words}</p>}
      {HAS_COMPLETE_PAGE ? (
        <Button asChild size="sm" variant="outline" className="mt-2.5"><Link to={page}>Compare with Reader, side by side</Link></Button>
      ) : CellebriteTable ? (
        <>
          <Button size="sm" variant="outline" className="mt-2.5" aria-expanded={table} onClick={() => setTable((v) => !v)}>{table ? "Hide the comparison" : "Compare with Reader, side by side"}</Button>
          {table && <div className="mt-3 overflow-x-auto"><Suspense fallback={<p role="status">Loading the comparison</p>}><CellebriteTable caseId={caseId} extraction={extraction} /></Suspense></div>}
        </>
      ) : null}
    </Card>
  )
}

/** The extraction time in words; both readings when the report's date can be read either way round, with the
 * report's own text beside them, never the stamp alone. */
function extractedText(raw: string | null, zone: string): string | null {
  const both = bothReadings(raw)
  if (both) return `${both.map((iso) => formatWhen(iso, zone)).join(" or ")} (the report writes ${raw!.split(" ")[0]}, which can be read either way)`
  return extractedWords(raw, zone)
}

function ExtractionCard({ o, zone }: { o: Overview; zone: string }) {
  const d = o.device
  const rows: [string, string | null][] = [
    ["Device", [[d.make, d.model].filter(Boolean).join(" "), d.os].filter(Boolean).join(", ") || null],
    ["Extraction", d.extraction_types.join("; ") || null],
    ["Made with", d.tool.join("; ") || null],
    ["Extracted", extractedText(d.extraction_start, zone) ?? d.extraction_month],
    ["Report", d.report_file],
    ["Received as", d.received_as],
    ["Folder", folderWords(o)],
  ]
  return (
    <Card label="The extraction">
      <CardLabel>The extraction</CardLabel>
      <dl className="mt-2.5 grid grid-cols-[96px_minmax(0,1fr)] gap-x-2.5 gap-y-1.5 text-[13px]">
        {rows.filter(([, v]) => v).map(([k, v]) => (
          <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="[overflow-wrap:anywhere]">{v}</dd></div>
        ))}
      </dl>
    </Card>
  )
}

function money(usd: number) {
  return usd < 0.01 ? "under $0.01" : `$${usd.toFixed(2)}`
}

function duration(seconds: number) {
  if (seconds < 60) return "under a minute"
  const min = Math.round(seconds / 60)
  if (min < 120) return `${min} ${min === 1 ? "minute" : "minutes"}`
  return `${Math.round(min / 60)} hours`
}

/** Whether the phone's messages were read for people, places and money (pd-mentions' readings): when, by what, and
 * how many mentions; or that they were not, with how long a reading takes and what it costs, behind a button. */
export function MentionsCard({ caseId, extraction, canEdit, zone }: { caseId: string; extraction: string; canEdit: boolean; zone: string }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["phone-mentions", caseId, extraction, "phone-page"],
    queryFn: () => mentionsAPI.list(caseId, { phones: [extraction], limit: 1 }),
    enabled: !!caseId && !!extraction,
    refetchInterval: (query) => ((query.state.data as MentionList | undefined)?.phones.some((p) => p.model?.status === "running" || p.rules?.status === "running") ? 5000 : false),
  })
  const start = useMutation({
    mutationFn: () => mentionsAPI.start(caseId, extraction, "model"),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["phone-mentions", caseId] }),
  })
  const listed = q.data?.phones.find((x) => x.phone === extraction)
  const p = listed && listed.texts > 0 ? listed : undefined
  const page = `/cases/${encodeURIComponent(caseId)}/phones/mentions?phones=${encodeURIComponent(extraction)}`
  const run = p?.model?.status === "done" ? p.model : p?.rules?.status === "done" ? p.rules : null
  const by = run === p?.model ? "the model on this server" : "Loupe's word rules"
  const running = p?.model?.status === "running" ? p.model : p?.rules?.status === "running" ? p.rules : null
  const stopped = !run && !running ? (p?.model ?? p?.rules ?? null) : null
  const est = p?.model_estimate
  const cost = p && est ? `Reading its ${n(p.texts)} texts with the model takes ${est.seconds < 60 ? "under a minute" : `about ${duration(est.seconds)}`} and costs ${est.usd < 0.01 ? "under $0.01" : `about ${money(est.usd)}`} (${est.basis}).` : null
  return (
    <Card label="People, places and money in messages">
      <CardLabel>People, places and money in messages</CardLabel>
      {q.isPending && <p role="status" className="mt-2 text-muted-foreground">Checking whether this phone's messages were read</p>}
      {q.isError && <p role="alert" className="mt-2">{failureText(q.error, "Whether the messages were read could not be checked.")}</p>}
      {p && running && (
        <p className="mt-2 text-[13px]" role="status">Reading now: {n(running.texts_read)} of {n(running.texts_total)} texts, {n(running.mentions_found)} mentions so far.</p>
      )}
      {p && run && (
        <p className="mt-2 text-[13px] leading-relaxed">
          Read{run.finished_at ? ` on ${formatDate(run.finished_at, zone)}` : ""} by {by}: <span className="font-semibold">{n(run.mentions_found)} {run.mentions_found === 1 ? "mention" : "mentions"}</span> in {n(run.texts_read)} texts.
          {run.mentions_found > 0 && <> Each one is marked <ReadByLoupe reading={{ state: "not_checked" }} /> until someone checks it.</>}
          {run.mentions_found === 0 && " Nothing in them names a place, a meeting, a plan or money that Loupe can check."}
        </p>
      )}
      {p && stopped && (
        <p className="mt-2 text-[13px]">The reading stopped at {n(stopped.texts_read)} of {n(stopped.texts_total)} texts{stopped.error ? ` (${stopped.error})` : ""}. The mentions page can carry it on.</p>
      )}
      {p && !run && !running && !stopped && (
        <p className="mt-2 text-[13px] leading-relaxed"><span className="font-semibold">Not read yet.</span> {cost ?? ""}</p>
      )}
      {p && run && run !== p.model && cost && !running && <p className="mt-1 text-xs text-muted-foreground">Not read by the model yet. {cost}</p>}
      {q.data && !p && <p className="mt-2 text-[13px]">This phone has no texts to read.</p>}
      <div className="mt-2.5 flex flex-wrap gap-2">
        {p && !running && !(run && run === p.model) && !stopped && (
          <Button size="sm" variant={run ? "outline" : "primary"} disabled={!canEdit || start.isPending} disabledReason="A case member who can edit can start a reading."
            onClick={() => start.mutate()}>{start.isPending ? "Starting" : "Read them with the model"}</Button>
        )}
        <Button asChild size="sm" variant="outline"><Link to={page}>{run && run.mentions_found > 0 ? "See what was found" : "Open the mentions page"}</Link></Button>
      </div>
      {start.isError && <p role="alert" className="mt-1.5 text-xs">{failureText(start.error, "The reading could not start. Try again.")}</p>}
    </Card>
  )
}

// ---- next steps -------------------------------------------------------------------------------------------------

function NextCard({ caseId, extraction }: { caseId: string; extraction: string }) {
  const tags = useCasePhoneTags(caseId)
  const counts = useQuery({ ...phoneFactsQuery(caseId, extraction, "counts"), enabled: !!caseId && !!extraction })
  const shape = useQuery({ ...phoneFactsQuery(caseId, extraction, "shape"), enabled: !!caseId && !!extraction })
  const people = useQuery({ ...phoneFactsQuery(caseId, extraction, "people"), enabled: !!caseId && !!extraction })
  const loading = counts.isPending || shape.isPending || people.isPending
  const steps = loading ? [] : nextSteps(counts.data, shape.data, people.data, (id) => {
    const t = tags.byId.get(id)
    if (!t) return null
    return t.name ? (t.confirmed ? `${t.tag} · ${t.name}` : `${t.tag} (${t.name}, owner not confirmed)`) : t.tag
  })
  return (
    <Card label="Next for this phone">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-base font-bold">Next for this phone</h2>
        <span className="text-xs text-muted-foreground">Most useful first</span>
      </div>
      {loading && <p role="status" className="mt-2 text-muted-foreground">Working out the next steps from this phone's counts</p>}
      {!loading && steps.length === 0 && (
        <p className="mt-2">Nothing on this phone stands out by count: no deleted messages, no dated records and no other phone in the case it talks to. Start with the conversations.</p>
      )}
      <ol>
        {steps.map((s, i) => (
          <li key={s.key} className="mt-1 flex flex-wrap items-center gap-x-3.5 gap-y-2 border-t py-2.5">
            <span aria-hidden className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-xs">{i + 1}</span>
            <div className="min-w-0 flex-[1_1_420px]">
              <div className="font-semibold">{s.title}</div>
              <div className="mt-0.5 text-[13px] text-muted-foreground">{s.why}</div>
            </div>
            <Button asChild size="sm" variant={i === 0 ? "primary" : "outline"}><Link to={s.link}>{s.action}</Link></Button>
          </li>
        ))}
      </ol>
    </Card>
  )
}

/** A phone's own page body, under its header. Also the Phones page of a case with one phone. */
export function PhoneOverview({ caseId, extraction, canEdit, children }: { caseId: string; extraction: string; canEdit: boolean; children?: ReactNode }) {
  const q = useQuery({ queryKey: ["phone-overview", caseId, extraction], queryFn: () => getOverview(caseId, extraction), enabled: !!caseId && !!extraction })
  const shape = useQuery({ ...phoneFactsQuery(caseId, extraction, "shape"), enabled: !!caseId && !!extraction })
  const { zone } = useViewZone(caseId)
  const tag = useCasePhoneTags(caseId).byId.get(extraction)
  if (q.isPending) return <p role="status" className="p-4 text-sm">Loading the phone</p>
  if (q.isError || !q.data)
    return (
      <div role="alert" className="p-4 text-sm">
        <p>{failureText(q.error, "This phone could not be loaded.")}</p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void q.refetch()}>Try again</Button>
      </div>
    )
  const o = q.data
  const phoneLink = (id: string) => `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(id)}`
  const phone = phoneLink(extraction)
  const s = shape.data
  const iso = parseReportStamp(o.device.extraction_start)
  const both = bothReadings(o.device.extraction_start)
  const line = [
    s?.first_day ? `Covers ${formatDateSpan(s.first_day, s.last_day)}` : null,
    iso ? `extracted ${formatDate(iso, zone)}` : both ? `extracted ${both.map((x) => formatDate(x, zone)).join(" or ")}`
      : o.device.extraction_month ? `extracted ${o.device.extraction_month}` : null,
  ].filter(Boolean).join(" · ")
  return (
    <div className="flex flex-col gap-4" data-testid="phone-overview">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            {tag && <PhoneTag phone={tag} tagOnly className="text-base" />}
            <RenameInPlace caseId={caseId} extraction={extraction} label={o.name.label ?? "This phone"} canEdit={canEdit} />
          </div>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground" data-testid="phone-read-line">
            {line && <span>{line} ·</span>}
            <StatusPill status={readStatusOf(o)} />
          </p>
        </div>
        <SearchThisPhone caseId={caseId} extraction={extraction} />
      </div>
      {zoneWaitWords(o.times_without_zone) && (
        <p className="text-sm" data-testid="phone-zone-wait">
          {zoneWaitWords(o.times_without_zone)}{" "}
          <Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/phones/set-up?phone=${encodeURIComponent(extraction)}`}>Choose it on Set up</Link>
        </p>
      )}
      {/* two to a row on a phone-width screen, one line from 640 px */}
      <div className="grid grid-cols-2 gap-2.5 sm:flex sm:flex-wrap [&>a]:h-auto [&>a]:min-h-10 [&>a]:whitespace-normal [&>a]:text-center">
        <Button asChild className="col-span-2 px-[18px]"><Link to={`${phone}/records/conversations`}>Read the conversations</Link></Button>
        <Button asChild variant="outline"><Link to={`${phone}/day`}>Day by day</Link></Button>
        <Button asChild variant="outline"><Link to={`${phone}/records/media`}>Pictures, video and audio</Link></Button>
        <Button asChild variant="outline"><Link to={`/cases/${encodeURIComponent(caseId)}/map?phones=${encodeURIComponent(extraction)}`}>Places on a map</Link></Button>
      </div>
      <div className="flex flex-wrap items-start gap-4">
        <div className="flex min-w-0 flex-[999_1_560px] flex-col gap-4">
          <HoldsCard caseId={caseId} extraction={extraction} />
          <WeeksCard caseId={caseId} extraction={extraction} />
          <PeopleCard caseId={caseId} extraction={extraction} zone={zone} />
        </div>
        <div className="flex min-w-0 max-w-full flex-[1_1_340px] flex-col gap-3.5 lg:max-w-[420px]">
          <WhoseCard caseId={caseId} extraction={extraction} canEdit={canEdit} phoneLink={phoneLink} overview={o} />
          <CompleteCard caseId={caseId} extraction={extraction} overview={o} />
          <ExtractionCard o={o} zone={zone} />
          <MentionsCard caseId={caseId} extraction={extraction} canEdit={canEdit} zone={zone} />
        </div>
      </div>
      <NextCard caseId={caseId} extraction={extraction} />
      {children}
    </div>
  )
}
