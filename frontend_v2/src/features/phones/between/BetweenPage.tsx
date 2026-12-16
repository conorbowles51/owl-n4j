import { useQuery } from "@tanstack/react-query"
import { useEffect, useMemo, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { ExportDialog } from "@/features/conversations/ExportDialog"
import { failureText, freezeSelection, type StreamFilter } from "@/features/phones/api"
import { liveCollectClient } from "@/features/phones/collect.api"
import { formatDateSpan, formatDayLong, PhonePageHeader, PhoneTag, ReadByLoupe, useCasePhoneTags, useViewZone, withResponseTags, type TaggedPhone } from "@/features/phones/common"
import { dayOf, formatRowTime } from "@/lib/evidence-time"
import { useCollectTargets } from "@/features/phones/hooks/use-collect"
import { AddToMenu } from "@/features/phones/ui/AddToMenu"
import { cn } from "@/lib/cn"
import { NextSteps } from "../person/parts"
import { betweenChoicesQuery, personAcrossQuery, type BetweenChoices, type NextStep, type OnlyList, type PersonAcross, type PersonRecord } from "../person/person-api"
import { fmt, plural } from "../person/screen-lib"

const PAGE = 200
const list = (v: string | null) => (v ? v.split(",").filter(Boolean) : [])
const same = (a: string[], b: string[]) => a.length === b.length && a.every((k) => b.includes(k))

/**
 * Between two people, across phones (pd-search, headless/phones-design/designs/Between.dc.html): "Between [A] and
 * [B] on [phones]". Opened alone it shows the picker with each phone's owner to start from, never a blank page; with
 * a first person, who they are most in touch with, so the second choice is one click. Their messages and calls read
 * as one chat, each shown once with the phones that hold it; beside it what differs between the phones, each count
 * opening its messages; then ranked next steps and the PDF export. Every count is the server's (person_across).
 */
export function BetweenPage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  // the person page's own names (people, with) open here too, so its old links keep their people
  const a = list(params.get("a") ?? params.get("people"))
  const b = list(params.get("b") ?? params.get("with"))
  const phones = list(params.get("phones"))
  const only = (params.get("only") as OnlyList | null) || null
  const offset = Number(params.get("offset") ?? 0) || 0
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    next.delete("people")
    next.delete("with")
    if (!next.has("a") && a.length) next.set("a", a.join(","))
    if (!next.has("b") && b.length) next.set("b", b.join(","))
    for (const [k, v] of Object.entries(patch)) if (v) next.set(k, v); else next.delete(k)
    setParams(next)
  }
  const tags = useCasePhoneTags(caseId)
  const [exporting, setExporting] = useState(false)
  const choices = useQuery({ ...betweenChoicesQuery(caseId, a, phones), enabled: !!caseId, retry: false, staleTime: 60_000, placeholderData: (prev) => prev })
  // two phones chosen on the Phones list (pd-list): each phone's owner is a side
  const owners = choices.data?.owners
  useEffect(() => {
    if (a.length || phones.length !== 2 || !owners) return
    const [x, y] = phones.map((e) => owners.find((o) => o.extraction_id === e))
    if (!x?.keys.length) return
    const next = new URLSearchParams(params)
    next.set("a", x.keys.join(","))
    if (y?.keys.length && !same(x.keys, y.keys)) next.set("b", y.keys.join(","))
    setParams(next, { replace: true })
  }, [a.length, phones, owners, params, setParams])
  const talk = useQuery({
    ...personAcrossQuery({ caseId, people: a, phones, withPeople: b, only, offset, limit: PAGE }),
    enabled: !!caseId && a.length > 0,
    retry: false,
  })

  return (
    <div className="flex min-h-full flex-col bg-background text-foreground" data-testid="phone-between">
      <h1 className="sr-only">Between two people</h1>
      <PhonePageHeader caseId={caseId} page="Between two people" />
      <Picker caseId={caseId} a={a} b={b} phones={phones} choices={choices.data ?? null} choicesError={choices.isError ? failureText(choices.error, "The people to choose from could not be read.") : null} talk={talk.data ?? null} set={set} tags={tags.byId} exporting={exporting} setExporting={setExporting} />
      {!a.length ? (
        <p className="px-6 py-6 text-sm text-muted-foreground">
          Choose the first person above, or start from a phone's owner. Every message and call between them and the second person, on every phone, then reads as one chat.
        </p>
      ) : talk.isLoading ? (
        <p role="status" className="px-6 py-6 text-sm">Reading their messages and calls on every phone</p>
      ) : talk.isError || !talk.data ? (
        <div role="alert" className="flex flex-col items-start gap-2 px-6 py-6 text-sm">
          <p>{failureText(talk.error, "Their messages could not be read.")} Choose fewer phones, or try again.</p>
          <Button variant="outline" size="sm" onClick={() => talk.refetch()}>Try again</Button>
        </div>
      ) : (
        <Conversation caseId={caseId} d={talk.data} only={only} offset={offset} set={set} tags={withResponseTags(tags.byId, talk.data.phones)} onExport={() => setExporting(true)} />
      )}
    </div>
  )
}

function Picker({ caseId, a, b, phones, choices, choicesError, talk, set, tags, exporting, setExporting }: {
  caseId: string; a: string[]; b: string[]; phones: string[]; choices: BetweenChoices | null; choicesError: string | null
  talk: PersonAcross | null; set: (p: Record<string, string | null>) => void; tags: Map<string, TaggedPhone>
  exporting: boolean; setExporting: (v: boolean) => void
}) {
  const caseQuery = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQuery.data)
  const people = useMemo(() => {
    const out: { keys: string[]; name: string; note?: string }[] = []
    const add = (keys: string[], name: string, note?: string) => {
      if (keys.length && !out.some((p) => same(p.keys, keys))) out.push({ keys, name, note })
    }
    for (const o of choices?.owners ?? []) if (o.name) add(o.keys, o.name, `owner of ${tags.get(o.extraction_id)?.tag ?? o.phone}`)
    for (const p of choices?.people ?? []) add(p.keys, p.name)
    return out
  }, [choices, tags])
  const firstName = choices?.first?.name ?? talk?.person.name ?? null
  const secondName = talk?.with?.name ?? null
  const aValue = a.join(",")
  const bValue = b.join(",")
  const optionsA = [...people]
  if (a.length && !optionsA.some((p) => same(p.keys, a))) optionsA.unshift({ keys: a, name: firstName ?? "The chosen person" })
  const optionsB = [...(choices?.often ?? []).map((o) => ({ keys: o.keys, name: o.name, note: `${fmt(o.n)} messages and calls` })), ...people].filter((p) => !same(p.keys, a))
  const seenB: string[][] = []
  const uniqueB = optionsB.filter((p) => (seenB.some((k) => same(k, p.keys)) ? false : (seenB.push(p.keys), true)))
  if (b.length && !uniqueB.some((p) => same(p.keys, b))) uniqueB.unshift({ keys: b, name: secondName ?? "The chosen person", note: undefined })
  const holding = talk ? talk.phones.filter((p) => p.messages + p.calls > 0).map((p) => p.extraction_id) : []
  const all = choices?.phones ?? talk?.phones.map((p) => p.extraction_id) ?? []
  const tagOf = (id: string) => tags.get(id)?.tag ?? "a phone"
  const scopeChoices = [
    { value: "", label: "every phone" },
    ...(holding.length > 1 && holding.length < all.length ? [{ value: holding.join(","), label: `${holding.map(tagOf).join(" and ")} only` }] : []),
    ...all.map((e) => ({ value: e, label: `${tags.get(e)?.shortName ?? tagOf(e)} only` })),
  ]
  const phonesValue = phones.join(",")
  if (phonesValue && !scopeChoices.some((c) => c.value === phonesValue)) scopeChoices.push({ value: phonesValue, label: `${phones.map(tagOf).join(" and ")} only` })
  const filter: StreamFilter | null = talk ? {
    case_id: caseId, phones: talk.phones.map((p) => p.extraction_id), kinds: ["message", "call"], expand_person_identities: true,
    ...(b.length ? { participants: [talk.person.keys[0], talk.with?.keys[0] ?? b[0]], participant_mode: "between" as const } : { participants: talk.person.keys, participant_mode: "any" as const }),
  } : null
  const words = talk ? (talk.with ? `${talk.person.name} and ${talk.with.name} on ${plural(talk.phones.length, "phone", "phones")}` : `${talk.person.name} on ${plural(talk.phones.length, "phone", "phones")}`) : ""
  const sel = "h-9 max-w-[16rem] rounded-lg border bg-card px-2.5 text-base font-semibold"

  return (
    <header className="flex flex-col gap-2.5 border-b px-4 pb-3 pt-3.5 md:px-6">
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="text-xl font-bold">Between</span>
        <label htmlFor="between-a" className="sr-only">First person</label>
        <select id="between-a" className={sel} value={aValue} onChange={(e) => set({ a: e.target.value || null, b: null, only: null, offset: null })}>
          <option value="">choose a person</option>
          {optionsA.map((p) => <option key={p.keys.join(",")} value={p.keys.join(",")}>{p.name}{p.note ? ` (${p.note})` : ""}</option>)}
        </select>
        <span className="text-xl font-bold">and</span>
        <label htmlFor="between-b" className="sr-only">Second person</label>
        <select id="between-b" className={sel} value={bValue} disabled={!a.length} onChange={(e) => set({ b: e.target.value || null, only: null, offset: null })}>
          <option value="">anyone</option>
          {uniqueB.map((p) => <option key={p.keys.join(",")} value={p.keys.join(",")}>{p.name}{p.note ? ` (${p.note})` : ""}</option>)}
        </select>
        <span className="text-xl font-bold">on</span>
        <label htmlFor="between-phones" className="sr-only">Phones</label>
        <select id="between-phones" className={sel} value={phonesValue} onChange={(e) => set({ phones: e.target.value || null, only: null, offset: null })}>
          {scopeChoices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </select>
        <span className="flex-1" />
        <Button variant="outline" size="sm" onClick={() => setExporting(true)} disabled={!talk || talk.contacts_total === 0} disabledReason={a.length ? "There is nothing between them to export." : "Choose a person first."}>
          Export as PDF
        </Button>
        {filter && talk && talk.contacts_total > 0 && <AddConversation caseId={caseId} filter={filter} words={words} canEdit={canEdit} />}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground" aria-label="Quick choices">
        {choicesError ? (
          <span role="alert">{choicesError}</span>
        ) : !choices ? (
          <span role="status">Finding the people on these phones</span>
        ) : a.length ? (
          choices.often.length ? (
            <>
              <span>{firstName ?? "They"} {choices.often.length ? "is most in touch with" : ""}</span>
              {choices.often.map((o) => (
                <button key={o.keys.join(",")} type="button" aria-pressed={same(o.keys, b)} title={`${plural(o.messages, "message", "messages")} and ${plural(o.calls, "call", "calls")}`}
                  className={cn("inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-[13px] font-medium", same(o.keys, b) ? "border-ring bg-accent text-foreground" : "bg-card text-foreground hover:bg-accent")}
                  onClick={() => set({ b: o.keys.join(","), only: null, offset: null })}>
                  {o.name} <span className="font-mono text-[11px] text-muted-foreground">{fmt(o.n)}</span>
                </button>
              ))}
            </>
          ) : (
            <span>{firstName ?? "This person"} has no message or call with anyone else on these phones.</span>
          )
        ) : choices.owners.some((o) => o.name) ? (
          <>
            <span>Start from a phone's owner:</span>
            {choices.owners.filter((o) => o.name).map((o) => (
              <button key={o.extraction_id} type="button" className="inline-flex min-h-8 items-center gap-1.5 rounded-full border bg-card px-3 text-[13px] font-medium text-foreground hover:bg-accent"
                onClick={() => set({ a: o.keys.join(","), b: null, only: null, offset: null })}>
                {o.name} <span className="text-[11px] text-muted-foreground">{tags.get(o.extraction_id)?.tag ?? ""}</span>
              </button>
            ))}
          </>
        ) : (
          <span>No phone in this case has a known owner yet. Choose a person from the list.</span>
        )}
      </div>
      {exporting && filter && <ExportDialog caseId={caseId} filter={filter} words={words} open={exporting} onOpenChange={setExporting} />}
    </header>
  )
}

/** "Add to the case": the conversation as one saved selection, made when asked (a click), then Add to. */
function AddConversation({ caseId, filter, words, canEdit }: { caseId: string; filter: StreamFilter; words: string; canEdit: boolean }) {
  const [asked, setAsked] = useState(false)
  const collect = useCollectTargets(caseId)
  const frozen = useQuery({ queryKey: ["phone-between-selection", filter], queryFn: () => freezeSelection(filter, `Between ${words}`), enabled: asked && canEdit, staleTime: Infinity, retry: false })
  if (!canEdit) return <Button size="sm" disabled disabledReason="A case member who can edit can add.">Add to the case</Button>
  if (!asked) return <Button size="sm" onClick={() => setAsked(true)}>Add to the case</Button>
  if (frozen.isError) return <span role="alert" className="text-xs">{failureText(frozen.error, "The conversation could not be kept for adding.")}</span>
  if (!frozen.data) return <span role="status" className="text-xs text-muted-foreground">Keeping these messages to add</span>
  return (
    <AddToMenu
      caseId={caseId}
      links={[{ target_type: "phone_selection", target_id: frozen.data.id, label: frozen.data.words, source_anchor: { origin: "between" } }]}
      noun="conversation"
      targets={collect.data ?? []}
      client={liveCollectClient}
      origin="Added from Between two people"
      label="Add to the case"
      corroborate={false}
      keys={false}
    />
  )
}

function Conversation({ caseId, d, only, offset, set, tags, onExport }: {
  caseId: string; d: PersonAcross; only: OnlyList | null; offset: number
  set: (p: Record<string, string | null>) => void; tags: Map<string, TaggedPhone>; onExport: () => void
}) {
  const zone = useViewZone(caseId).zone
  const tagOf = (id: string) => tags.get(id)?.tag ?? d.phones.find((p) => p.extraction_id === id)?.label ?? "a phone"
  const holding = d.phones.filter((p) => p.messages + p.calls > 0)
  const s = d.summary
  const other = d.with?.name ?? "the people they wrote to"
  const differs = differenceCards(d, tagOf, caseId)
  const onlyCard = differs.find((c) => c.only === only)
  const act = (st: NextStep): { to?: string; onClick?: () => void } => {
    if (st.filter) return { onClick: () => set({ only: st.filter!, offset: null }) }
    if (st.code === "compare" && st.phones) return { onClick: () => set({ phones: st.phones!.join(","), only: null, offset: null }) }
    if (st.code === "export") return { onClick: onExport }
    if (st.href) return { to: `/cases/${encodeURIComponent(caseId)}/${st.href}` }
    return {}
  }
  const items = useMemo(() => withDays(d.records, zone), [d.records, zone])
  return (
    <>
      <div className="flex min-h-0 flex-1 flex-wrap">
        <section aria-label={`Every message and call between ${d.person.name} and ${other}`} className="flex min-w-0 flex-[999_1_520px] flex-col">
          <div className="flex flex-wrap justify-between gap-2.5 border-b px-6 py-2.5 text-[13px] text-muted-foreground">
            <span>
              <span className="font-semibold text-foreground">{plural(s.messages, "message", "messages")} and {plural(s.calls, "call", "calls")}</span>
              {s.first && s.last ? `, ${formatDateSpan(s.first, s.last, zone)}` : ""}
              {holding.length ? `, on ${holding.map((p) => tagOf(p.extraction_id)).join(" and ")}` : ""}
              {s.no_time ? `; ${plural(s.no_time, "has", "have")} no time` : ""}
            </span>
            <span>Shown once when several phones hold it. {d.person.name} left, {d.with?.name ?? "everyone else"} right.</span>
          </div>
          {!!d.pending_joins && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-status-warning-soft px-6 py-2 text-[13px]" role="note" data-testid="pending-joins">
              <span>
                {d.pending_joins === 1 ? "1 suggestion" : `${fmt(d.pending_joins)} suggestions`} that another number, name or account is {d.person.name} or {d.with?.name ?? "the other person"} {d.pending_joins === 1 ? "waits" : "wait"} for a decision. Until someone decides, those contacts are not counted here.
              </span>
              <Link className="font-medium underline underline-offset-2" to={`/cases/${encodeURIComponent(caseId)}/phones/set-up`}>Decide in Set up</Link>
            </div>
          )}
          {only && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-card px-6 py-2 text-[13px]" role="status">
              <span>Showing {plural(d.records_total, "message or call", "messages and calls")}: {onlyCard?.title ?? "a list of what differs"}.</span>
              <button type="button" className="font-medium underline underline-offset-2" onClick={() => set({ only: null, offset: null })}>Show every message</button>
            </div>
          )}
          {d.contacts_total === 0 ? (
            <p className="px-6 py-6 text-sm text-muted-foreground">
              {d.with ? `No message or call between ${d.person.name} and ${d.with.name} is on ${plural(d.phones.length, "phone", "phones")} in scope. Choose someone else, or every phone.` : `No message or call with ${d.person.name} is on these phones.`}
            </p>
          ) : (
            <ol className="flex flex-col gap-2 px-7 py-3">
              {items.map((it) => it.day ? (
                <li key={`d-${it.day}`} className="my-1 self-center rounded-full border bg-card px-3 py-1 text-xs font-semibold">{it.day === "none" ? "No time recorded" : formatDayLong(it.day)}</li>
              ) : (
                <Bubble key={it.r!.row.event_uid} r={it.r!} left={isFirst(it.r!, d.person.keys)} zone={zone} tagOf={tagOf} tags={tags} />
              ))}
            </ol>
          )}
          {d.records_total > d.limit && (
            <div className="flex items-center gap-3 border-t px-6 py-2.5 text-[13px]">
              <span className="text-muted-foreground">Showing {fmt(offset + 1)} to {fmt(Math.min(offset + d.limit, d.records_total))} of {fmt(d.records_total)}</span>
              <Button variant="outline" size="sm" disabled={offset === 0} disabledReason="This is the first page." onClick={() => set({ offset: String(Math.max(0, offset - d.limit)) || null })}>Earlier</Button>
              <Button variant="outline" size="sm" disabled={offset + d.limit >= d.records_total} disabledReason="This is the last page." onClick={() => set({ offset: String(offset + d.limit) })}>Later</Button>
            </div>
          )}
        </section>
        <aside aria-label="What differs between the phones" className="flex w-full flex-col gap-3 border-t bg-card p-4 lg:w-auto lg:max-w-[400px] lg:flex-[1_1_340px] lg:border-l lg:border-t-0">
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">What differs between {holding.length > 1 ? holding.map((p) => tagOf(p.extraction_id)).join(" and ") : "the phones"}</h2>
          {differs.map((c) => c.href && c.n ? (
            <Link key={c.key} to={c.href} className="block rounded-xl border bg-background p-3 hover:border-ring">
              <span className="flex items-baseline justify-between gap-2"><span className="text-sm font-semibold">{c.title}</span><span className="font-mono text-sm">{fmt(c.n)}</span></span>
              <span className="mt-1 block text-xs leading-snug text-muted-foreground">{c.body}</span>
            </Link>
          ) : !c.n || !c.only ? (
            // no messages to show on the left, so the card is words, not a button that cannot be pressed
            <div key={c.key} className="block rounded-xl border bg-background p-3">
              <span className="flex items-baseline justify-between gap-2"><span className="text-sm font-semibold">{c.title}</span><span className="font-mono text-sm">{fmt(c.n)}</span></span>
              <span className="mt-1 block text-xs leading-snug text-muted-foreground">{c.body}</span>
            </div>
          ) : (
            <button key={c.key} type="button" aria-pressed={only != null && c.only === only}
              className={cn("block rounded-xl border bg-background p-3 text-left hover:border-ring", only != null && c.only === only && "border-ring")}
              onClick={() => c.only && set({ only: c.only, offset: null })}>
              <span className="flex items-baseline justify-between gap-2"><span className="text-sm font-semibold">{c.title}</span><span className="font-mono text-sm">{fmt(c.n)}</span></span>
              <span className="mt-1 block text-xs leading-snug text-muted-foreground">{c.body}</span>
            </button>
          ))}
          <p className="text-xs leading-snug text-muted-foreground">Each card shows those messages on the left. A difference is a lead to look into, not a finding.</p>
        </aside>
      </div>
      <div className="border-t px-4 py-3 md:px-6">
        <NextSteps steps={d.next_steps} intro="Most useful first, from what differs between the phones" act={act} />
      </div>
    </>
  )
}

function isFirst(r: PersonRecord, keys: string[]) {
  const from = r.row.from
  return !!from?.identity_key && keys.includes(from.identity_key)
}

function withDays(records: PersonRecord[], zone: string) {
  const out: { day?: string; r?: PersonRecord }[] = []
  let last: string | null = null
  for (const r of records) {
    const day = r.row.time.instant ? (dayOf(r.row.time.instant, zone) ?? "none") : "none"
    if (day !== last) {
      out.push({ day })
      last = day
    }
    out.push({ r })
  }
  return out
}

function Bubble({ r, left, zone, tagOf, tags }: { r: PersonRecord; left: boolean; zone: string; tagOf: (id: string) => string; tags: Map<string, TaggedPhone> }) {
  const row = r.row
  const kept = r.on.filter((e) => !r.deleted_on.includes(e))
  const notes: string[] = []
  if (r.deleted_on.length && kept.length) notes.push(`Deleted on ${r.deleted_on.map(tagOf).join(" and ")} and recovered; still on ${kept.map(tagOf).join(" and ")}`)
  else if (r.deleted_on.length) notes.push(`Deleted on ${r.deleted_on.map(tagOf).join(" and ")}, recovered from the phone`)
  if (r.missing.length) notes.push(`Not on ${r.missing.map((m) => tagOf(m.extraction_id)).join(" and ")}${r.missing.every((m) => m.not_recording) ? ", which was not recording then" : ""}`)
  if (r.diff.includes("clocks")) notes.push(`The phones' times differ by ${Math.round(r.spread_s)} seconds`)
  const text = row.kind === "call" ? (row.call?.words ?? "Call") : (row.body ?? row.subject ?? "(no text)")
  const tr = row.translation && row.translation.state === "done" && !row.translation.stale ? row.translation : null
  const english = tr ? (tr.corrected_text ?? tr.text) : null
  return (
    <li className={cn("flex flex-col", left ? "items-start" : "items-end")}>
      <div className={cn("max-w-[64%] rounded-xl border px-3 py-2", left ? "rounded-bl-sm bg-card" : "rounded-br-sm bg-muted", r.deleted_on.length > 0 && "border-dashed border-status-warning")}>
        <span className="block text-[11px] text-muted-foreground">{row.from?.name ?? (row.from?.is_owner ? "The phone's owner" : "Sender not recorded")} · {formatRowTime(row.time.instant, zone)}</span>
        <span className="block whitespace-pre-wrap break-words text-sm leading-snug">{text}</span>
        {english && (
          <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[13px] text-muted-foreground">
            <span><span className="font-medium text-foreground">English:</span> {english}</span>
            {tr?.corrected_text ? <span className="rounded border px-1 text-[11px] text-foreground">Corrected by a person</span> : <ReadByLoupe reading={{ state: tr?.origin?.confirmed ? "confirmed" : "not_checked", by: tr?.confirmed_by ?? null }} />}
          </span>
        )}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-1.5">
        {r.on.map((e) => {
          const t = tags.get(e)
          return t ? <PhoneTag key={e} phone={t} tagOnly title={t.shortName} /> : <span key={e} className="text-[11px]">{tagOf(e)}</span>
        })}
        {notes.map((n) => <span key={n} className="text-[11px] text-status-warning">{n}</span>)}
      </div>
    </li>
  )
}

interface Card { key: string; title: string; n: number; body: string; only: OnlyList | null; href?: string }

/** The design's cards: deleted on one phone and kept on another; for each phone, the contacts missing from it; the
 * clocks. Each opens its messages on the left (``only``). */
function differenceCards(d: PersonAcross, tagOf: (id: string) => string, caseId: string): Card[] {
  const by = Object.fromEntries(d.differs.map((x) => [x.code, x]))
  const out: Card[] = []
  if (by.deleted) out.push({ key: "deleted", title: "Deleted on one phone, kept on another", n: by.deleted.n, body: by.deleted.body, only: "deleted" })
  const miss = by.missing
  if (miss) {
    const per = Object.entries(miss.by_phone ?? {}).filter(([, v]) => v > 0)
    if (!per.length) out.push({ key: "missing", title: "On one phone only", n: 0, body: miss.body, only: null })
    for (const [e, v] of per) {
      const rec = miss.explained_by_phone?.[e] ?? 0
      out.push({
        key: `missing-${e}`, title: `Not on ${tagOf(e)}`, n: v, only: `missing_from:${e}`,
        body: `${tagOf(e)}'s owner took part, and ${tagOf(e)} holds no trace of ${v === 1 ? "it" : "them"}, not even deleted. ${rec ? `${fmt(rec)} fall where ${tagOf(e)} was not recording.` : `None falls where ${tagOf(e)} was not recording.`}`,
      })
    }
  }
  if (by.clocks) out.push({ key: "clocks", title: "Clocks disagree", n: by.clocks.n, body: by.clocks.body, only: "clocks" })
  if (by.names && by.names.n) out.push({ key: "names", title: "Saved under different names", n: by.names.n, body: `${by.names.body} Review the names to say whether they are one person.`, only: null, href: `/cases/${encodeURIComponent(caseId)}/phone-review` })
  return out
}
