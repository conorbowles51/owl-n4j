import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowDown, ArrowUp, FileDown, Plus, Search, Trash2, X } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { PRIVILEGE_MARKING_LABELS, type PrivilegeMarking } from "@/features/cases/snapshots-api"
import {
  SECTION_TITLES, clientReportsAPI, downloadClientReport, move, sourcePath,
  type ClientReport, type ReportSection, type ResolvedItem, type SectionKind,
} from "./api"

const listKey = (caseId: string) => ["client-reports", caseId]
const reportKey = (caseId: string, id: string) => ["client-report", caseId, id]

/** Client reports: the case work a person picks for a client, in their order, printed with every item's source. */
export function ClientReportBuilder({ caseId }: { caseId: string }) {
  const [params, setParams] = useSearchParams()
  const openId = params.get("report")
  const queryClient = useQueryClient()
  const list = useQuery({ queryKey: listKey(caseId), queryFn: () => clientReportsAPI.list(caseId) })
  const reports = list.data?.reports ?? []

  const open = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set("report", id)
    else next.delete("report")
    setParams(next, { replace: true })
  }
  const create = async () => {
    try {
      const report = await clientReportsAPI.create(caseId)
      await queryClient.invalidateQueries({ queryKey: listKey(caseId) })
      open(report.id)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "The report was not started. Try again.")
    }
  }

  return (
    <section className="rounded border p-4" aria-labelledby="client-report-heading" data-guide="reports-client">
      <div className="flex items-center gap-2">
        <h2 id="client-report-heading" className="font-medium">Client reports</h2>
        <div className="flex-1" />
        <Button size="sm" onClick={create}>
          <Plus className="size-3.5" />
          New client report
        </Button>
      </div>
      <p className="mt-1 text-sm text-muted-foreground">
        Pick the timeline entries, people, dossiers, findings, theories, notes and file summaries to send, in your
        order. Each item prints with its file, page and production numbers. Text written by Loupe&apos;s model is marked.
        Use Add to report on those screens, or Add below.
      </p>
      {list.isError && <p className="mt-2 text-sm text-destructive">The reports could not be loaded. Reload the page.</p>}
      {reports.length > 0 && (
        <ul className="mt-3 divide-y rounded border text-sm">
          {reports.map((r) => (
            <li key={r.id} className={`flex items-center gap-3 px-3 py-2 ${r.id === openId ? "bg-muted" : ""}`}>
              <button type="button" className="flex-1 text-left font-medium hover:underline" onClick={() => open(r.id === openId ? null : r.id)}>
                {r.title}
              </button>
              <span className="text-xs text-muted-foreground">
                {r.client_name ? `For ${r.client_name} · ` : ""}{r.item_count} item{r.item_count === 1 ? "" : "s"} · changed by {r.updated_by}
              </span>
            </li>
          ))}
        </ul>
      )}
      {openId && <ReportEditor key={openId} caseId={caseId} reportId={openId} onClose={() => open(null)} />}
    </section>
  )
}

function ReportEditor({ caseId, reportId, onClose }: { caseId: string; reportId: string; onClose: () => void }) {
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: reportKey(caseId, reportId), queryFn: () => clientReportsAPI.get(caseId, reportId) })
  const report = query.data
  const [title, setTitle] = useState("")
  const [client, setClient] = useState("")
  const [busy, setBusy] = useState<"" | "pdf" | "docx">("")
  useEffect(() => {
    if (report) {
      setTitle(report.title)
      setClient(report.client_name)
    }
  }, [report?.id, report?.version]) // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: reportKey(caseId, reportId) })
    await queryClient.invalidateQueries({ queryKey: listKey(caseId) })
  }
  const save = async (change: Partial<Pick<ClientReport, "title" | "client_name" | "privilege_marking" | "sections">>) => {
    if (!report) return
    try {
      await clientReportsAPI.update(caseId, reportId, { ...change, expected_version: report.version })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Not saved. Try again.")
    }
    await refresh()
  }
  const download = async (format: "pdf" | "docx") => {
    setBusy(format)
    try {
      const name = await downloadClientReport(caseId, reportId, format)
      toast.success(`Downloaded ${name}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "The report was not made. Try again.")
    } finally {
      setBusy("")
    }
  }
  const remove = async () => {
    if (!window.confirm("Delete this client report? The case work in it is not changed.")) return
    try {
      await clientReportsAPI.remove(caseId, reportId)
      await queryClient.invalidateQueries({ queryKey: listKey(caseId) })
      onClose()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Not deleted. Try again.")
    }
  }

  if (query.isLoading) return <p className="mt-3 text-sm text-muted-foreground">Loading the report…</p>
  if (!report) return <p className="mt-3 text-sm text-destructive">This report could not be loaded. It may have been deleted.</p>
  const sections = report.sections
  const resolved = Object.fromEntries((report.resolved ?? []).map((s) => [s.kind, s.items])) as Partial<Record<SectionKind, ResolvedItem[]>>
  const setSections = (next: ReportSection[]) => save({ sections: next })

  return (
    <div className="mt-3 space-y-3 rounded border p-2 sm:p-3" aria-label="Client report editor">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex w-full items-center gap-2 sm:w-auto">
          Title
          <input className="w-full min-w-0 rounded border bg-background px-2 py-1 sm:w-72" value={title} onChange={(e) => setTitle(e.target.value)}
            onBlur={() => title !== report.title && save({ title })} aria-label="Report title" />
        </label>
        <label className="flex w-full items-center gap-2 sm:w-auto">
          Client
          <input className="w-full min-w-0 rounded border bg-background px-2 py-1 sm:w-60" value={client} placeholder="Who the report is for"
            onChange={(e) => setClient(e.target.value)} onBlur={() => client !== report.client_name && save({ client_name: client })}
            aria-label="Client name" />
        </label>
        <label className="flex items-center gap-2">
          Marking
          <select className="rounded border bg-background px-1 py-1" value={report.privilege_marking} aria-label="Client report marking"
            onChange={(e) => save({ privilege_marking: e.target.value as PrivilegeMarking })}>
            {(Object.keys(PRIVILEGE_MARKING_LABELS) as PrivilegeMarking[]).map((v) => (
              <option key={v} value={v}>{PRIVILEGE_MARKING_LABELS[v]}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={() => download("pdf")} disabled={!!busy || report.item_count === 0}>
          <FileDown className="size-3.5" />
          {busy === "pdf" ? "Making the PDF…" : "Download PDF"}
        </Button>
        <Button size="sm" variant="outline" onClick={() => download("docx")} disabled={!!busy || report.item_count === 0}>
          <FileDown className="size-3.5" />
          {busy === "docx" ? "Making the Word file…" : "Download Word"}
        </Button>
        <span className="text-xs text-muted-foreground">
          {report.item_count === 0 ? "Add items to make the report." : `${report.item_count} items. The marking is your choice, not a legal privilege determination.`}
        </span>
        <div className="flex-1" />
        <Button size="sm" variant="ghost" onClick={remove}>
          <Trash2 className="size-3.5" />
          Delete report
        </Button>
      </div>
      <ol className="space-y-2">
        {sections.map((section, index) => (
          <SectionEditor key={section.kind} caseId={caseId} reportId={reportId} number={index + 1} section={section}
            resolved={resolved[section.kind] ?? []} first={index === 0} last={index === sections.length - 1}
            onMove={(delta) => setSections(move(sections, index, delta))}
            onItems={(items) => setSections(sections.map((s, i) => (i === index ? { ...s, items } : s)))}
            onAdded={refresh} />
        ))}
      </ol>
    </div>
  )
}

function SectionEditor({ caseId, reportId, number, section, resolved, first, last, onMove, onItems, onAdded }: {
  caseId: string
  reportId: string
  number: number
  section: ReportSection
  resolved: ResolvedItem[]
  first: boolean
  last: boolean
  onMove: (delta: -1 | 1) => void
  onItems: (items: ReportSection["items"]) => void
  onAdded: () => Promise<void>
}) {
  const [adding, setAdding] = useState(false)
  const title = SECTION_TITLES[section.kind]
  const byId = Object.fromEntries(resolved.map((r) => [`${r.type}:${r.id}`, r]))
  return (
    <li className="rounded border p-2" aria-label={`Section ${title}`}>
      <div className="flex items-center gap-1 text-sm">
        <span className="min-w-0 flex-1 font-medium">{number}. {title} ({section.items.length})</span>
        <Button variant="ghost" size="icon-sm" aria-label={`Move ${title} up`} disabled={first} onClick={() => onMove(-1)}><ArrowUp className="size-3.5" /></Button>
        <Button variant="ghost" size="icon-sm" aria-label={`Move ${title} down`} disabled={last} onClick={() => onMove(1)}><ArrowDown className="size-3.5" /></Button>
        <Button variant="outline" size="sm" onClick={() => setAdding(!adding)}>
          {adding ? <X className="size-3.5" /> : <Plus className="size-3.5" />}
          {adding ? "Close" : "Add"}
        </Button>
      </div>
      {adding && <AddSearch caseId={caseId} reportId={reportId} kind={section.kind} have={section.items} onAdded={onAdded} />}
      {section.items.length > 0 && (
        <ul className="mt-1 divide-y">
          {section.items.map((item, i) => {
            const r = byId[`${item.type}:${item.id}`]
            return (
              <li key={`${item.type}:${item.id}`} className="flex flex-col gap-1 py-1.5 text-sm sm:flex-row sm:gap-2">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">
                    {r?.heading ?? item.label}
                    {r?.model_written && (
                      <span className="ml-2 rounded-full border border-violet-500/60 px-1.5 text-[10px] font-normal text-violet-600 dark:text-violet-300">
                        Includes text written by Loupe&apos;s model
                      </span>
                    )}
                  </div>
                  {r?.meta && <div className="text-xs text-muted-foreground">{r.meta}</div>}
                  {r?.missing && <div className="text-xs text-destructive">{r.missing}</div>}
                  {r && !r.missing && (
                    <div className="text-xs text-muted-foreground">
                      {r.sources.filter((s) => s.words).length === 0 ? "Source: none recorded in the case for this item." : (
                        <>Source{r.sources.length > 1 ? "s" : ""}:{" "}
                          {r.sources.filter((s) => s.words).map((s, k) => {
                            const path = sourcePath(caseId, s.href)
                            return (
                              <span key={k}>
                                {k > 0 && "; "}
                                {path ? <Link className="underline" to={path} data-source-href={s.href ?? ""}>{s.words}</Link> : s.words}
                              </span>
                            )
                          })}
                        </>
                      )}
                    </div>
                  )}
                  {item.added_by && <div className="text-[11px] text-muted-foreground">Added by {item.added_by}</div>}
                </div>
                <div className="flex shrink-0 self-end sm:self-start">
                <Button variant="ghost" size="icon-sm" aria-label={`Move ${item.label} up`} disabled={i === 0} disabledReason="This is already first." onClick={() => onItems(move(section.items, i, -1))}><ArrowUp className="size-3.5" /></Button>
                <Button variant="ghost" size="icon-sm" aria-label={`Move ${item.label} down`} disabled={i === section.items.length - 1} disabledReason="This is already last." onClick={() => onItems(move(section.items, i, 1))}><ArrowDown className="size-3.5" /></Button>
                <Button variant="ghost" size="icon-sm" aria-label={`Remove ${item.label} from the report`} onClick={() => onItems(section.items.filter((_, k) => k !== i))}><X className="size-3.5" /></Button>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </li>
  )
}

function AddSearch({ caseId, reportId, kind, have, onAdded }: {
  caseId: string
  reportId: string
  kind: SectionKind
  have: ReportSection["items"]
  onAdded: () => Promise<void>
}) {
  const [q, setQ] = useState("")
  const [typed, setTyped] = useState("")
  useEffect(() => {
    const t = setTimeout(() => setTyped(q), 300)
    return () => clearTimeout(t)
  }, [q])
  const found = useQuery({ queryKey: ["client-report-options", caseId, kind, typed], queryFn: () => clientReportsAPI.options(caseId, kind, typed) })
  const held = new Set(have.map((i) => `${i.type}:${i.id}`))
  const add = async (type: ResolvedItem["type"], id: string) => {
    try {
      await clientReportsAPI.addItem(caseId, type, id, reportId)
      await onAdded()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Not added. Try again.")
    }
  }
  const options = found.data?.options ?? []
  return (
    <div className="mt-2 rounded border bg-background p-2">
      <label className="flex items-center gap-2 text-sm">
        <Search className="size-3.5" />
        <input autoFocus className="flex-1 bg-transparent outline-none" placeholder={`Search ${SECTION_TITLES[kind].toLowerCase()} by name`}
          value={q} onChange={(e) => setQ(e.target.value)} aria-label={`Search ${SECTION_TITLES[kind]}`} />
      </label>
      {found.isLoading && <p className="mt-1 text-xs text-muted-foreground">Searching…</p>}
      {found.isError && <p className="mt-1 text-xs text-destructive">The search did not answer. Try again.</p>}
      {found.data && options.length === 0 && <p className="mt-1 text-xs text-muted-foreground">Nothing in this case matches.</p>}
      <ul className="mt-1 max-h-60 overflow-auto text-sm">
        {options.map((o) => (
          <li key={`${o.type}:${o.id}`} className="flex items-center gap-2 py-0.5">
            <span className="min-w-0 flex-1 truncate">{o.label}{o.detail && <span className="ml-2 text-xs text-muted-foreground">{o.detail}</span>}</span>
            {held.has(`${o.type}:${o.id}`)
              ? <span className="text-xs text-muted-foreground">In the report</span>
              : <Button variant="outline" size="sm" onClick={() => add(o.type, o.id)}>Add</Button>}
          </li>
        ))}
      </ul>
      {options.length === 50 && <p className="mt-1 text-xs text-muted-foreground">The first 50 matches are shown. Type more of the name to narrow them.</p>}
    </div>
  )
}
