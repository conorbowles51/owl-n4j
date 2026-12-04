import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { liveCollectClient } from "../collect.api"
import { PhonePageHeader, PhoneTag, ReadByLoupe, formatDate, formatWhen, useCasePhoneTags, useViewZone, type TaggedPhone } from "../common"
import { useCollectTargets } from "../hooks/use-collect"
import { AddToMenu } from "../ui/AddToMenu"
import { useUrlScope } from "../ui/use-phone-scope"
import { mentionsAPI, refPath, type Mention, type MentionCheckAnswer, type MentionList, type MentionTopic } from "./api"
import { HowChecked } from "./HowChecked"
import { isRead, isRunning, listWords, markerOf, mentionsCsv, readingSentence } from "./mentions-words"
import { forgetMentionMarks } from "./marks-store"

/**
 * Screen 17, "What people said, checked against the case" (pd-mentions): one sentence on what was read, on which
 * phones, where and at what cost, then filters by topic and by what the check found (each count the length of the
 * list it opens, from the server), then one row per mention: what was said with the words marked (and its English),
 * what Loupe read in it with the "Read by Loupe" marker, and what was found elsewhere with a link to its source. A
 * match stays a lead until a person confirms it; exports carry the same marker. A link with ``mention`` or ``record``
 * lands on that mention's row.
 */

const PAGE = 100

const CHECK_TONE: Record<MentionCheckAnswer, { pill: string; dot: string }> = {
  supported: { pill: "border-status-success/40 bg-status-success-soft text-status-success", dot: "bg-status-success" },
  contradicted: { pill: "border-status-error/40 bg-status-error-soft text-status-error", dot: "bg-status-error" },
  nothing: { pill: "border-border bg-muted text-muted-foreground", dot: "bg-muted-foreground" },
  not_checked: { pill: "border-status-warning/40 bg-status-warning-soft text-status-warning", dot: "bg-status-warning" },
}

function Marked({ m }: { m: Mention }) {
  const body = m.body || m.phrase
  if (body.slice(m.start, m.end) !== m.phrase) return <span>{body}</span>
  return (
    <span>
      {body.slice(0, m.start)}
      <mark className="rounded bg-status-warning-soft px-0.5 text-foreground">{m.phrase}</mark>
      {body.slice(m.end)}
    </span>
  )
}

export default function MentionsPage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const qc = useQueryClient()
  const { scope } = useUrlScope(caseId, { restore: true })
  const tags = useCasePhoneTags(caseId)
  const { zone, caseZone } = useViewZone(caseId)
  const chosen = scope.phones.map((p) => p.id)
  const topic = (params.get("topic") as MentionTopic | null) || null
  const check = (params.get("check") as MentionCheckAnswer | null) || null
  const focus = params.get("mention")
  const record = params.get("record")
  const [offset, setOffset] = useState(0)
  const list = useQuery({
    queryKey: ["phone-mentions", caseId, chosen.join(","), topic, check, focus, record, offset],
    queryFn: () => mentionsAPI.list(caseId, { phones: chosen, topic, check, focus, record, limit: PAGE, offset }),
    enabled: !!caseId,
    placeholderData: keepPreviousData, // the filters and rows stay in place while the next filter loads
    refetchInterval: (q) => ((q.state.data as MentionList | undefined)?.phones.some(isRunning) ? 4000 : false),
  })
  const tagOf = (id: string): TaggedPhone | undefined => tags.byId.get(id)
  const tagWords = (id: string) => tagOf(id)?.tag ?? "a phone"
  const set = (k: string, v: string | null) => {
    setOffset(0)
    setParams((p) => {
      const n = new URLSearchParams(p)
      if (v) n.set(k, v)
      else n.delete(k)
      return n
    })
  }
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["phone-mentions", caseId] })
    void qc.invalidateQueries({ queryKey: ["phone-mention", caseId] })
    forgetMentionMarks(caseId)
  }
  const read = useMutation({
    mutationFn: async (phones: string[]) => {
      for (const p of phones) await mentionsAPI.start(caseId, p, "rules")
    },
    onSettled: refresh,
  })
  const [exporting, setExporting] = useState<string | null>(null)
  const [whole, setWhole] = useState(false)
  const exportAll = async () => {
    setExporting("Gathering the mentions…")
    try {
      const all: Mention[] = []
      for (let off = 0; ; off += 500) {
        const page = await mentionsAPI.list(caseId, { phones: chosen, topic, check, limit: 500, offset: off })
        all.push(...page.mentions)
        if (off + 500 >= page.total) break
      }
      const blob = new Blob([mentionsCsv(all, caseZone, tagWords)], { type: "text/csv" })
      const a = document.createElement("a")
      a.href = URL.createObjectURL(blob)
      a.download = "what-people-said.csv"
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      setExporting(null)
    } catch (e) {
      setExporting(e instanceof Error ? `The list could not be made: ${e.message}` : "The list could not be made. Try again.")
    }
  }
  const data = list.data
  const exportButton = (
    <Button size="sm" variant="outline" disabled={!data?.total || (!!exporting && exporting.startsWith("Gathering"))} disabledReason="Nothing to export with these filters" onClick={() => void exportAll()}>
      Export the list
    </Button>
  )
  const sentence = data ? readingSentence(data, tagWords) : null
  const focused = data?.focus ?? null
  const focusRef = useRef<HTMLLIElement | null>(null)
  useEffect(() => {
    if (focused) focusRef.current?.scrollIntoView({ block: "center" })
  }, [focused])

  return (
    <div className="flex min-h-full flex-col bg-background text-foreground">
      <PhonePageHeader
        caseId={caseId}
        page="What people said"
        actions={<span className="hidden md:inline-flex">{exportButton}</span>}
      />
      <header className="flex min-w-0 flex-col gap-2 border-b px-4 pb-2 pt-2.5 md:px-7">
        <div>
          <h1 className="text-xl font-bold md:text-2xl">What people said, checked against the case</h1>
          {sentence && (
            <p className={cn("mt-1 text-sm text-muted-foreground", !whole && "line-clamp-3 md:line-clamp-none")} data-testid="reading-sentence">
              {sentence.text}{" "}
              {(sentence.unread.length > 0 || sentence.stopped.length > 0) && (
                <Button size="sm" variant="outline" className="ml-1 h-7 align-baseline" disabled={read.isPending}
                  title={sentence.unread.length ? `Reads ${listWords(sentence.unread.map((p) => tagWords(p.phone)))} on this server, at no charge` : undefined}
                  onClick={() => read.mutate([...sentence.stopped, ...sentence.unread].map((p) => p.phone))}>
                  {sentence.unread.length > 3 ? `Read the ${sentence.unread.length} phones (no charge)` : sentence.unread.length ? `Read ${sentence.unreadWords} (no charge)` : "Carry on reading"}
                </Button>
              )}
            </p>
          )}
          {!whole && <button type="button" className="text-xs underline underline-offset-2 md:hidden" onClick={() => setWhole(true)}>Show all of it</button>}
          {read.isError && <p role="alert" className="mt-1 text-sm">{read.error instanceof Error ? read.error.message : "The reading could not start. Try again."}</p>}
          {exporting && !exporting.startsWith("Gathering") && <p role="alert" className="mt-1 text-sm">{exporting}</p>}
        </div>
        {data && (
          <div className="-mx-4 flex items-center gap-x-2 gap-y-1.5 overflow-x-auto px-4 pb-0.5 md:-mx-7 md:flex-wrap md:overflow-visible md:px-7" role="group" aria-label="Filters">
            <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">About</span>
            {data.topics.map((t) => (
              <Chip key={t.topic} on={topic === t.topic} n={t.n} onClick={() => set("topic", topic === t.topic ? null : t.topic)}>{t.label}</Chip>
            ))}
            <span className="flex shrink-0 items-center gap-2 md:ml-2">
              <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Checked</span>
              {data.checks.map((c) => (
                <Chip key={c.check} on={check === c.check} n={c.n} onClick={() => set("check", check === c.check ? null : c.check)}>
                  <span className={cn("size-2 rounded-full", CHECK_TONE[c.check].dot)} aria-hidden />{c.label}
                </Chip>
              ))}
            </span>
          </div>
        )}
      </header>

      {list.isError && <p role="alert" className="px-7 py-4 text-sm">The mentions could not be loaded. Reload the page; if it happens again, tell the person who looks after Loupe.</p>}
      {list.isLoading && <p className="px-7 py-4 text-sm text-muted-foreground">Loading the mentions…</p>}

      {data && (
        <section aria-label="Mentions" className="min-w-0">
          <div className="hidden gap-[18px] border-b px-7 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground lg:grid lg:grid-cols-[2.1fr_1.5fr_2.2fr_190px]">
            <span>What was said</span><span>What Loupe read in it</span><span title={data.how.map((h) => `${h.label}: ${h.how}`).join("\n")}>Found elsewhere in the case</span><span />
          </div>
          {!data.mentions.length && <EmptyList data={data} filtered={!!(topic || check)} onClear={() => { setOffset(0); setParams((p) => { const n = new URLSearchParams(p); n.delete("topic"); n.delete("check"); return n }) }} />}
          <ul>
            {data.mentions.map((m) => (
              <li key={m.id} ref={m.id === focused ? focusRef : undefined} data-mention={m.id}>
                <Row caseId={caseId} m={m} zone={zone} focused={m.id === focused} tagOf={tagOf} onChanged={refresh} />
              </li>
            ))}
          </ul>
          {data.total > PAGE && (
            <div className="flex flex-wrap items-center gap-3 border-b px-7 py-3 text-sm text-muted-foreground">
              <span>Mentions {(offset + 1).toLocaleString("en-US")} to {Math.min(offset + PAGE, data.total).toLocaleString("en-US")} of {data.total.toLocaleString("en-US")}.</span>
              <Button size="sm" variant="outline" disabled={offset === 0} disabledReason="These are the first" onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous {PAGE}</Button>
              <Button size="sm" variant="outline" disabled={offset + PAGE >= data.total} disabledReason="These are the last" onClick={() => setOffset(offset + PAGE)}>Next {PAGE}</Button>
            </div>
          )}
        </section>
      )}
      <div className="px-4 pt-3 md:hidden">{exportButton}</div>
      <p className="px-4 py-2.5 text-xs leading-relaxed text-muted-foreground md:px-7">
        A match is a lead, not a finding. It becomes part of the case only when a person confirms it, and it keeps “Read by Loupe” on it wherever it goes, exports included.
      </p>
    </div>
  )
}

function Chip({ on, n, onClick, children }: { on: boolean; n: number; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={cn("inline-flex h-[30px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-[13px] font-medium", on ? "border-primary/60 bg-accent text-foreground" : "bg-card text-foreground/90 hover:bg-accent/60")}>
      {children}{" "}
      <span className="font-mono text-xs text-muted-foreground">{n.toLocaleString("en-US")}</span>
    </button>
  )
}

function Row({ caseId, m, zone, focused, tagOf, onChanged }: { caseId: string; m: Mention; zone: string; focused: boolean; tagOf: (id: string) => TaggedPhone | undefined; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  const [setAside, setSetAside] = useState(false)
  const decide = useMutation({
    mutationFn: (action: "confirm" | "reject" | "restore" | "not_same") => mentionsAPI.decide(caseId, m.id, { action }),
    onSuccess: (_d, action) => { setSetAside(action === "reject"); if (action !== "reject") onChanged() },
  })
  const recheck = useMutation({ mutationFn: () => mentionsAPI.recheck(caseId, m.id), onSuccess: onChanged })
  const detail = useQuery({ queryKey: ["phone-mention", caseId, m.id], queryFn: () => mentionsAPI.detail(caseId, m.id), enabled: open })
  const phones = [m.phone, ...m.copies.map((c) => c.phone).filter((p) => p !== m.phone)].filter((p, i, a) => a.indexOf(p) === i)
  const found = m.found
  const to = found?.ref ? refPath(caseId, found.ref) : null
  const notSame = m.match?.decision === "not_same"
  const confirmed = m.match?.decision === "confirmed" || m.state === "confirmed"
  if (setAside) {
    return (
      <div className="flex flex-wrap items-center gap-3 border-b px-7 py-3 text-sm text-muted-foreground">
        <span>“{m.phrase}” is set aside as not relevant. It stays on record and leaves this list.</span>
        <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => { decide.mutate("restore"); setSetAside(false) }}>Undo</Button>
        <Button size="sm" variant="ghost" onClick={onChanged}>Done</Button>
      </div>
    )
  }
  return (
    <div className={cn("border-b", focused && "bg-accent/50 ring-2 ring-inset ring-primary/50")}>
      <div className="grid grid-cols-1 gap-x-[18px] gap-y-3 px-4 py-3.5 md:px-7 lg:grid-cols-[2.1fr_1.5fr_2.2fr_190px]">
        <div className="min-w-0">
          <p className="text-[15px] leading-relaxed">“<Marked m={m} />”</p>
          {m.english && (
            <p className="mt-0.5 text-[13px] text-foreground/80">
              English: {m.english.text}{" "}
              <span className="text-xs text-muted-foreground">{m.english.corrected_by ? `(corrected by ${m.english.corrected_by})` : "(machine translation)"}</span>
            </p>
          )}
          <p className="mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-muted-foreground">
            {phones.map((p) => { const t = tagOf(p); return t ? <PhoneTag key={p} phone={t} tagOnly className="text-xs" /> : null })}
            <span>{m.from ?? "Unknown sender"}{m.to.length ? ` → ${m.to.join(", ")}` : ""} · {formatWhen(m.at, zone)}</span>
          </p>
        </div>
        <div className="min-w-0">
          <p className="text-sm leading-relaxed">{m.read_text}</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <ReadByLoupe reading={markerOf(m, zone)} />
            {m.state === "corrected" && <span className="text-xs text-muted-foreground">Corrected by {m.decided_by}; Loupe’s reading is kept.</span>}
          </div>
        </div>
        <div className="min-w-0">
          <span className={cn("inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold", CHECK_TONE[m.check].pill)}>{m.check_label}</span>
          {notSame && <p className="mt-1.5 text-[13px]">Not the same, said {m.match!.by}. Loupe’s match is kept below.</p>}
          <p className={cn("mt-1.5 text-[13px] leading-relaxed text-foreground/85", notSame && "text-muted-foreground line-through")}>
            {found ? <><span className="font-semibold">{found.source_label}:</span> {found.text}</> : m.check === "not_checked" ? "Not looked for yet." : m.why}
          </p>
          {found?.ref && (to
            ? <Link to={to} className="mt-1 inline-block text-xs underline underline-offset-2">Open {found.ref_label ?? "the record"}</Link>
            : <span className="mt-1 inline-block text-xs text-muted-foreground">{found.ref_label}</span>)}
          {confirmed && m.match?.decision === "confirmed" && <p className="mt-1 text-xs text-muted-foreground">Match confirmed by {m.match.by}.</p>}
        </div>
        <div className="flex flex-col items-stretch gap-1.5">
          <Actions caseId={caseId} m={m} confirmed={confirmed} notSame={notSame} busy={decide.isPending || recheck.isPending}
            onDecide={(a) => decide.mutate(a)} onRecheck={() => recheck.mutate()} />
          <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "Close" : "How it was checked"}</Button>
        </div>
      </div>
      {(decide.isError || recheck.isError) && <p role="alert" className="px-7 pb-2 text-xs">This could not be saved. Nothing changed. Try again.</p>}
      {open && (
        <div className="border-t bg-panel px-4 py-4 md:px-7">
          {detail.data ? <HowChecked caseId={caseId} d={detail.data} zone={zone} onChanged={onChanged} />
            : detail.isError ? <p role="alert" className="text-sm">This mention could not be opened. It may have been read again; reload the page.</p>
              : <p className="text-sm text-muted-foreground">Checking the mention against the case…</p>}
        </div>
      )}
    </div>
  )
}

function Actions({ caseId, m, confirmed, notSame, busy, onDecide, onRecheck }: {
  caseId: string; m: Mention; confirmed: boolean; notSame: boolean; busy: boolean
  onDecide: (a: "confirm" | "reject" | "restore" | "not_same") => void; onRecheck: () => void
}) {
  if (confirmed || notSame) {
    return (
      <>
        {confirmed && <AddToCase caseId={caseId} m={m} />}
        <Button size="sm" variant="outline" disabled={busy} onClick={() => onDecide("restore")}>Undo</Button>
      </>
    )
  }
  const notRelevant = <Button size="sm" variant="outline" disabled={busy} onClick={() => onDecide("reject")}>Not relevant</Button>
  switch (m.check) {
    case "supported":
      return (
        <>
          <Button size="sm" variant="primary" disabled={busy} onClick={() => onDecide("confirm")}>Confirm the match</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onDecide("not_same")}>Not the same</Button>
        </>
      )
    case "contradicted":
      return <><AddToCase caseId={caseId} m={m} />{notRelevant}</>
    case "not_checked":
      return <><Button size="sm" variant="outline" disabled={busy} onClick={onRecheck}>Check it now</Button>{notRelevant}</>
    default:
      return (
        <>
          {m.look_day
            ? <Button asChild size="sm" variant="outline"><Link to={`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(m.phone)}/day?day=${m.look_day}`}>Look at {formatDate(m.look_day)}</Link></Button>
            : null}
          {notRelevant}
        </>
      )
  }
}

function AddToCase({ caseId, m }: { caseId: string; m: Mention }) {
  const targets = useCollectTargets(caseId)
  return (
    <AddToMenu
      caseId={caseId}
      links={[{ target_type: "phone_record", target_id: m.record_uid, label: `“${m.phrase}”`, source_anchor: { extraction_id: m.phone, mention_id: m.id } }]}
      noun="message"
      targets={targets.data ?? []}
      client={liveCollectClient}
      origin="Added from What people said"
      label="Add to the case"
      corroborate={false}
      keys={false}
      buttonClassName="h-8 w-full"
    />
  )
}

function EmptyList({ data, filtered, onClear }: { data: MentionList; filtered: boolean; onClear: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3 px-7 py-6 text-sm text-muted-foreground">
      {filtered ? (
        <>
          <span>No mention matches these filters. {data.all.toLocaleString("en-US")} mention{data.all === 1 ? " is" : "s are"} on the phones chosen.</span>
          <Button size="sm" variant="outline" onClick={onClear}>Show every mention</Button>
        </>
      ) : data.phones.some(isRead) ? (
        <span>The messages read hold nothing Loupe could check: no money, places, meetings or being home or away.</span>
      ) : (
        <span>No phone is read yet. Use the button above; the mentions appear here as each phone is read.</span>
      )}
    </div>
  )
}
