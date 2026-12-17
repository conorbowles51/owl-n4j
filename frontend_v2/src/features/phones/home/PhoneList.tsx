import { useState, type FormEvent } from "react"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { formatDate, parseReportStamp } from "@/lib/evidence-time"
import { useJobs } from "@/features/evidence/hooks/use-jobs"
import { phoneReportsAPI, phoneReportsKey } from "@/features/evidence/phone-reports"
import { phonesQuery } from "../phones-query"
import type { PhoneSummary } from "../schemas"
import { PhonePageHeader } from "../common/PhonePageHeader"
import { PhoneTag } from "../common/PhoneTag"
import { RenamePhone, ReportName } from "../common/RenamePhone"
import { useCase } from "@/features/cases/hooks/use-cases"
import { ReadByLoupe } from "../common/ReadByLoupe"
import { StatusPill } from "../common/StatusPill"
import { labelWithoutOtherTag, tagPhone, type TaggedPhone } from "../common/phone-tag"
import { phoneFactsQuery } from "../common/facts"
import { useViewZone } from "../common/use-view-zone"
import { addHref, betweenHref, completeHref, phoneHref, searchHref, setUpHref, togetherHref } from "./phone-hrefs"
import { chosenWords, coversWords, holdsWords, needsYou, ownerCell, readNote, statusOf, type NeedItem, type PhoneRowInput } from "./phones-table-words"
import { reportProgress } from "./report-progress"

const n = (x: number) => x.toLocaleString("en-US")

const EXTRACTION_TYPE: Record<string, string> = { FileSystem: "full file system", Logical: "logical", Physical: "physical", AdvancedLogical: "advanced logical" }

/** The phone's own name in its row: a person's name for it, else the model ("Galaxy A14"), else the report's label. */
function rowName(p: PhoneSummary, tag: TaggedPhone): string {
  if (p.person_label) return p.person_label
  const model = p.device.model && !/\bPH\d+\b/i.test(p.device.model) ? p.device.model : null
  if (model && tag.name && tag.confirmed) return `${tag.name}${/s$/i.test(tag.name) ? "’" : "’s"} ${model}`
  return model ?? labelWithoutOtherTag(p.label, tag.tag)
}

function deviceLine(p: PhoneSummary, tag: string, extractionType: string | null | undefined, zone: string): string {
  const named = [p.device.manufacturer, p.device.model].filter(Boolean).join(" ")
  // the report's own name for the device, kept as written; one that carries another phone's tag is quoted as the
  // report's words, so the row never reads as that other phone
  const model = named && labelWithoutOtherTag(`${named} · x`, tag) !== `${named} · x` ? `device named “${named}” in the report` : named
  const stamp = parseReportStamp(p.device.extraction_start)
  return [
    model || "Device not named in the report",
    extractionType ? EXTRACTION_TYPE[extractionType] ?? extractionType.toLowerCase() : null,
    stamp ? `extracted ${formatDate(stamp, zone)}` : null,
  ].filter(Boolean).join(" · ")
}

const TONE_DOT: Record<NeedItem["tone"], string> = { error: "bg-status-error", warning: "bg-status-warning", info: "bg-status-info" }

/**
 * Phones in the case (pd-list A; design Main): one table row per phone, built for 7 to 10 phones; "Needs you" names
 * each phone that needs attention with its action; search every phone from the top; choose phones to read them
 * together or to read every conversation between two of their owners. Counts, dates and owners come from each
 * phone's facts (pd-facts), the same numbers as on the phone's own page.
 */
export function PhoneList({ caseId, phones }: { caseId: string; caseName?: string; phones: PhoneSummary[] }) {
  const navigate = useNavigate()
  const [chosen, setChosen] = useState<string[]>([])
  const [words, setWords] = useState("")
  const { zone } = useViewZone(caseId)
  const tags = phones.map((p, i) => tagPhone(p, i))
  const role = useCase(caseId).data?.user_role
  const canEdit = !!role && ["owner", "editor", "admin_access"].includes(role)
  const status = phones.map(statusOf)
  const anyReading = status.some((s) => s === "reading")
  // while a report is read, the list follows it (the phone list's own query, shared with the sidebar)
  useQuery({ ...phonesQuery(caseId), enabled: !!caseId && anyReading, refetchInterval: anyReading ? 5000 : false })
  const reports = useQuery({ queryKey: phoneReportsKey(caseId), queryFn: () => phoneReportsAPI.list(caseId), enabled: !!caseId, refetchInterval: anyReading ? 5000 : false })
  const jobs = useJobs(caseId, anyReading)
  const read = (i: number) => status[i] !== "reading" && status[i] !== "not_read"
  const facts = useQueries({
    queries: phones.flatMap((p, i) => [
      { ...phoneFactsQuery(caseId, p.extraction_id, "owner"), enabled: read(i) },
      { ...phoneFactsQuery(caseId, p.extraction_id, "counts"), enabled: read(i) },
      { ...phoneFactsQuery(caseId, p.extraction_id, "shape"), enabled: read(i) },
      { ...phoneFactsQuery(caseId, p.extraction_id, "completeness"), enabled: status[i] === "partly" },
    ]),
  })
  const report = (id: string) => reports.data?.find((r) => r.id === id)
  const rows: PhoneRowInput[] = phones.map((summary, i) => {
    const r = report(summary.extraction_id)
    const job = r?.engine_job_id ? jobs.data?.find((j) => j.id === r.engine_job_id) : undefined
    return {
      phone: tags[i], summary,
      owner: facts[i * 4].data as PhoneRowInput["owner"],
      counts: facts[i * 4 + 1].data as PhoneRowInput["counts"],
      shape: facts[i * 4 + 2].data as PhoneRowInput["shape"],
      completeness: facts[i * 4 + 3].data as PhoneRowInput["completeness"],
      progress: status[i] === "reading" ? reportProgress(job) : null,
      failure: summary.state === "failed" ? r?.failure?.message ?? "Loupe stopped reading this report before any record arrived." : null,
    }
  })
  const factsLoading = facts.some((q) => q.isLoading)
  const factsFailed = facts.some((q) => q.isError)
  const needs = needsYou(rows, { complete: (e) => completeHref(caseId, e), setUp: (e) => setUpHref(caseId, e), watch: (e) => addHref(caseId, e) })
  const picked = tags.filter((t) => chosen.includes(t.id))
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]))
  const search = (e: FormEvent) => {
    e.preventDefault()
    navigate(searchHref(caseId, words))
  }
  const two = picked.length === 2 ? picked : null

  return (
    <div className="flex min-w-0 flex-col">
      <PhonePageHeader caseId={caseId} />
      <div className="flex flex-col gap-4 px-4 pb-6 pt-5 md:px-8">
        <div className="flex flex-wrap items-end justify-between gap-3" data-tour="phones-list">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Phones</h1>
            <p className="mt-1 text-sm text-muted-foreground">{n(phones.length)} {phones.length === 1 ? "phone" : "phones"} in this case. Open one to see whose it is and what it holds.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button asChild><Link to={togetherHref(caseId, [])}>Timeline of every phone</Link></Button>
            <Button asChild variant="outline"><Link to={addHref(caseId)}>Add a phone report</Link></Button>
          </div>
        </div>

        <form role="search" onSubmit={search} className="flex gap-2.5">
          <label htmlFor="phones-search" className="sr-only">Search every phone</label>
          <div className="flex h-11 min-w-0 flex-1 items-center gap-2.5 rounded-lg border bg-card px-3.5">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className="shrink-0 text-muted-foreground"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
            <input id="phones-search" type="search" value={words} onChange={(e) => setWords(e.target.value)}
              placeholder="Search every phone: words people wrote, names, numbers, places, files"
              className="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground" />
          </div>
          <Button type="submit" className="h-11 px-5">Search</Button>
        </form>

        <section aria-label="Needs you" className="rounded-xl border bg-card px-4 py-1.5" data-testid="needs-you">
          {needs.length === 0 && !factsLoading && !factsFailed && (
            <p className="py-2.5 text-sm">Every phone was read in full and has a confirmed owner.</p>
          )}
          {needs.length === 0 && factsLoading && <p role="status" className="py-2.5 text-sm text-muted-foreground">Checking which phones need you.</p>}
          {factsFailed && <p role="alert" className="py-2.5 text-sm">Some phones' details could not be loaded, so this list may be missing a phone. Reload the page to try again.</p>}
          {needs.map((item, i) => (
            <div key={item.key} className={cn("flex flex-wrap items-center gap-3 py-2.5", i > 0 && "border-t")} data-need={item.key}>
              <span aria-hidden className={cn("size-2 shrink-0 rounded-full", TONE_DOT[item.tone])} />
              <p className="min-w-0 flex-[1_1_32rem] text-sm leading-snug"><span className="font-semibold">{item.head}</span> <span className="text-foreground/80">{item.body}</span></p>
              <Button asChild size="sm" variant="outline"><Link to={item.href}>{item.action}</Link></Button>
            </div>
          ))}
        </section>

        <div className="overflow-x-auto rounded-xl border bg-card">
          <table className="w-full min-w-[60rem] border-collapse text-sm" data-testid="phones-table">
            <caption className="sr-only">The phones in this case</caption>
            <thead>
              <tr className="border-b text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                <th scope="col" className="w-16 px-3 py-2.5">Choose</th>
                <th scope="col" className="px-3 py-2.5">Phone</th>
                <th scope="col" className="px-3 py-2.5">Whose phone</th>
                <th scope="col" className="px-3 py-2.5">What it holds</th>
                <th scope="col" className="px-3 py-2.5">Covers</th>
                <th scope="col" className="px-3 py-2.5">Read</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const s = status[i]
                const own = ownerCell(r.owner, s)
                const on = chosen.includes(r.phone.id)
                const href = phoneHref(caseId, r.phone.id)
                const holds = holdsWords(r.counts, s)
                const covers = coversWords(r.shape, s)
                return (
                  <tr key={r.phone.id} className={cn("border-b align-top last:border-b-0", on && "bg-muted/60")} data-phone-row={r.phone.id}>
                    <td className="px-3 py-3">
                      <input type="checkbox" className="size-4" checked={on} onChange={() => toggle(r.phone.id)} aria-label={`Choose ${r.phone.shortName}`} />
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <PhoneTag phone={r.phone} tagOnly />
                        <Link to={href} className="font-semibold hover:underline">{rowName(r.summary, r.phone)}</Link>
                        <RenamePhone compact caseId={caseId} extraction={r.phone.id} label={r.summary.person_label ?? rowName(r.summary, r.phone)} canEdit={canEdit} />
                      </div>
                      <ReportName label={r.summary.person_label} reportLabel={r.summary.report_label} className="mt-1 text-xs text-muted-foreground" />
                      <p className="mt-1 text-xs text-muted-foreground">{deviceLine(r.summary, r.phone.tag, report(r.phone.id)?.extraction_type as string | undefined, zone)}</p>
                    </td>
                    <td className="px-3 py-3">
                      {own ? (
                        <>
                          <p className="font-medium">{own.name}</p>
                          <p className={cn("mt-1 text-xs", own.tone === "confirmed" ? "text-status-success" : own.tone === "suggested" ? "text-status-model" : "text-muted-foreground")}>{own.state}</p>
                          {own.tone === "suggested" && <ReadByLoupe reading={{ state: "not_confirmed" }} className="mt-1" />}
                        </>
                      ) : <p className="text-xs text-muted-foreground">…</p>}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs leading-relaxed">{holds ?? "…"}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-[13px]">{covers ?? "…"}</td>
                    <td className="px-3 py-3">
                      <StatusPill status={s} progress={s === "reading" && r.progress ? { done: r.progress.done, total: r.progress.total, unit: r.progress.unit, fraction: r.progress.done == null ? r.summary.ingest_progress : undefined, left: r.progress.left } : undefined}
                        note={s === "reading" ? undefined : readNote(s, r.completeness, r.progress, r.failure)} />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>

        <div className={cn("flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3", picked.length ? "bg-muted/60" : "bg-card")} data-testid="choose-bar">
          {picked.length === 0 ? (
            <p className="text-sm text-muted-foreground">Choose phones in the list to see them on one timeline, or two phones to read every conversation between their owners.</p>
          ) : (
            <>
              <p className="text-sm"><span className="font-semibold">{n(picked.length)} chosen:</span> {chosenWords(picked)}</p>
              <span className="flex-1" />
              <Button onClick={() => navigate(togetherHref(caseId, picked.map((p) => p.id)))}>{picked.length === 1 ? "Timeline of this phone" : "Timeline of these phones"}</Button>
              <Button variant="outline" disabled={!two || !two[0].name || !two[1].name}
                disabledReason={!two ? "Choose exactly two phones." : "Both phones need an owner's name first. Decide whose they are on Set up."}
                onClick={() => two && navigate(betweenHref(caseId, two[0].id, two[1].id))}>
                {two && two[0].name && two[1].name ? `Every conversation between ${two[0].name} and ${two[1].name}` : "Every conversation between two people"}
              </Button>
            </>
          )}
        </div>

        <p className="text-xs leading-relaxed text-muted-foreground">
          “Read in full” means every record in the report is in Loupe and the counts agree with the report’s own. The counts here are the same as on each phone’s own page.
        </p>
      </div>
    </div>
  )
}
