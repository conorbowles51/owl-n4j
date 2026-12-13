import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query"
import { lazy, Suspense, useEffect, useMemo, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import type { FeatureCollection, Point } from "geojson"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/lib/api-client"
import { failureText, revealValue } from "../api"
import { PhonePageHeader } from "../common/PhonePageHeader"
import { PhoneRecordPanel } from "../components/RecordPanel"
import {
  activityCountsQuery, APP_LISTS, getActivity, LIST_PATH, LIST_WORDS, listOfPath, partsWords, rowWords,
  type ActivityFilter, type ActivityPage, type ActivityRow, type AppList, type Shown,
} from "./apps-api"

const PlacesMap = lazy(() => import("@/features/map/components/PlacesMap").then((m) => ({ default: m.PlacesMap })))

const n = (x: number) => x.toLocaleString("en-US")
const CONTROL = "h-11 rounded-md border bg-background px-2 text-sm sm:h-8"
const TAB_WORDS: Record<AppList, string> = { app_use: "App use", navigation: "Navigation", accounts: "Accounts", passwords: "Saved passwords" }
const EMPTY: Record<AppList, string> = {
  app_use: "The report holds no app use or screen events for this phone in this period. Try a wider period, or clear the times.",
  navigation: "The report holds no trips, maps searches or maps places for this phone in this period.",
  accounts: "The report holds no accounts or saved logins for this phone.",
  passwords: "The report holds no saved passwords for this phone.",
}
const LEG_WORDS = { from: "From", via: "Via", to: "To" } as const

/**
 * A phone's App use, Navigation, Accounts and Saved passwords (cf-phoneapps B to E), one tab each, every row one
 * record of the report that opens the record panel with its source. App use and Navigation are in time order and
 * answer what the phone was doing between two times; Accounts and Saved passwords are by app and searchable. A saved
 * secret stays hidden until a person presses Show; each Show is recorded with their name, and the value is hidden
 * again when they leave the page.
 */
export default function PhoneAppsPage() {
  const { id: caseId = "", extraction = "", list: seg } = useParams()
  const list = listOfPath(seg)
  const [params, setParams] = useSearchParams()
  // The open record belongs to the list it was opened from; another list starts with the panel closed.
  const [opened, setOpened] = useState<{ list: AppList; uid: string } | null>(null)
  const panel = opened?.list === list ? opened.uid : null
  const counts = useQuery(activityCountsQuery(caseId, extraction))
  const filter: ActivityFilter = useMemo(() => (
    list === "app_use" || list === "navigation"
      ? { from: params.get("from") ?? undefined, to: params.get("to") ?? undefined, screen: list === "app_use" ? params.get("screen") !== "off" : undefined }
      : { q: params.get("q") ?? undefined }
  ), [list, params])
  const set = (patch: Record<string, string | null>) => setParams((p) => {
    const next = new URLSearchParams(p)
    for (const [k, v] of Object.entries(patch)) if (v) next.set(k, v); else next.delete(k)
    return next
  }, { replace: true })
  const base = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}`
  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="phone-apps-page">
      <PhonePageHeader caseId={caseId} extraction={extraction} page={LIST_WORDS[list]} />
      <div className="flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col gap-2 overflow-y-auto px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <nav aria-label="Lists of this phone" className="flex flex-wrap gap-1">
            {APP_LISTS.map((k) => (
              <Link
                key={k}
                to={`${base}/apps/${LIST_PATH[k]}`}
                aria-current={k === list ? "page" : undefined}
                className={`inline-flex h-11 items-center rounded-md border px-3 text-sm sm:h-8 ${k === list ? "border-foreground bg-accent font-semibold" : "text-muted-foreground hover:bg-accent hover:text-foreground"}`}
              >
                {TAB_WORDS[k]}
                {counts.data && <span className="ml-1.5 tabular-nums text-muted-foreground">{n(counts.data.counts[k])}</span>}
              </Link>
            ))}
          </nav>
          <Controls key={list} list={list} filter={filter} set={set} />
        </div>
        <ListBody key={list} caseId={caseId} extraction={extraction} list={list} filter={filter} onOpen={(uid) => setOpened({ list, uid })} />
      </div>
      <PhoneRecordPanel title="The record" caseId={caseId} recordUid={panel} onClose={() => setOpened(null)} />
      </div>
    </div>
  )
}

function Controls({ list, filter, set }: { list: AppList; filter: ActivityFilter; set: (p: Record<string, string | null>) => void }) {
  const [typed, setTyped] = useState(filter.q ?? "")
  useEffect(() => {
    if ((filter.q ?? "") === typed.trim()) return
    const t = window.setTimeout(() => set({ q: typed.trim() || null }), 300)
    return () => window.clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed])
  if (list === "accounts" || list === "passwords")
    return (
      <input
        type="search"
        aria-label={list === "accounts" ? "Search apps, accounts and user names" : "Search apps and accounts"}
        placeholder={list === "accounts" ? "Search apps, accounts, user names" : "Search apps and accounts"}
        className={`${CONTROL} w-full sm:w-72`}
        value={typed}
        onChange={(e) => setTyped(e.target.value)}
      />
    )
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label className="flex items-center gap-1.5">
        From
        <input type="datetime-local" step={60} aria-label="From" className={CONTROL} value={filter.from ?? ""} onChange={(e) => set({ from: e.target.value || null })} />
      </label>
      <label className="flex items-center gap-1.5">
        to
        <input type="datetime-local" step={60} aria-label="To" className={CONTROL} value={filter.to ?? ""} onChange={(e) => set({ to: e.target.value || null })} />
      </label>
      {(filter.from || filter.to) && <Button size="sm" variant="ghost" className="h-11 sm:h-8" onClick={() => set({ from: null, to: null })}>Clear the times</Button>}
      {list === "app_use" && (
        <label className="flex items-center gap-1.5">
          <input type="checkbox" className="size-4" checked={filter.screen !== false} onChange={(e) => set({ screen: e.target.checked ? null : "off" })} />
          Screen, lock and power
        </label>
      )}
    </div>
  )
}

function ListBody({ caseId, extraction, list, filter, onOpen }: {
  caseId: string; extraction: string; list: AppList; filter: ActivityFilter; onOpen: (uid: string) => void
}) {
  const qc = useQueryClient()
  const key = useMemo(() => ["phone-activity", caseId, extraction, list, filter] as const, [caseId, extraction, list, filter])
  const q = useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam }) => getActivity(caseId, extraction, list, filter, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: !!caseId && !!extraction,
    retry: false,
  })
  const stale = q.error instanceof ApiError && q.error.status === 409
  useEffect(() => { if (stale) void qc.resetQueries({ queryKey: key }) }, [stale, qc, key])
  const pages = q.data?.pages
  const rows = useMemo(() => (pages ?? []).flatMap((p) => p.rows), [pages])
  const first = pages?.[0]
  if (q.isPending) return <p role="status" className="text-sm text-muted-foreground">Reading the {LIST_WORDS[list].toLowerCase()} of this phone. A large phone takes a few seconds.</p>
  if (q.isError) return <p role="alert" className="text-sm">{failureText(q.error, `The ${LIST_WORDS[list].toLowerCase()} could not be read. Reload the page to try again.`)}</p>
  if (!first) return null
  return (
    <>
      <p className="text-xs text-muted-foreground" data-testid="activity-count">
        {partsWords(first)}{first.q ? ` holding “${first.q}”` : ""}{(first.from || first.to) ? " in the chosen period" : ""}. {rows.length < first.total ? `Showing the first ${n(rows.length)}.` : ""}
        {" Each row opens its record in the report."}
      </p>
      {!rows.length ? (
        <p className="text-sm">{EMPTY[list]}</p>
      ) : list === "accounts" ? (
        <AccountRows rows={rows} onOpen={onOpen} />
      ) : list === "passwords" ? (
        <SecretRows caseId={caseId} rows={rows} onOpen={onOpen} hidden={first.hidden_words} />
      ) : (
        <>
          {list === "navigation" && <NavMap rows={rows} />}
          <TimedRows rows={rows} list={list} onOpen={onOpen} />
        </>
      )}
      {q.hasNextPage && (
        <Button variant="outline" className="self-start" disabled={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
          {q.isFetchingNextPage ? "Reading the next records" : `Show the next ${n(Math.min(200, first.total - rows.length))}`}
        </Button>
      )}
      {list === "accounts" && first.not_listed && <p className="text-xs text-muted-foreground">{first.not_listed}</p>}
      {list === "passwords" && <ShownLog shown={first.shown ?? []} rows={rows} />}
    </>
  )
}

function Flags({ r }: { r: ActivityRow }) {
  const fixed = Object.entries(r.corrected)
  return (
    <>
      {r.deleted && <span className="ml-1.5 rounded border px-1 text-[11px] text-muted-foreground">Deleted</span>}
      {r.copy && <span className="ml-1.5 rounded border px-1 text-[11px] text-muted-foreground">Copy from another source</span>}
      {fixed.length > 0 && <span className="ml-1.5 text-[11px] text-muted-foreground" title={fixed.map(([f, v]) => `${f} in the report: ${v}`).join("; ")}>(corrected; the report's value is kept)</span>}
    </>
  )
}

function AppName({ r }: { r: ActivityRow }) {
  if (!r.app) return <span className="text-muted-foreground">App not named in the record</span>
  return (
    <span title={r.app_from === "installed_apps" ? `Named from this phone's installed apps; the record gives the id ${r.app_id}` : r.app_id ?? undefined}>
      {r.app}
      {r.app_from === "installed_apps" && <span className="ml-1 text-[11px] font-normal text-muted-foreground">(name from installed apps)</span>}
    </span>
  )
}

function TimedRows({ rows, list, onOpen }: { rows: ActivityRow[]; list: AppList; onOpen: (uid: string) => void }) {
  let pin = 0
  return (
    <ol aria-label={LIST_WORDS[list]} className="divide-y rounded-md border">
      {rows.map((r) => {
        const pinned = list === "navigation" && r.positions.length ? ++pin : null
        return (
          <li key={r.record_uid}>
            <button type="button" className="grid w-full grid-cols-[5.5rem_1fr] gap-x-3 px-3 py-2 text-left text-sm hover:bg-accent sm:grid-cols-[11rem_1fr_auto]" onClick={() => onOpen(r.record_uid)} data-record={r.record_uid}>
              <span className="tabular-nums text-muted-foreground" title={r.time?.full}>
                {r.time ? <><span className="hidden sm:inline">{r.time.full.replace(/:\d\d (AM|PM)/, " $1").replace(/^\w+, /, "")}</span><span className="sm:hidden">{r.time.row}</span></> : "No time recorded"}
              </span>
              <span className="min-w-0">
                <span className="font-medium">
                  {pinned && <span className="mr-1.5 inline-flex size-5 items-center justify-center rounded-full bg-foreground text-[11px] text-background">{pinned}</span>}
                  {list === "app_use" && r.part !== "screen" ? <AppName r={r} /> : list === "app_use" ? "Screen, lock or power" : (r.what ?? (r.positions[0] ? `${r.positions[0].lat.toFixed(5)}, ${r.positions[0].lon.toFixed(5)}` : "No place named"))}
                </span>
                <Flags r={r} />
                <span className="block break-words text-muted-foreground">
                  {list === "app_use"
                    ? (r.part === "screen" ? [r.what, r.source && `from ${r.source}`].filter(Boolean).join(", ") : [rowWords(r), r.end && r.part === "app" ? `until ${r.end.row}` : null].filter(Boolean).join(", "))
                    : [r.part === "trip" ? "Trip" : r.part === "search" ? "Searched for in a maps app" : "Place recorded by a maps app", r.app && `in ${r.app}`, r.duration, r.state].filter(Boolean).join(", ")}
                </span>
                {r.legs && r.legs.length > 0 && (
                  <span className="block text-xs text-muted-foreground">
                    {r.legs.map((g) => `${LEG_WORDS[g.role]} ${g.words ?? (g.lat != null ? `${g.lat.toFixed(5)}, ${g.lon?.toFixed(5)}` : "a place with no name")}`).join(" · ")}
                  </span>
                )}
              </span>
              <span className="col-start-2 text-xs text-muted-foreground sm:col-start-3 sm:text-right">{list === "app_use" && r.part !== "screen" ? r.source : null}</span>
            </button>
          </li>
        )
      })}
    </ol>
  )
}

function NavMap({ rows }: { rows: ActivityRow[] }) {
  const layers = useMemo(() => {
    const pins: FeatureCollection<Point> = { type: "FeatureCollection", features: [] }
    const dots: FeatureCollection<Point> = { type: "FeatureCollection", features: [] }
    let k = 0
    for (const r of rows) {
      if (!r.positions.length) continue
      k += 1
      r.positions.forEach((p, i) => {
        const f = { type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [p.lon, p.lat] }, properties: { n: k, accuracy: p.radius_m == null ? "not recorded" : "recorded" } }
        if (i === 0) pins.features.push(f)
        else dots.features.push(f)
      })
    }
    return { pins, dots }
  }, [rows])
  if (!layers.pins.features.length) return <p className="text-xs text-muted-foreground">None of these records holds a position, so there is nothing to show on a map.</p>
  return (
    <div className="flex flex-col gap-1">
      <Suspense fallback={<p role="status" className="text-sm">Loading the map</p>}>
        <PlacesMap layers={layers} height={260} />
      </Suspense>
      <p className="text-xs text-muted-foreground">Each numbered pin is a position the record itself holds, numbered as in the list below. A trip's other points (where it ended and any way points) are the small dots. No route is drawn between them.</p>
    </div>
  )
}

function AccountRows({ rows, onOpen }: { rows: ActivityRow[]; onOpen: (uid: string) => void }) {
  const groups: [string, ActivityRow[]][] = []
  for (const r of rows) {
    const k = r.app ?? "App not named in the record"
    const g = groups[groups.length - 1]
    if (g && g[0] === k) g[1].push(r)
    else groups.push([k, [r]])
  }
  return (
    <div className="flex flex-col gap-3">
      {groups.map(([app, rs]) => (
        <section key={app} aria-label={app} className="rounded-md border">
          <h2 className="border-b bg-muted/40 px-3 py-1.5 text-sm font-semibold">{app}</h2>
          <ul className="divide-y">
            {rs.map((r) => (
              <li key={r.record_uid}>
                <button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-accent" onClick={() => onOpen(r.record_uid)}>
                  <span className="font-medium break-all">{r.account}</span>
                  <Flags r={r} />
                  <span className="block text-muted-foreground">
                    {[r.what, r.also?.length ? `also ${r.also.join(", ")}` : null, r.time ? `${r.part === "account" ? "set up" : "saved"} ${r.time.full}` : null].filter(Boolean).join(" · ")}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

/** A masked secret with Show and Hide. The value lives only in this component, so leaving the page hides it. */
function SecretValue({ caseId, r, field, index, masked }: { caseId: string; r: ActivityRow; field: string; index: number; masked: string }) {
  const qc = useQueryClient()
  const [value, setValue] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (value !== null)
    return (
      <span className="flex flex-wrap items-center gap-2">
        <code className="break-all rounded bg-muted px-1.5 py-0.5 text-sm">{value}</code>
        <Button size="sm" variant="outline" className="h-8" onClick={() => setValue(null)}>Hide</Button>
      </span>
    )
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span aria-label="Hidden saved value">{masked}</span>
      <Button
        size="sm"
        variant="outline"
        className="h-8"
        disabled={busy}
        aria-label={`Show the ${field === "Data" ? "saved value" : field.toLowerCase()} of ${r.account ?? r.app ?? "this record"}`}
        onClick={() => {
          setBusy(true)
          setError(null)
          revealValue(caseId, r.record_uid, field, index)
            .then((x) => {
              setValue(x.value)
              // the list of who showed what is read again; this value stays shown (its row keeps its key)
              void qc.invalidateQueries({ queryKey: ["phone-activity"] })
            })
            .catch((e) => setError(failureText(e, "The value could not be shown. Try again.")))
            .finally(() => setBusy(false))
        }}
      >
        Show
      </Button>
      {error && <span role="alert" className="text-xs">{error}</span>}
    </span>
  )
}

function SecretRows({ caseId, rows, onOpen, hidden }: { caseId: string; rows: ActivityRow[]; onOpen: (uid: string) => void; hidden?: string }) {
  return (
    <>
      {hidden && <p className="text-xs text-muted-foreground">{hidden}</p>}
      <ul aria-label="Saved passwords" className="divide-y rounded-md border">
        {rows.map((r) => (
          <li key={r.record_uid} className="flex flex-col gap-1 px-3 py-2 text-sm sm:flex-row sm:items-center sm:gap-4">
            <button type="button" className="min-w-0 flex-1 text-left hover:underline" onClick={() => onOpen(r.record_uid)}>
              <span className="font-medium break-all">{r.app ?? "App not named in the record"}</span>
              <Flags r={r} />
              <span className="block break-all text-muted-foreground">{[r.what, r.account].filter(Boolean).join(" · ")}</span>
            </button>
            <div className="flex flex-col gap-1">
              {(r.secrets ?? []).map((s) => <SecretValue key={`${s.field}:${s.index}`} caseId={caseId} r={r} field={s.field} index={s.index} masked={s.masked} />)}
            </div>
          </li>
        ))}
      </ul>
    </>
  )
}

function ShownLog({ shown, rows }: { shown: Shown[]; rows: ActivityRow[] }) {
  const byUid = new Map(rows.map((r) => [r.record_uid, r]))
  return (
    <section aria-label="Who showed a saved value" className="text-xs text-muted-foreground">
      <h2 className="font-semibold text-foreground">Who showed a saved value</h2>
      {!shown.length ? (
        <p>No one has shown a saved value of this phone yet.</p>
      ) : (
        <ul className="mt-1 flex flex-col gap-0.5">
          {shown.map((s, i) => {
            const r = byUid.get(s.record_uid)
            return <li key={i}>{s.by ?? s.email ?? "Someone"} showed {r ? `the ${r.what?.toLowerCase() ?? "value"} for ${r.account ?? r.app ?? "a record"}` : "a saved value"}, {s.at_words}</li>
          })}
        </ul>
      )}
    </section>
  )
}

export type { ActivityPage }
