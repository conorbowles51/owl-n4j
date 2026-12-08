import { useQuery } from "@tanstack/react-query"
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { failureText, revealValue } from "@/features/phones/api"
import { liveCollectClient } from "@/features/phones/collect.api"
import { formatDate, formatWhen, PhonePageHeader, PhoneTag, ReadByLoupe, useCasePhoneTags, useKeptScroll, useViewZone, withResponseTags, type TaggedPhone } from "@/features/phones/common"
import { useCollectTargets } from "@/features/phones/hooks/use-collect"
import { MentionMark } from "@/features/phones/mentions/MentionMark"
import { labelTextOnScreen } from "@/features/phones/lib/labels"
import { momentHref } from "@/features/phones/person/person-api"
import { AddToMenu } from "@/features/phones/ui/AddToMenu"
import { LookInto } from "@/features/relations/LookInto"
import { ScopeBar } from "@/features/phones/ui/ScopeBar"
import { useUrlScope } from "@/features/phones/ui/use-phone-scope"
import { saveKeywordList, splitTerms } from "@/features/search/api"
import { hitLink } from "@/features/search/lib/hit-links"
import { hitPath } from "@/features/search/lib/open-hit"
import { copyInGesture } from "@/lib/copy-text"
import { recordPath } from "@/lib/record-links"
import { cn } from "@/lib/cn"
import { hitContext, searchPhones, searchPhonesElsewhere, searchPhonesKind, searchPhonesPeople, type KindCount, type MatchedPerson, type NextStep, type PhoneHit, type PhoneSearchResult } from "./api"
import { PartlyRead } from "./PartlyRead"
import { betweenHref, hitWhenWords, personName, usableInstant, whoWords } from "./search-words"
import { stepPath, withElsewhere, withPeople, type StepScope } from "./step-path"

const n = (v: number) => v.toLocaleString("en-US")
const plural = (v: number, one: string, many: string) => `${n(v)} ${v === 1 ? one : many}`

/**
 * Search every phone (pd-search, headless/phones-design/designs/Search.dc.html): one search across every part of
 * every phone in scope. A person the words name comes first, with how each phone saves them; then the hits, each with
 * the words people wrote and the match marked, the date and time, the phone's tag, and who wrote to whom; a Spanish
 * hit shows its English, labelled. Beside them the count by kind and phone (short tags, the owner on hover) and the
 * chosen hit in context.
 */
export default function PhoneSearchPage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const keptScroll = useKeptScroll("search")
  const q = (params.get("q") ?? "").trim()
  const exact = params.get("exact") === "1"
  const [typed, setTyped] = useState(q)
  useEffect(() => setTyped(q), [q])
  const scopeState = useUrlScope(caseId, { window: true })
  const { scope } = scopeState
  const tags = useCasePhoneTags(caseId)
  const phoneIds = scope.phones.map((p) => p.id)
  const phoneKey = phoneIds.join(",")
  const from = scope.window?.from ?? null
  const to = scope.window?.to ?? null
  const search = useQuery({
    queryKey: ["phone-search", caseId, q, exact, phoneKey, from, to],
    queryFn: ({ signal }) => searchPhones(caseId, { q, exact, phones: phoneIds, from, to }, signal),
    enabled: !!caseId && !!q,
    retry: false,
    staleTime: 30_000,
  })
  const elsewhere = useQuery({
    queryKey: ["phone-search-elsewhere", caseId, q, exact],
    queryFn: ({ signal }) => searchPhonesElsewhere(caseId, q, exact, signal),
    enabled: !!caseId && !!q && !!search.data && search.data.total > 0,
    retry: false,
    staleTime: 60_000,
  })
  const people = useQuery({
    queryKey: ["phone-search-people", caseId, q, exact, phoneKey],
    queryFn: ({ signal }) => searchPhonesPeople(caseId, { q, exact, phones: phoneIds }, signal),
    enabled: !!caseId && !!q && !!search.data && !search.data.short,
    retry: false,
    staleTime: 30_000,
  })
  const [picked, setPicked] = useState<PhoneHit | null>(null)
  const [openKind, setOpenKind] = useState<{ kind: string; phone: string | null } | null>(null)
  useEffect(() => {
    setPicked(null)
    setOpenKind(null)
  }, [q, exact, phoneKey, from, to])
  const data = search.data
  // the tags come with the results too, so a case phone list slower than the search never shows full report labels
  const tagMap = useMemo(() => withResponseTags(tags.byId, data?.phones ?? []), [tags.byId, data])
  useEffect(() => {
    if (data && !picked) setPicked(data.groups[0]?.items[0] ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the first hit of a new result
  }, [data])
  const stepScope: StepScope = { phones: phoneIds, from, to }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setParams((p) => {
      const next = new URLSearchParams(p)
      if (typed.trim()) next.set("q", typed.trim())
      else next.delete("q")
      return next
    })
  }
  const setExact = (on: boolean) =>
    setParams((p) => {
      const next = new URLSearchParams(p)
      if (on) next.set("exact", "1")
      else next.delete("exact")
      return next
    }, { replace: true })

  return (
    <div ref={keptScroll} className="flex h-full flex-col overflow-auto bg-background text-foreground" data-testid="phone-search">
      <h1 className="sr-only">Search every phone</h1>
      <PhonePageHeader caseId={caseId} page="Search every phone" search={false} />
      <header className="flex flex-col gap-2.5 border-b px-4 pb-3 pt-3.5 md:px-6">
        <form onSubmit={submit} className="flex gap-2.5" role="search">
          <label htmlFor="phone-search-q" className="sr-only">Search every phone</label>
          <input
            id="phone-search-q"
            type="search"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            placeholder="A name, a number, an email address or a word"
            className="h-11 min-w-0 flex-1 rounded-lg border bg-card px-3.5 text-base font-medium text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            autoFocus={!q}
          />
          <Button type="submit" className="h-11 px-5" disabled={!typed.trim()}>Search</Button>
        </form>
        <ScopeBar
          scope={scope}
          onChange={scopeState.apply}
          presets={scopeState.presets}
          recent={scopeState.recent}
          restored={scopeState.restored}
          notApplied={scopeState.notApplied}
          count={data ? { shown: data.total, total: data.total, noun: data.total === 1 ? "record" : "records" } : null}
        >
          <span className="text-xs text-muted-foreground">Deleted items and English translations included</span>
          <label className="inline-flex items-center gap-1.5 text-xs">
            <input type="checkbox" checked={exact} onChange={(e) => setExact(e.target.checked)} />
            Exact characters
          </label>
          {data?.limits.map((l) => <PartlyRead key={String(l.phone ?? l.message)} caseId={caseId} limit={l} tags={tagMap} />)}
        </ScopeBar>
      </header>

      {!q && <p className="px-4 py-6 text-sm text-muted-foreground md:px-6">Type a name, a number or words someone wrote, and press Search. Every phone in the case is searched unless you take one off the scope.</p>}
      {q && search.isLoading && <p role="status" className="px-4 py-6 text-sm md:px-6">Searching every phone for “{q}”</p>}
      {q && search.isError && (
        <div role="alert" className="flex flex-col items-start gap-2 px-4 py-6 text-sm md:px-6">
          <p>{failureText(search.error, "The search could not be run.")} Nothing was searched.</p>
          <Button variant="outline" size="sm" onClick={() => search.refetch()}>Try again</Button>
        </div>
      )}
      {data && (
        <Results
          caseId={caseId}
          data={data}
          exact={exact}
          tags={tagMap}
          picked={picked}
          onPick={setPicked}
          openKind={openKind}
          onOpenKind={setOpenKind}
          stepScope={stepScope}
          elsewhereStep={elsewhere.data?.step ?? null}
          elsewhereLoading={elsewhere.isLoading}
          people={people.data?.people ?? []}
          peopleTotal={people.data?.people_total ?? 0}
          personSteps={people.data?.steps ?? []}
          peopleLoading={people.isLoading}
          peopleFailed={people.isError}
        />
      )}
    </div>
  )
}

function Results({ caseId, data, exact, tags, picked, onPick, openKind, onOpenKind, stepScope, elsewhereStep, elsewhereLoading, people, peopleTotal, personSteps, peopleLoading, peopleFailed }: {
  caseId: string
  data: PhoneSearchResult
  exact: boolean
  tags: Map<string, TaggedPhone>
  picked: PhoneHit | null
  onPick: (h: PhoneHit) => void
  openKind: { kind: string; phone: string | null } | null
  onOpenKind: (k: { kind: string; phone: string | null } | null) => void
  stepScope: StepScope
  elsewhereStep: NextStep | null
  elsewhereLoading: boolean
  people: MatchedPerson[]
  peopleTotal: number
  personSteps: NextStep[]
  peopleLoading: boolean
  peopleFailed: boolean
}) {
  const found = data.kinds.filter((k) => k.total > 0)
  const phonesWith = new Set(found.flatMap((k) => Object.entries(k.by_phone).filter(([, v]) => v > 0).map(([e]) => e)))
  const steps = useMemo(() => withElsewhere(withPeople(data.next_steps, personSteps), elsewhereStep), [data.next_steps, personSteps, elsewhereStep])
  if (data.short) return <p role="status" className="px-4 py-6 text-sm md:px-6">{data.short} Shorter text is matched against numbers and identifiers only.</p>
  const phoneCount = data.phones.length
  return (
    <div className="flex min-h-0 flex-1 flex-wrap">
      <aside aria-label="Where it was found" className="flex w-full flex-col gap-3 border-b px-4 py-4 lg:w-auto lg:min-w-[250px] lg:max-w-[340px] lg:border-b-0 lg:border-r">
        <div>
          <p className="text-xl font-bold" role="status">
            {peopleTotal ? `${plural(peopleTotal, "person", "people")}, ` : ""}{plural(data.total, "record", "records")}
          </p>
          <p className="text-sm text-muted-foreground">
            {data.total === 0
              ? `on none of ${phoneCount === 1 ? "this phone" : `these ${n(phoneCount)} phones`}`
              : `on ${plural(phonesWith.size, "phone", "phones")}${data.number_digits ? `; every way of writing ${data.number_digits}` : ""}`}
          </p>
        </div>
        {data.total > 0 && <KindTable data={data} found={found} tags={tags} onOpen={onOpenKind} />}
        {data.total > 0 && <p className="text-xs text-muted-foreground">Point at a phone tag to see whose it is. Each number opens its records.</p>}
      </aside>

      <section aria-label="Results" className="flex min-w-0 flex-[999_1_440px] flex-col py-3">
        <PeopleCards caseId={caseId} q={data.query} people={people} total={peopleTotal} loading={peopleLoading} failed={peopleFailed} tags={tags} phones={stepScope.phones} counted={phonesWith} />
        {data.total === 0 && (
          <p className="px-5 py-3 text-sm text-muted-foreground">
            No record on {phoneCount === 1 ? "this phone" : `these ${n(phoneCount)} phones`} holds “{data.query}”. Check the spelling, try part of the word, or take a phone or the dates off the scope.
          </p>
        )}
        {openKind ? (
          <KindList caseId={caseId} data={data} exact={exact} kind={openKind.kind} phone={openKind.phone} tags={tags} picked={picked} onPick={onPick} onClose={() => onOpenKind(null)} stepScope={stepScope} />
        ) : (
          data.groups.map((g) => (
            <section key={g.kind} aria-label={g.label}>
              <div className="flex items-baseline justify-between gap-2 px-5 pb-1 pt-3">
                <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{groupTitle(g.kind, g.label, data.query)} · {n(g.total)}</h2>
                {g.total > g.items.length && (
                  <button type="button" className="text-xs font-medium text-foreground underline underline-offset-2 hover:no-underline" onClick={() => onOpenKind({ kind: g.kind, phone: null })}>
                    Show all {n(g.total)}
                  </button>
                )}
              </div>
              <ul>
                {g.items.map((h, i) => (
                  <HitRow key={`${g.kind}-${i}`} caseId={caseId} hit={h} tags={tags} selected={same(picked, h)} onPick={onPick} />
                ))}
              </ul>
            </section>
          ))
        )}
        <NextSteps caseId={caseId} steps={steps} q={data.query} exact={exact} stepScope={stepScope} waiting={[...(peopleLoading ? ["Looking for the people these words name"] : []), ...(elsewhereLoading ? ["Checking the case's documents and payments for the same words"] : [])]} />
      </section>

      {data.total > 0 && (
        <aside aria-label="Result in context" className="w-full min-w-0 border-t bg-card lg:w-auto lg:flex-[1_1_340px] lg:max-w-[400px] lg:border-l lg:border-t-0">
          <div className="lg:sticky lg:top-0">
            {picked ? <ContextPane caseId={caseId} hit={picked} q={data.query} exact={exact} tags={tags} stepScope={stepScope} /> : <p className="p-4 text-sm text-muted-foreground">Choose a result to read it in context.</p>}
          </div>
        </aside>
      )}
    </div>
  )
}

/** "Messages that mention Nell": the group's own label, said about the words searched for where it reads well. */
function groupTitle(kind: string, label: string, q: string) {
  if (kind === "messages") return `Messages that hold “${q}”`
  return label
}

function same(a: PhoneHit | null, b: PhoneHit) {
  return !!a && (a.event_uid ?? a.record_uid ?? a.file_uid) === (b.event_uid ?? b.record_uid ?? b.file_uid)
}

function TagCell({ id, tags, label }: { id: string; tags: Map<string, TaggedPhone>; label: string }) {
  const t = tags.get(id)
  if (!t) return <span title={label}>{label}</span>
  return <PhoneTag phone={t} tagOnly title={t.shortName} />
}

function KindTable({ data, found, tags, onOpen }: {
  data: PhoneSearchResult
  found: KindCount[]
  tags: Map<string, TaggedPhone>
  onOpen: (k: { kind: string; phone: string | null }) => void
}) {
  const name = (id: string, label: string) => tags.get(id)?.shortName ?? label
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs">
        <caption className="sr-only">Records found, by kind and phone</caption>
        <thead>
          <tr className="text-muted-foreground">
            <th scope="col" className="sticky left-0 z-10 bg-background py-1 pr-2 text-left font-semibold">Found in</th>
            {data.phones.map((p) => (
              <th key={p.extraction_id} scope="col" className="whitespace-nowrap px-1 py-1 text-right font-semibold">
                <TagCell id={p.extraction_id} tags={tags} label={p.label} />
              </th>
            ))}
            {data.phones.length > 1 && <th scope="col" className="py-1 pl-2 text-right font-semibold">All</th>}
          </tr>
        </thead>
        <tbody>
          {found.map((k) => (
            <tr key={k.kind} className="border-t">
              <th scope="row" className="sticky left-0 z-10 bg-background py-1.5 pr-2 text-left font-normal">
                {k.label}{k.deleted ? <span className="block text-[11px] text-muted-foreground">{n(k.deleted)} deleted</span> : null}
              </th>
              {data.phones.map((p) => {
                const v = k.by_phone[p.extraction_id] ?? 0
                return (
                  <td key={p.extraction_id} className="px-1 py-1.5 text-right tabular-nums">
                    {v ? (
                      <button type="button" className="font-medium text-foreground underline underline-offset-2 hover:no-underline" aria-label={`${n(v)} ${k.label.toLowerCase()} on ${name(p.extraction_id, p.label)}`} onClick={() => onOpen({ kind: k.kind, phone: p.extraction_id })}>{n(v)}</button>
                    ) : (
                      <span className="text-muted-foreground" aria-label={`none on ${name(p.extraction_id, p.label)}`}>·</span>
                    )}
                  </td>
                )
              })}
              {data.phones.length > 1 && (
                <td className="py-1.5 pl-2 text-right tabular-nums">
                  <button type="button" className="font-semibold text-foreground underline underline-offset-2 hover:no-underline" aria-label={`All ${n(k.total)} ${k.label.toLowerCase()}`} onClick={() => onOpen({ kind: k.kind, phone: null })}>{n(k.total)}</button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Marked({ s }: { s: { before: string; match: string; after: string } }) {
  return (
    <span className="break-words">
      {s.before}
      {s.match && <mark className="rounded-sm bg-status-review-soft px-0.5 font-medium text-foreground">{s.match}</mark>}
      {s.after}
    </span>
  )
}

/** The words of a hit: the words people wrote with the match marked; found through the English, the words plain and
 * the English marked; found in a name, the words plain and where the match is. */
function HitWords({ hit, full = false, english = true }: { hit: PhoneHit; full?: boolean; english?: boolean }) {
  const s = hit.snippet
  const en = english ? hit.english : null
  const words = hit.matched_in && hit.matched_in !== "words" ? hit.body : null
  return (
    <span className="flex min-w-0 flex-col gap-0.5">
      {words != null ? (
        <span className={cn("break-words", !full && "line-clamp-3")}>{words || <span className="text-muted-foreground">No words in this message</span>}</span>
      ) : s ? (
        <Marked s={s} />
      ) : (
        <span className="text-muted-foreground">No text to show</span>
      )}
      {hit.matched_in === "record" && s?.match && (
        <span className="text-xs text-muted-foreground">Found in a name on it: <Marked s={s} /></span>
      )}
      {en && <English en={en} />}
    </span>
  )
}

function English({ en }: { en: NonNullable<PhoneHit["english"]> }) {
  return (
    <span className="flex flex-col gap-0.5 text-[13px] text-muted-foreground">
      <span className="flex flex-wrap items-center gap-x-1.5">
        <span><span className="font-medium text-foreground">English:</span> {en.snippet ? <Marked s={en.snippet} /> : en.text}</span>
        {en.machine
          ? <ReadByLoupe reading={{ state: en.origin.confirmed ? "confirmed" : "not_checked" }} />
          : <span className="rounded border px-1 text-[11px] text-foreground" title={en.origin.words ?? undefined}>{en.origin.state === "confirmed" ? "Confirmed by a person" : "Corrected by a person"}</span>}
      </span>
      {!en.machine && en.machine_text && <span className="text-xs">The machine's English: {en.machine_text}</span>}
    </span>
  )
}

function HitRow({ caseId, hit, tags, selected, onPick }: { caseId: string; hit: PhoneHit; tags: Map<string, TaggedPhone>; selected: boolean; onPick: (h: PhoneHit) => void }) {
  const zone = useViewZone(caseId).zone
  const tag = hit.extraction_id ? tags.get(hit.extraction_id) : undefined
  const who = whoWords(hit)
  return (
    <li className={cn("border-b", selected && "bg-accent shadow-[inset_3px_0_0_var(--color-ring)]")}>
      <button type="button" className="flex w-full flex-col gap-1 px-5 py-2.5 text-left text-sm hover:bg-accent/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-pressed={selected} onClick={() => onPick(hit)}>
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          {tag ? <PhoneTag phone={tag} tagOnly title={tag.shortName} /> : <span className="font-semibold text-foreground">{hit.phone_label}</span>}
          <span>{hitWhere(hit)}</span>
          <span>{hitWhenWords(hit.instant, (iso) => formatWhen(iso, zone))}</span>
          {who && <span className="text-foreground">{who}</span>}
          {hit.deleted && <span className="rounded-sm border px-1 font-medium text-foreground">Deleted, recovered</span>}
          {hit.masked && <span className="rounded-sm border px-1 font-medium text-foreground">Hidden value</span>}
        </span>
        <span className="text-sm"><HitWords hit={hit} english={false} /></span>
      </button>
      {/* outside the row's button: the Read by Loupe mark is a button of its own */}
      {hit.english && <div className="-mt-1.5 px-5 pb-2.5"><English en={hit.english} /></div>}
      {hit.record_uid && <MentionMark caseId={caseId} recordUid={hit.record_uid} className="px-5 pb-2" />}
    </li>
  )
}

/** Where a hit sits: the app for a message or call ("WhatsApp"), else the kind of record ("Contact name"). */
function hitWhere(h: PhoneHit) {
  if (h.event_uid) {
    const app = h.app
    const kind = h.kind === "call" ? "Call" : h.kind === "email" ? "Email" : h.kind === "voicemail" ? "Voicemail" : null
    return [app, kind].filter(Boolean).join(" ") || "Message"
  }
  return h.where ?? h.title
}

function KindList({ caseId, data, exact, kind, phone, tags, picked, onPick, onClose, stepScope }: {
  caseId: string
  data: PhoneSearchResult
  exact: boolean
  kind: string
  phone: string | null
  tags: Map<string, TaggedPhone>
  picked: PhoneHit | null
  onPick: (h: PhoneHit) => void
  onClose: () => void
  stepScope: StepScope
}) {
  const phones = phone ? [phone] : stepScope.phones
  const [pages, setPages] = useState<number>(1)
  const list = useQuery({
    queryKey: ["phone-search-kind", caseId, data.query, exact, kind, phones.join(","), stepScope.from, stepScope.to, pages],
    queryFn: async ({ signal }) => {
      const items: PhoneHit[] = []
      let cursor: string | null = null
      let total = 0
      for (let i = 0; i < pages; i++) {
        const page = await searchPhonesKind(caseId, { q: data.query, exact, phones, from: stepScope.from, to: stepScope.to }, kind, cursor, signal)
        items.push(...page.items)
        total = page.total
        cursor = page.next_cursor
        if (!cursor) break
      }
      return { items, total, more: !!cursor }
    },
    retry: false,
  })
  const label = data.kinds.find((k) => k.kind === kind)?.label ?? kind
  const phoneName = phone ? (tags.get(phone)?.shortName ?? data.phones.find((p) => p.extraction_id === phone)?.label) : null
  return (
    <section aria-label={`${label}, every result`}>
      <div className="flex items-baseline justify-between gap-2 px-5 pb-1 pt-3">
        <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          {label}{phoneName ? ` on ${phoneName}` : ""}{list.data ? ` · ${n(list.data.total)}` : ""}
        </h2>
        <button type="button" className="text-xs font-medium text-foreground underline underline-offset-2 hover:no-underline" onClick={onClose}>Back to every kind</button>
      </div>
      {list.isLoading && <p role="status" className="px-5 py-2 text-sm">Reading every result</p>}
      {list.isError && <p role="alert" className="px-5 py-2 text-sm">{failureText(list.error, "These results could not be read.")}</p>}
      {list.data && (
        <>
          <p className="px-5 pb-1 text-xs text-muted-foreground" role="status">
            Showing {n(list.data.items.length)} of {n(list.data.total)}{list.data.more ? ", 200 more with each press of Show more" : ""}.
          </p>
          <ul>
            {list.data.items.map((h, i) => (
              <HitRow key={`${kind}-${i}`} caseId={caseId} hit={h} tags={tags} selected={same(picked, h)} onPick={onPick} />
            ))}
          </ul>
          {list.data.more && (
            <div className="px-5 py-2"><Button variant="outline" size="sm" onClick={() => setPages((p) => p + 1)}>Show more</Button></div>
          )}
        </>
      )}
    </section>
  )
}

/** A person the words name, first (the design's person card): how each phone saves them, their own phone, and the
 * way into every conversation between them and someone else. */
function PeopleCards({ caseId, q, people, total, loading, failed, tags, phones, counted }: {
  caseId: string; q: string; people: MatchedPerson[]; total: number; loading: boolean; failed: boolean
  tags: Map<string, TaggedPhone>; phones: string[]; counted: Set<string>
}) {
  if (loading || failed || !people.length) return null
  return (
    <div className="flex flex-col gap-2 px-5 pb-1">
      {people.map((p) => <PersonCard key={p.identity_keys.join(",")} caseId={caseId} q={q} person={p} tags={tags} phones={phones} counted={counted} />)}
      {total > people.length && <p className="text-xs text-muted-foreground">{n(total - people.length)} more {total - people.length === 1 ? "person is" : "people are"} named like “{q}”. Add more of the name to find them.</p>}
    </div>
  )
}

function PersonCard({ caseId, q, person, tags, phones, counted }: { caseId: string; q: string; person: MatchedPerson; tags: Map<string, TaggedPhone>; phones: string[]; counted: Set<string> }) {
  const initials = person.name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("")
  const tagOf = (id: string, label: string) => tags.get(id)?.tag ?? label
  const saved = person.names.map((x) => `${x.names.map((s) => `“${s}”`).join(" or ")} on ${tagOf(x.extraction_id, x.phone)}`)
  const own = person.own_phones.map((o) => tagOf(o.extraction_id, o.phone))
  const first = personName(person.name)
  // The record count finds the words typed, not the person: a phone that saves them under other words counts 0
  // there (task walk 8 Dec, T13: "Travis Kell" 0 on PH4 and PH5, which save him as "T" and "Travis 💙"). Say so.
  const uncounted = person.names.filter((x) => !counted.has(x.extraction_id)).map((x) => `${x.names.map((s) => `“${s}”`).join(" or ")} on ${tagOf(x.extraction_id, x.phone)}`)
  return (
    <section aria-label={`A person named like “${q}”`} className="flex flex-wrap items-center gap-3.5 rounded-xl border bg-card px-4 py-3.5">
      <span aria-hidden className="flex size-10 shrink-0 items-center justify-center rounded-full bg-muted font-bold">{initials || "?"}</span>
      <div className="min-w-0 flex-[1_1_340px]">
        <p className="text-xs text-muted-foreground">A person named like “{q}”</p>
        <p className="mt-0.5 text-base font-bold">
          {person.name}
          {own.length > 0 && <span className="text-sm font-normal text-muted-foreground"> · owner of {own.join(" and ")}</span>}
        </p>
        <p className="mt-0.5 text-[13px]">
          {saved.length ? `Saved as ${saved.join(", ")}.` : "No phone in scope saves them as a contact."}
          {person.saved_differently ? " The phones save them differently." : ""}
        </p>
        {uncounted.length > 0 && (
          <p className="mt-0.5 text-[13px]" data-testid="person-uncounted">
            The record count finds the words “{q}”, so it leaves out what is saved as {uncounted.join(", ")}. Read {first}’s messages to see those too.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm"><Link to={betweenHref(caseId, person.identity_keys, null, phones)}>Between {first} and…</Link></Button>
        <Button asChild size="sm" variant="outline"><Link to={`/cases/${encodeURIComponent(caseId)}/phones/person?${new URLSearchParams({ people: person.identity_keys.join(",") })}`}>Read {first}’s messages</Link></Button>
      </div>
    </section>
  )
}

function ContextPane({ caseId, hit, q, exact, tags, stepScope }: { caseId: string; hit: PhoneHit; q: string; exact: boolean; tags: Map<string, TaggedPhone>; stepScope: StepScope }) {
  const isComm = !!hit.event_uid
  const zone = useViewZone(caseId).zone
  const ctx = useQuery({
    queryKey: ["phone-search-context", caseId, hit.event_uid],
    queryFn: ({ signal }) => hitContext(caseId, hit.event_uid!, signal),
    enabled: isComm,
    retry: false,
    staleTime: 60_000,
  })
  const caseQuery = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQuery.data)
  const collect = useCollectTargets(caseId)
  const link = hitLink(hit, q)
  const tag = hit.extraction_id ? tags.get(hit.extraction_id) : undefined
  const [copied, setCopied] = useState<string | null>(null)
  useEffect(() => setCopied(null), [hit])
  const at = hit.instant && usableInstant(hit.instant) ? Date.parse(hit.instant) : NaN
  const copy = () => {
    const words = hit.matched_in && hit.matched_in !== "words" ? (hit.body ?? "") : hit.snippet ? `${hit.snippet.before}${hit.snippet.match}${hit.snippet.after}` : ""
    const lines = [
      words,
      hit.english ? `English (${hit.english.machine ? "Read by Loupe, not checked" : "corrected by a person"}): ${hit.english.text}` : null,
      [tag?.shortName ?? hit.phone_label, hitWhere(hit), hitWhenWords(hit.instant, (iso) => `${formatWhen(iso, zone)} (${zone})`), whoWords(hit)].filter(Boolean).join(" · "),
    ].filter(Boolean)
    setCopied(copyInGesture({ text: lines.join("\n") }) ? "Copied with its source." : "The browser refused to copy. Select the words and press Ctrl+C.")
  }
  return (
    <section aria-label="In context" className="flex flex-col">
      <div className="border-b px-4 py-3.5">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">In context</p>
        <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm font-semibold">
          {tag ? <PhoneTag phone={tag} tagOnly title={tag.shortName} /> : hit.phone_label}
          <span>{hitWhere(hit)}{ctx.data?.thread_title ? `, ${ctx.data.thread_title}` : ""}</span>
        </p>
        {isComm && ctx.data && (
          <p className="text-xs text-muted-foreground">
            {[hit.instant && usableInstant(hit.instant) ? formatDate(hit.instant, zone) : null, ctx.data.thread_count != null ? plural(ctx.data.thread_count, "message in this chat", "messages in this chat") : ctx.data.note].filter(Boolean).join(" · ")}
            {ctx.data.deleted ? " · this one is deleted, recovered from the phone" : ""}
          </p>
        )}
      </div>
      <div className="flex flex-col gap-2 px-4 py-3 text-sm">
        {isComm && ctx.isLoading && <p role="status">Reading the conversation</p>}
        {isComm && ctx.isError && <p role="alert">{failureText(ctx.error, "The conversation could not be read.")} Open the chat to read it in full.</p>}
        {isComm && ctx.data?.items.map((r) => {
          const mine = r.from?.is_owner
          const isHit = r.event_uid === hit.event_uid
          return (
            <div key={r.event_uid} className={cn("flex max-w-[85%] flex-col gap-0.5 rounded-lg border px-3 py-2", mine ? "self-end bg-muted" : "self-start bg-background", isHit && "border-2 border-foreground")} aria-current={isHit ? "true" : undefined}>
              <span className={cn("text-xs", mine ? "text-foreground" : "text-muted-foreground")}>
                {labelTextOnScreen(r.from)} · {r.time.instant ? formatWhen(r.time.instant, zone) : r.time.row}{r.flags.includes("deleted") ? " · deleted, recovered from the phone" : ""}
              </span>
              {isHit ? <HitWords hit={hit} full /> : <span className="break-words">{r.body ?? r.call?.words ?? r.subject ?? "(no text)"}</span>}
            </div>
          )
        })}
        {!isComm && <RecordContext caseId={caseId} hit={hit} zone={zone} />}
      </div>
      <div className="grid grid-cols-2 gap-2 border-t px-4 py-3">
        {link ? (
          <AddToMenu
            caseId={caseId}
            links={[link]}
            noun="result"
            targets={collect.data ?? []}
            client={liveCollectClient}
            origin="Added from Search every phone"
            label="Add to the case"
            corroborate={false}
            keys={false}
            disabledReason={canEdit ? undefined : "A case member who can edit can add."}
          />
        ) : <span />}
        <Button asChild variant="outline" size="sm">
          <Link to={hit.open.screen === "record" ? recordPath(caseId, String(hit.record_uid)) : hitPath(caseId, hit)}>{isComm ? "Open the chat" : "Open the record"}</Link>
        </Button>
        {Number.isFinite(at) && (
          <Button asChild variant="outline" size="sm">
            <Link to={momentHref(caseId, new Date(at - 30 * 60_000).toISOString(), new Date(at + 30 * 60_000).toISOString())}>That moment, every phone</Link>
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={copy}>Copy with source</Button>
        {link && canEdit ? (
          <LookInto caseId={caseId} surface="phone" items={[{ target_type: link.target_type, target_id: link.target_id, target_label: link.label }]} />
        ) : (
          <Button asChild variant="outline" size="sm">
            <Link to={stepPath(caseId, { id: "corroborate", title: "", why: "", open: { screen: "corroborate", params: { q } } }, stepScope, exact)}>Corroborate</Link>
          </Button>
        )}
      </div>
      {copied && <p role="status" className="px-4 pb-3 text-xs text-muted-foreground">{copied}</p>}
    </section>
  )
}

function RecordContext({ caseId, hit, zone }: { caseId: string; hit: PhoneHit; zone: string }) {
  const [shown, setShown] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    setShown(null)
    setErr(null)
  }, [hit.record_uid, hit.file_uid])
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-muted-foreground">{hit.where ?? hit.title} · {hitWhenWords(hit.instant, (iso) => formatWhen(iso, zone))}{hit.folder ? ` · in ${hit.folder}` : ""}</p>
      <p className="break-words"><HitWords hit={hit} full /></p>
      {hit.masked && hit.record_uid && hit.field_path && (
        <div className="flex flex-col items-start gap-1">
          {shown != null ? (
            <p className="rounded-md border px-2 py-1 font-mono text-sm">{shown}</p>
          ) : (
            <Button variant="outline" size="sm" onClick={() => revealValue(caseId, hit.record_uid!, hit.field_path!, hit.value_index ?? 0).then((r: { value?: string }) => setShown(r.value ?? "")).catch((e) => setErr(failureText(e, "The value could not be revealed.")))}>
              Reveal (logged)
            </Button>
          )}
          <p className="text-xs text-muted-foreground">A hidden value is shown only when you reveal it, and each reveal is logged with your name.</p>
          {err && <p role="alert" className="text-xs">{err}</p>}
        </div>
      )}
    </div>
  )
}

function NextSteps({ caseId, steps, q, exact, stepScope, waiting }: { caseId: string; steps: NextStep[]; q: string; exact: boolean; stepScope: StepScope; waiting: string[] }) {
  const [saved, setSaved] = useState<string | null>(null)
  const [saveErr, setSaveErr] = useState<string | null>(null)
  if (!steps.length && !waiting.length) return null
  return (
    <section aria-label="Next steps" className="mx-5 mt-4 rounded-lg border bg-card">
      <h2 className="border-b px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Next steps</h2>
      <ol className="divide-y">
        {steps.map((s) => (
          <li key={s.id} className="flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 gap-3">
              <span className="mt-0.5 text-sm font-semibold tabular-nums text-muted-foreground">{s.rank}</span>
              <div className="min-w-0">
                <p className="text-sm font-semibold">{s.title}</p>
                <p className="text-sm text-muted-foreground">{s.why}</p>
              </div>
            </div>
            {s.id === "keyword_list" ? (
              saved ? (
                <Link className="shrink-0 text-sm font-medium text-foreground underline underline-offset-2 hover:no-underline" to={stepPath(caseId, s, stepScope, exact)}>{saved}</Link>
              ) : (
                <Button variant="outline" size="sm" className="shrink-0" onClick={() => saveKeywordList(caseId, q, splitTerms(q), exact).then(() => setSaved("Saved: open the keyword lists")).catch((e) => setSaveErr(failureText(e, "The keyword list could not be saved.")))}>
                  Save as a keyword list
                </Button>
              )
            ) : (
              <Button asChild variant="outline" size="sm" className="shrink-0">
                <Link to={stepPath(caseId, s, stepScope, exact)}>{stepButton(s)}</Link>
              </Button>
            )}
          </li>
        ))}
        {waiting.map((w) => <li key={w} className="px-3 py-2 text-xs text-muted-foreground" role="status">{w}</li>)}
      </ol>
      {saveErr && <p role="alert" className="px-3 pb-2 text-xs">{saveErr}</p>}
    </section>
  )
}

function stepButton(s: NextStep): ReactNode {
  switch (s.open.screen) {
    case "person": return "Open the person"
    case "conversations": return "Open them"
    case "corroborate": return "See them"
    case "timeline": return "Open the timeline"
    case "ask": return "Ask"
    case "phones": return "See the phones"
    default: return "Open"
  }
}
