import { AddOtherPhones } from "../ui/AddOtherPhones"
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/lib/api-client"
import { failureText, getRecordList, type RecordListFilter } from "../api"
import { liveCollectClient, type CollectLink } from "../collect.api"
import { PhoneRecordPanel } from "../components/RecordPanel"
import { useCollectTargets } from "../hooks/use-collect"
import { phonesQuery } from "../phones-query"
import type { RecordListRow } from "../schemas"
import { AddToMenu } from "../ui/AddToMenu"
import { PhoneTable, type Column, type ServerSort } from "../ui/PhoneTable"
import { fmt } from "../ui/count-sentence"
import { usePhoneSelection } from "@/stores/phone-selection.store"
import { recordListFilter } from "./record-list-url"

/**
 * The list for one record type (03 section 7.5): columns from the type's mapping or field names, the exact total, the
 * record panel for any row and Add to…. The server sorts and pages: the browser holds only the windows it scrolled to.
 * A message or call opens in Conversations, where it is read among its thread; any other row opens the record panel.
 */

const LEVEL_WORDS: Record<string, string> = {
  reviewed: "Interpreted",
  applied_unconfirmed: "Not yet confirmed",
  generic: "Read generically",
  captured_only: "Held, not yet read",
}
const PLACEMENT_WORDS = { all: "All records", top: "Standing on their own", nested: "Inside other records" } as const
/** How long typing must pause before the list is asked for again. */
export const SEARCH_PAUSE_MS = 300
/** The control height at phone width (44 px touch targets); from the sm breakpoint the filter row is compact. */
const CONTROL = "h-11 sm:h-8"

/** The lists with a search box: the server's type_lists.SEARCHABLE_TYPES (a first search measured under 2 s on the
 * largest phone), with what the box searches, said on the box, and the words for the records. */
const SEARCHABLE: Record<string, { label: string; noun: string; one: string }> = {
  Contact: { label: "Search names, numbers, e-mails and notes", noun: "contacts", one: "contact" },
}

function Cell({ cell }: { cell?: RecordListRow["cells"][string] }) {
  if (!cell) return <span className="text-muted-foreground">—</span>
  return (
    <span title={cell.original ? `Original: ${cell.original}` : cell.text}>
      {cell.masked ? <span aria-label="Hidden sensitive value">{cell.text}</span> : cell.text}
      {cell.more > 0 && <span className="text-muted-foreground"> +{fmt(cell.more)}</span>}
      {cell.original && <span className="text-xs text-muted-foreground"> (corrected, was {cell.original})</span>}
    </span>
  )
}

export function RecordListPage({ caseId, extraction, modelType }: { caseId: string; extraction: string; modelType: string }) {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const selection = usePhoneSelection()
  const phones = useQuery(phonesQuery(caseId))
  const targets = useCollectTargets(caseId)
  const [panel, setPanel] = useState<string | null>(null)
  const [restarted, setRestarted] = useState(false)
  // the filters sit behind one button so the first records show near the top at every width (8 Dec: at 1440 px the
  // row wrapped, at 390 px seven controls stacked and one row showed above the fold)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const chosen = recordListFilter(`?${params}`)
  const words = SEARCHABLE[modelType]
  // the box shows what is typed at once; the address (and so the list) follows after a pause. Back or a shared link
  // changes the address, and the box follows it; the address catching up with words this box sent never rewrites
  // the box (typing goes on while it catches up, and the newer letters would be lost).
  const urlQ = chosen.q ?? ""
  const [typed, setTyped] = useState(urlQ)
  const [seenQ, setSeenQ] = useState(urlQ)
  const [sentQ, setSentQ] = useState(urlQ)
  if (urlQ !== seenQ) {
    setSeenQ(urlQ)
    if (urlQ !== sentQ && urlQ !== typed.trim()) {
      setTyped(urlQ)
      setSentQ(urlQ)
    }
  }
  const searchBox = useRef<HTMLInputElement>(null)
  // the one phone scope (COMMON rule 1): phones named in the address are the phones listed; "phone=all" is every
  // phone; with neither, the phone in the address (the count on its Phone summary opens exactly that list)
  const scopePhones = (params.get("phones") ?? "").split(",").filter(Boolean)
  const wholeCase = params.get("phone") === "all" || scopePhones.length > 1
  const filter: RecordListFilter = useMemo(
    () => ({ ...chosen, q: SEARCHABLE[modelType] ? chosen.q : undefined, phones: params.get("phone") === "all" ? [] : scopePhones.length ? scopePhones : [extraction] }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [params, extraction, modelType],
  )
  const queryKey = useMemo(() => ["phone-record-list", caseId, modelType, filter] as const, [caseId, modelType, filter])
  const list = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam }) => getRecordList(caseId, modelType, filter, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next,
    enabled: !!caseId && !!modelType,
    retry: false,
  })
  const stale = list.error instanceof ApiError && list.error.status === 409
  // the phone was read again while this list was open: a later window would not continue the earlier ones
  useEffect(() => {
    if (!stale) return
    setRestarted(true)
    void queryClient.resetQueries({ queryKey })
  }, [stale, queryClient, queryKey])
  useEffect(() => selection.setCase(caseId), [selection, caseId])

  const pages = list.data?.pages
  const rows = useMemo(() => (pages ?? []).flatMap((p) => p.items), [pages])
  const first = pages?.[0]
  const total = first?.total ?? 0
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list
  const more = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  const set = useCallback((name: string, value: string | null) =>
    setParams((p) => {
      const next = new URLSearchParams(p)
      if (value) next.set(name, value)
      else next.delete(name)
      return next
    }, { replace: true }), [setParams])
  useEffect(() => {
    const want = typed.trim()
    if (want === urlQ) return
    const t = window.setTimeout(() => {
      setSentQ(want)
      set("q", want || null)
    }, SEARCH_PAUSE_MS)
    return () => window.clearTimeout(t)
  }, [typed, urlQ, set])
  const clearSearch = () => {
    setTyped("")
    setSentQ("")
    set("q", null)
    searchBox.current?.focus()
  }
  const searched = first?.q ?? null
  const scopeWords = params.get("phone") === "all" ? "on every phone in the case" : scopePhones.length > 1 ? "on the chosen phones" : "on this phone"
  const unsearched = first?.unsearched_total ?? total

  const open = useCallback(
    (row: RecordListRow) => {
      if (row.open_in === "conversations")
        navigate(`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(row.extraction_id)}/records/conversations?record=${encodeURIComponent(row.record_uid)}`)
      else setPanel(row.record_uid)
    },
    [caseId, navigate],
  )
  const labels = useMemo(() => Object.fromEntries((phones.data?.phones ?? []).map((p) => [p.extraction_id, p.label])), [phones.data])
  const columns = useMemo<Column<RecordListRow>[]>(
    () => [
      {
        id: "record",
        header: "Record",
        width: 260,
        serverKey: "title",
        cell: (r) => (
          <button type="button" className="underline underline-offset-2" onClick={(e) => { e.stopPropagation(); open(r) }}>
            {r.title || modelType}
          </button>
        ),
      },
      { id: "time", header: "Time", width: 210, serverKey: "time", cell: (r) => r.time ?? <span className="text-muted-foreground">No time</span> },
      ...(wholeCase ? [{ id: "phone", header: "Phone", width: 120, cell: (r: RecordListRow) => labels[r.extraction_id] ?? "" }] : []),
      ...(first?.columns ?? []).map((c) => ({ id: `f:${c.id}`, header: c.header, width: 180, cell: (r: RecordListRow) => <Cell cell={r.cells[c.id]} /> })),
      { id: "state", header: "State", width: 110, serverKey: "deleted", cell: (r) => r.deleted_state ?? "Not stated" },
      {
        id: "mark",
        header: "Reading",
        width: 240,
        cell: (r) => (
          <span>
            {r.copy ? "Copy from another source" : LEVEL_WORDS[r.interpretation_level ?? ""] ?? r.interpretation_level ?? ""}
            {r.owner && (
              <>
                {" · in "}
                <button type="button" className="underline underline-offset-2" onClick={(e) => { e.stopPropagation(); setPanel(r.owner!.record_uid) }}>
                  {r.owner.model_type}
                </button>
              </>
            )}
          </span>
        ),
      },
    ],
    [first?.columns, labels, modelType, open, wholeCase],
  )
  const sort: ServerSort = {
    sort: { key: filter.sort ?? "time", dir: filter.direction === "desc" ? "descending" : "ascending" },
    onChange: (s) => setParams((p) => {
      const next = new URLSearchParams(p)
      next.set("sort", s.key)
      next.set("direction", s.dir === "descending" ? "desc" : "asc")
      return next
    }, { replace: true }),
  }
  const links: CollectLink[] = useMemo(() => {
    const byId = new Map(rows.map((r) => [r.record_uid, r]))
    return selection.ids.flatMap((id) => {
      const r = byId.get(id)
      return r ? [{ target_type: "phone_record", target_id: id, label: r.title || modelType, source_anchor: { extraction_id: r.extraction_id, record_type: modelType } }] : []
    })
  }, [rows, selection.ids, modelType])
  const filtersSet = [wholeCase, (filter.placement ?? "all") !== "all", !!filter.deleted && filter.deleted !== "any",
    !!filter.copies && filter.copies !== "any", !!filter.from, !!filter.to].filter(Boolean).length
  const summary = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}`

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 p-4">
      <header className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-lg font-semibold">{modelType}</h1>
        <Link className="text-sm underline underline-offset-2" to={summary}>
          Phone summary
        </Link>
        <span className="ml-auto">
          <AddToMenu caseId={caseId} links={links} noun="records" targets={targets.data ?? []} client={liveCollectClient} origin={`Added from the ${modelType} list`} />
        </span>
      </header>
      <AddOtherPhones caseId={caseId} extraction={extraction} />
      <form aria-label="Filter the list" className="flex flex-wrap items-end gap-3 text-xs" onSubmit={(e) => e.preventDefault()}>
        {words && <label className="flex w-full flex-col gap-0.5 sm:w-80">
          <span className="font-medium">{words.label}</span>
          <span className="flex items-center gap-1">
            <input
              ref={searchBox}
              type="search"
              className={`${CONTROL} min-w-0 flex-1 rounded border bg-background px-2 text-sm`}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Escape" && typed) { e.preventDefault(); clearSearch() } }}
              maxLength={200}
              autoComplete="off"
              spellCheck={false}
            />
            {typed && (
              <Button type="button" variant="outline" className={`${CONTROL} min-w-11 px-2 sm:min-w-0`} onClick={clearSearch}>
                Clear
              </Button>
            )}
          </span>
        </label>}
        <Button
          type="button"
          variant="outline"
          className={`${CONTROL} px-3 text-sm`}
          aria-expanded={filtersOpen}
          aria-controls="record-list-filters"
          onClick={() => setFiltersOpen((o) => !o)}
        >
          {filtersSet ? `Filters (${filtersSet} set)` : "Filters"}
        </Button>
        {filtersOpen && <div id="record-list-filters" role="group" aria-label="Filters" className="flex w-full flex-wrap items-end gap-3">
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">Phones</span>
          <select className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={wholeCase ? "all" : "this"} onChange={(e) => set("phone", e.target.value === "all" ? "all" : null)}>
            <option value="this">This phone</option>
            <option value="all">Every phone in the case</option>
          </select>
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">Where in the report</span>
          <select className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={filter.placement ?? "all"} onChange={(e) => set("placement", e.target.value === "all" ? null : e.target.value)}>
            {Object.entries(PLACEMENT_WORDS).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">Deleted</span>
          <select className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={filter.deleted ?? "any"} onChange={(e) => set("deleted", e.target.value === "any" ? null : e.target.value)}>
            <option value="any">Deleted and not deleted</option>
            <option value="only">Deleted or in trash only</option>
            <option value="hide">Leave out deleted</option>
          </select>
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">Copies from another source</span>
          <select className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={filter.copies ?? "any"} onChange={(e) => set("copies", e.target.value === "any" ? null : e.target.value)}>
            <option value="any">Shown, marked</option>
            <option value="only">Copies only</option>
            <option value="hide">Leave out copies</option>
          </select>
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">From</span>
          <input type="date" className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={filter.from ?? ""} onChange={(e) => set("from", e.target.value || null)} />
        </label>
        <label className="flex flex-col gap-0.5">
          <span className="font-medium">To</span>
          <input type="date" className={`${CONTROL} rounded border bg-background px-1 text-sm`} value={filter.to ?? ""} onChange={(e) => set("to", e.target.value || null)} />
        </label>
        </div>}
      </form>
      {list.isLoading && <p role="status" className="text-sm">Loading the list</p>}
      {list.isError && !stale && (
        <div role="alert" className="text-sm">
          <p>{failureText(list.error, "The list could not be loaded.")}</p>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => void list.refetch()}>Try again</Button>
        </div>
      )}
      {restarted && <p role="status" className="text-xs">This phone was read again while the list was open, so the list started again from the top.</p>}
      {first && total === 0 && !searched && <p className="text-sm">No {modelType} records match these filters.</p>}
      {first && total === 0 && searched && words && (
        <div role="status" className="rounded border p-3 text-sm" data-testid="search-empty">
          <p>
            {unsearched > 0
              ? `None of the ${fmt(unsearched)} ${unsearched === 1 ? words.one : words.noun} ${scopeWords} match "${searched}".`
              : `No ${words.noun} ${scopeWords} match the other filters, so there was nothing to search for "${searched}".`}
          </p>
          <Button type="button" variant="outline" className={`${CONTROL} mt-2`} onClick={clearSearch}>Clear the search</Button>
        </div>
      )}
      <div className="flex min-h-0 flex-1 gap-2">
      {first && total > 0 && (
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <PhoneTable
            rows={rows}
            total={total}
            columns={columns}
            rowId={(r) => r.record_uid}
            noun={words ? words.noun : `${modelType} records`}
            singular={words ? words.one : `${modelType} record`}
            label={`${modelType} records`}
            height={Math.max(320, window.innerHeight - 300)}
            onOpen={open}
            serverSort={sort}
            onNearEnd={more}
            count={searched && words ? `${fmt(total)} of ${fmt(unsearched)} ${unsearched === 1 ? words.one : words.noun}` : undefined}
          />
          <p className="text-xs text-muted-foreground">
            Times in {first.zone}.
            {first.no_time > 0 && ` ${fmt(first.no_time)} ${first.no_time === 1 ? "record has" : "records have"} no time and ${first.no_time === 1 ? "is" : "are"} not in this date range.`}
            {first.more_fields > 0 && ` ${fmt(first.more_fields)} more ${first.more_fields === 1 ? "field is" : "fields are"} in each record.`}
          </p>
        </div>
      )}
      <PhoneRecordPanel title="The record" caseId={caseId} recordUid={panel} zone={first?.zone} onClose={() => setPanel(null)} />
      </div>
    </div>
  )
}
