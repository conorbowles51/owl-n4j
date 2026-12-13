import { useEffect, useState, type FormEvent } from "react"
import { Link, useParams } from "react-router-dom"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { hitPath } from "@/features/search/lib/open-hit"
import { failureText } from "../api"
import { formatWhen, PhonePageHeader, phoneFactsQuery, useCasePhoneTags, useKeptScroll, useViewZone, type PhoneFactsCheckRow, type PhoneFactsCompleteness } from "../common"
import { readAgain, recordCheck, recordName, systemOwnerPath, type RecordCheck } from "./record-check"
import type { PhoneFactsAttachments } from "../common/facts"

/**
 * Is the phone complete? (pd-trust A to C; design Compare.dc.html). The answer first, in one sentence with numbers;
 * for a partly read phone what is missing, its dates and what it means for the case; then the report beside Loupe in
 * Cellebrite Reader's category names, each number opening its records; then "Check a record yourself". Every number
 * comes from the phone's facts (pd-facts), never counted here.
 */

const n = (x: number | null | undefined) => (x ?? 0).toLocaleString("en-US")

const PILL: Record<PhoneFactsCheckRow["state"], string> = {
  same: "bg-status-success-soft text-status-success",
  fewer: "bg-status-error-soft text-status-error",
  more: "bg-status-warning-soft text-foreground",
  stopped: "bg-status-error-soft text-status-error",
}

const ANSWER_EDGE: Record<string, string> = {
  complete: "border-l-status-success",
  differs: "border-l-status-error",
  partly: "border-l-status-error",
}

/** The answer, never "Complete" while Loupe has not read a file the report includes (the call notes of 13 Dec). */
function answerWithFiles(a: NonNullable<PhoneFactsCompleteness["answer"]>, files: PhoneFactsAttachments | undefined) {
  if (a.state !== "complete" || !files?.not_read) return a
  return {
    ...a, state: "differs" as const,
    headline: `Not complete. Every record is in Loupe, but Loupe did not read ${n(files.not_read)} ${files.not_read === 1 ? "file" : "files"} the report includes and messages refer to.`,
    detail: "This is a fault in Loupe, not in the report. Those messages say “Loupe did not read this file” where the file belongs.",
  }
}

/** The files messages refer to: shown, deleted on the phone, not in the report, or not read by Loupe. */
function MessageFiles({ files }: { files: PhoneFactsAttachments | undefined }) {
  if (!files) return <p role="status" className="text-sm text-muted-foreground">Counting the files messages refer to. A large phone takes up to a minute the first time.</p>
  const total = (files.shown ?? 0) + (files.deleted_on_phone ?? 0) + (files.not_in_report ?? 0) + (files.not_read ?? 0)
  if (!total || !files.labels) return null
  const rows: [string, number, string][] = [
    ["Shown in Loupe", files.shown, ""],
    [files.labels.deleted_on_phone, files.deleted_on_phone, "The report marks the message or the file as deleted and holds no copy."],
    [files.labels.not_in_report, files.not_in_report, "The report refers to the file but does not include a copy."],
    [files.labels.not_read, files.not_read, "The report includes the file, but Loupe did not keep or show it. A fault in Loupe."],
  ]
  return (
    <section aria-label="Files messages refer to" data-testid="message-files"
      className={cn("rounded-xl border border-l-4 bg-card p-4", files.not_read ? "border-l-status-error" : "border-l-status-success")}>
      <h2 className="text-base font-semibold">Files messages refer to: {n(total)}</h2>
      {files.words && <p className="mt-1 text-sm leading-relaxed">{files.words}</p>}
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {rows.map(([label, count, why]) => (
          <div key={label} className="contents" data-row={label}>
            <dt className={cn("font-mono tabular-nums", label === files.labels.not_read && count ? "font-semibold text-status-error" : "")}>{n(count)}</dt>
            <dd><span className="font-medium">{label}</span>{why ? <span className="text-muted-foreground">. {why}</span> : null}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function Answer({ caseId, extraction, d, files }: { caseId: string; extraction: string; d: PhoneFactsCompleteness; files?: PhoneFactsAttachments }) {
  const again = useMutation({ mutationFn: () => readAgain(extraction) })
  const a = d.answer ? answerWithFiles(d.answer, files) : d.answer
  if (!a) return <p className="text-sm" data-testid="complete-answer">{d.line}</p>
  return (
    <section aria-label="The answer" data-testid="complete-answer"
      className={cn("flex flex-wrap items-start gap-4 rounded-xl border border-l-4 bg-card p-4", ANSWER_EDGE[a.state])}>
      <div className="min-w-0 flex-[1_1_480px]">
        <p className="text-base font-semibold leading-snug">{a.headline}</p>
        {a.detail && <p className="mt-1.5 text-sm leading-relaxed">{a.detail}</p>}
        {a.means && <p className="mt-1.5 text-sm leading-relaxed"><span className="font-semibold">What it means for the case:</span> {a.means}</p>}
        {d.again && !d.again.can && <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground" data-testid="again-words">{d.again.words}</p>}
      </div>
      {d.again && (
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {d.again.can && (
            <Button onClick={() => again.mutate()} disabled={again.isPending || again.isSuccess} title={d.again.words}>
              {d.again.button ?? "Read it again"}
            </Button>
          )}
          <Button asChild variant="outline"><Link to={systemOwnerPath(caseId)}>Tell the system owner</Link></Button>
        </div>
      )}
      {again.isSuccess && <p role="status" className="basis-full text-sm">{again.data.message}</p>}
      {again.isError && <p role="alert" className="basis-full text-sm">{failureText(again.error, "Reading it again could not start.")}</p>}
    </section>
  )
}

function ReaderTable({ d }: { d: PhoneFactsCompleteness }) {
  const rows = d.rows ?? []
  const missing = d.answer?.state === "differs" ? rows.reduce((s, r) => s + Math.max(0, r.report - r.kept), 0) : 0
  return (
    <section aria-labelledby="reader-table" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 id="reader-table" className="text-[15px] font-semibold">Loupe beside Cellebrite Reader</h2>
        <span className="text-xs text-muted-foreground">Named as Reader names them. Every number opens its records.</span>
      </div>
      <div className="overflow-x-auto rounded-xl border bg-card">
        <table className="w-full border-collapse text-sm" data-testid="reader-table">
          <caption className="sr-only">Counts in the report and in Loupe, by category</caption>
          <thead>
            <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
              <th scope="col" className="px-3 py-2 font-semibold">Reader's category</th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">In the report</th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">In Loupe</th>
              <th scope="col" className="px-3 py-2 font-semibold">Same?</th>
              <th scope="col" className="px-3 py-2 font-semibold">Why, and what to do</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.model_type} className="border-b align-top last:border-b-0" data-testid={`reader-row-${r.model_type}`}>
                <th scope="row" className="px-3 py-2 text-left font-medium"><span title={r.name_from}>{r.reader_name}</span></th>
                <td className="px-3 py-2 text-right tabular-nums">{n(r.report)}</td>
                <td className="px-3 py-2 text-right tabular-nums"><Link className="underline underline-offset-2" to={r.link}>{n(r.kept)}</Link></td>
                <td className="px-3 py-2"><span className={cn("whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold", PILL[r.state])}>{r.state_words}</span></td>
                <td className="px-3 py-2 text-[13px] leading-snug text-muted-foreground">{r.why}</td>
              </tr>
            ))}
            {d.files && (
              <tr className="border-t align-top">
                <th scope="row" className="px-3 py-2 text-left font-medium">Files</th>
                <td className="px-3 py-2 text-right tabular-nums">{n(d.files.report)}</td>
                <td className="px-3 py-2 text-right tabular-nums"><Link className="underline underline-offset-2" to={d.files.link}>{n(d.files.kept)}</Link></td>
                <td className="px-3 py-2"><span className={cn("whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold", d.files.same ? PILL.same : PILL.fewer)}>{d.files.same ? (d.whole ? "Same" : "Same, up to the stop") : "Different"}</span></td>
                <td className="px-3 py-2 text-[13px] leading-snug text-muted-foreground">{d.files.same ? null : `The report lists ${n(d.files.report)} files; Loupe holds ${n(d.files.kept)}. Your system owner sees it on Set up.`}</td>
              </tr>
            )}
            <tr className="border-t bg-muted/40 align-top font-semibold">
              <th scope="row" className="px-3 py-2 text-left">All records</th>
              <td className="px-3 py-2 text-right tabular-nums">{n(d.records_report)}</td>
              <td className="px-3 py-2 text-right tabular-nums">{n(d.records_kept)}</td>
              <td className="px-3 py-2">
                <span className={cn("whitespace-nowrap rounded-full px-2 py-0.5 text-xs", d.answer?.state === "complete" ? PILL.same : PILL.fewer)}>
                  {d.answer?.state === "complete" ? "Same" : d.answer?.state === "partly" ? "Read part way" : missing ? `${n(missing)} missing` : "Different"}
                </span>
              </td>
              <td className="px-3 py-2 text-[13px] font-normal text-muted-foreground">{d.answer?.state === "partly" ? "Only the part read could be counted." : null}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {d.counted_words && <p className="text-xs text-muted-foreground">{d.counted_words}</p>}
    </section>
  )
}

/** Where a words hit sits, in the words Search every phone uses: "Telegram message", "Call", "Contact name". */
function hitWhere(h: RecordCheck["hits"][number]): string {
  if (h.event_uid) {
    const kind = h.kind === "call" ? "Call" : h.kind === "email" ? "Email" : h.kind === "voicemail" ? "Voicemail" : "message"
    return [h.app, kind].filter(Boolean).join(" ")
  }
  return h.where ?? h.title
}

function CheckResult({ caseId, r }: { caseId: string; r: RecordCheck }) {
  const zone = useViewZone(caseId).zone
  const any = r.found.length > 0 || r.hits.length > 0
  return (
    <div className={cn("mt-3 rounded-lg border border-l-4 p-3", any ? "border-l-status-success" : "border-l-status-error")} role="status" data-testid="record-check-result">
      {r.headline && <p className="text-sm font-semibold">{r.headline}</p>}
      {r.found.map((f) => (
        <div key={f.record_uid} className="mt-2 border-t pt-2 first:border-t-0 first:pt-0">
          <p className="text-sm font-medium">{recordName(f)}{f.deleted ? " (deleted)" : ""}</p>
          <p className="text-xs text-muted-foreground">{[f.when, f.partial ? "Read in part: reading stopped inside it" : null].filter(Boolean).join(". ")}</p>
          {f.fields.length > 0 && (
            <dl className="mt-1 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-[13px]">
              {f.fields.map((x, i) => <div key={i} className="contents"><dt className="text-muted-foreground">{x.name}</dt><dd className="break-words">{x.text}</dd></div>)}
            </dl>
          )}
          <Link className="mt-1 inline-block text-sm underline underline-offset-2" to={f.link}>Open it</Link>
        </div>
      ))}
      {r.hits.map((h, i) => (
        <div key={i} className="mt-2 border-t pt-2 first:border-t-0 first:pt-0">
          <p className="text-sm">
            {h.snippet ? <>“{h.snippet.before}<mark className="rounded-sm bg-status-warning-soft px-0.5">{h.snippet.match}</mark>{h.snippet.after}”</> : h.title}
          </p>
          <p className="text-xs text-muted-foreground">{[hitWhere(h), h.instant ? formatWhen(h.instant, zone) : h.time ?? "No time recorded", h.deleted ? "deleted, recovered from the phone" : null].filter(Boolean).join(" · ")}</p>
          <Link className="mt-0.5 inline-block text-sm underline underline-offset-2" to={hitPath(caseId, h)}>{h.kind === "message" || h.kind === "call" || h.kind === "email" ? "Open it in the chat" : "Open it"}</Link>
        </div>
      ))}
      {(r.total ?? 0) > r.hits.length && <p className="mt-2 text-xs text-muted-foreground">Showing {n(r.hits.length)} of {n(r.total)}. Search every phone shows them all.</p>}
      {(r.more ?? 0) > 0 && <p className="mt-2 text-xs text-muted-foreground">{n(r.more)} more categories have this entry. Choose the category to see one.</p>}
      {r.why && <p className="text-sm" data-testid="record-check-why">{r.why}</p>}
    </div>
  )
}

function CheckRecord({ caseId, extraction, rows }: { caseId: string; extraction: string; rows: PhoneFactsCheckRow[] }) {
  const [q, setQ] = useState("")
  const [category, setCategory] = useState("")
  const [asked, setAsked] = useState<{ q: string; category: string } | null>(null)
  const res = useQuery({
    queryKey: ["phone-record-check", caseId, extraction, asked?.q, asked?.category],
    queryFn: ({ signal }) => recordCheck(caseId, extraction, asked!.q, asked!.category || undefined, signal),
    enabled: !!asked?.q,
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (q.trim()) setAsked({ q: q.trim(), category })
  }
  return (
    <section aria-labelledby="check-record" className="rounded-xl border bg-card p-4">
      <h2 id="check-record" className="text-[15px] font-semibold">Check a record yourself</h2>
      <p className="mt-1 text-[13px] text-muted-foreground">Copy a message's words, a record's id or its entry number from Cellebrite Reader. Loupe finds it here or says why it cannot.</p>
      <form onSubmit={submit} className="mt-3 flex flex-wrap items-end gap-2">
        <label className="flex min-w-0 flex-[1_1_320px] flex-col gap-1 text-xs font-medium">
          Words, record id or entry number from Reader
          <input value={q} onChange={(e) => setQ(e.target.value)} className="h-9 rounded-md border bg-background px-2.5 text-sm font-normal" placeholder="Te veo en el taller, or 42" />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium">
          For an entry number, the category
          <select value={category} onChange={(e) => setCategory(e.target.value)} className="h-9 rounded-md border bg-background px-2 text-sm font-normal">
            <option value="">Any category</option>
            {rows.map((r) => <option key={r.model_type} value={r.model_type}>{r.reader_name}</option>)}
          </select>
        </label>
        <Button type="submit" disabled={!q.trim() || res.isFetching}>Find</Button>
      </form>
      {res.isFetching && <p role="status" className="mt-3 text-sm text-muted-foreground">Looking on this phone</p>}
      {res.isError && <p role="alert" className="mt-3 text-sm">{failureText(res.error, "The check could not run. Try again.")}</p>}
      {res.data && !res.isFetching && <CheckResult caseId={caseId} r={res.data} />}
    </section>
  )
}

export default function CompletePage() {
  const { id: caseId = "", extraction = "" } = useParams()
  const tags = useCasePhoneTags(caseId)
  const keptScroll = useKeptScroll("complete")
  const tag = tags.byId.get(extraction)?.tag ?? "this phone"
  const q = useQuery({ ...phoneFactsQuery(caseId, extraction, "completeness"), enabled: !!caseId && !!extraction })
  // its own section: on the largest phones it takes up to about 45 s the first time, so the answer does not wait
  const files = useQuery({ ...phoneFactsQuery(caseId, extraction, "attachments"), enabled: !!caseId && !!extraction })
  useEffect(() => { document.title = `Is ${tag} complete? · Loupe` }, [tag])
  return (
    <div ref={keptScroll} className="flex h-full flex-col overflow-auto text-foreground">
      <PhonePageHeader caseId={caseId} extraction={extraction} page="Is it complete?" />
      <div className="flex max-w-[1180px] flex-col gap-5 px-4 py-5 sm:px-6">
        <h1 className="text-2xl font-bold">Is {tag} complete?</h1>
        {q.isError && (
          <p role="alert" className="text-sm">The check against the report could not be loaded. {failureText(q.error, "")} <Button size="sm" variant="outline" onClick={() => void q.refetch()}>Try again</Button></p>
        )}
        {q.isLoading && <p role="status" className="text-sm text-muted-foreground">Counting this phone against its report. A large phone takes up to half a minute the first time.</p>}
        {q.data && (
          <>
            <Answer caseId={caseId} extraction={extraction} d={q.data} files={files.data} />
            {files.isError ? <p role="alert" className="text-sm">The files messages refer to could not be counted. {failureText(files.error, "")}</p> : <MessageFiles files={files.data} />}
            <ReaderTable d={q.data} />
            <CheckRecord caseId={caseId} extraction={extraction} rows={q.data.rows ?? []} />
          </>
        )}
      </div>
    </div>
  )
}
