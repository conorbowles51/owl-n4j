import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { useFinancialAccess } from "../../hooks/use-financial-access"
import { dayText, mattersResponse, mattersUrl, minorText, type MattersResponse } from "../../lib/matters"
import {
  GROUPS,
  leadsResponse,
  leadsUrl,
  linesResponse,
  totalsText,
  type Lead,
  type LeadCheck,
  type LeadLine,
  type LeadsResponse,
} from "../../lib/leads"

/** Review (step 5 of the Embezzlement review): every lead the checks raise on the whole case, with Loupe's
 * proposals (never applied), a person's decisions, and the three groups against the brief.
 *
 * Colours carry one meaning each: red = ask about it, green = explained with its document, grey = not counted with
 * its reason, dashed violet = Loupe suggests. */

const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
const money = (minor: number, currency?: string) => minorText(minor, currency)
const total = (t: Record<string, number>) => totalsText(t, money)

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

function DocLink({ caseId, source }: { caseId: string; source?: { evidence_file_id: string; page: number; file: string } | null }) {
  if (!source) return null
  return (
    <a
      className="text-primary underline underline-offset-2"
      href={`/cases/${encodeURIComponent(caseId)}/evidence/${encodeURIComponent(source.evidence_file_id)}/text?page=${source.page}`}
      target="_blank"
      rel="noopener noreferrer"
    >
      Open {source.file}, page {source.page}
    </a>
  )
}

const STATUS_WORDS: Record<Lead["status"], string> = {
  open: "Open",
  explained: "Explained",
  unexplained: "Unexplained",
  needs_record: "Needs a record",
}

function edge(lead: Lead) {
  if (lead.status === "explained") return "border-l-4 border-l-green-600"
  return "border-l-4 border-l-red-600"
}

/** Step 5 of the Embezzlement review. Inside the review the shell passes its chosen matter and this step shows no
 * picker of its own; alone it reads the case's matters and offers one when there are several. */
export function Step5Review({ caseId, matter: given }: { caseId: string; matter?: { id: string } }) {
  if (given) return <ReviewBody caseId={caseId} matterId={given.id} />
  return <Step5Matters caseId={caseId} />
}

function Step5Matters({ caseId }: { caseId: string }) {
  const matters = useQuery({
    queryKey: ["financial-matters", caseId],
    queryFn: async () => mattersResponse.parse(await fetchAPI(mattersUrl(caseId))) as MattersResponse,
  })
  const [chosen, setChosen] = useState("")
  const list = matters.data?.matters ?? []
  const matter = list.find((m) => m.id === chosen) ?? list[0]

  if (matters.isLoading) return <p className="text-sm text-muted-foreground">Reading the case's matters...</p>
  if (matters.error) return <p className="text-sm text-destructive">The matters could not be read: {errorText(matters.error)}</p>
  if (!matter)
    return (
      <section className="rounded border bg-card p-4 text-sm" data-guide="embezzlement-leads">
        <h2 className="text-base font-semibold">Review</h2>
        <p className="mt-2 text-muted-foreground">
          Start on Who's who: record whose money it was, who was trusted with it and which accounts are whose. The checks
          then run on every payment in the case.
        </p>
      </section>
    )
  return (
    <div className="space-y-3">
      {list.length > 1 && (
        <select aria-label="Matter" className={field} value={matter.id} onChange={(e) => setChosen(e.target.value)}>
          {list.map((m) => (
            <option key={m.id} value={m.id}>
              {m.title}
            </option>
          ))}
        </select>
      )}
      <ReviewBody caseId={caseId} matterId={matter.id} />
    </div>
  )
}

export default Step5Review

function ReviewBody({ caseId, matterId }: { caseId: string; matterId: string }) {
  const leads = useQuery({
    queryKey: ["financial-leads", caseId, matterId],
    queryFn: async () => leadsResponse.parse(await fetchAPI(leadsUrl(caseId, matterId), { timeout: 240000 })),
  })
  const [showDone, setShowDone] = useState(false)
  if (leads.isLoading) return <p className="text-sm text-muted-foreground">Running every check on the whole case...</p>
  if (leads.error) return <p className="text-sm text-destructive">The leads could not be read: {errorText(leads.error)}</p>
  const data = leads.data as LeadsResponse
  const byId = new Map(data.leads.map((l) => [l.id, l]))
  const shown = (ids: string[]) => ids.map((id) => byId.get(id)!).filter((l) => showDone || l.status !== "explained")
  const explained = data.leads.filter((l) => l.status === "explained").length

  return (
    <section aria-labelledby="leads-title" className="space-y-4 rounded border bg-card p-4" data-guide="embezzlement-leads">
      <div>
        <h3 id="leads-title" className="text-base font-semibold">
          Review{data.matter_title ? `: ${data.matter_title}` : ""}
        </h3>
        <p className="text-sm text-muted-foreground">
          {data.payments_checked.toLocaleString("en-US")} payments checked. Every line opens on its statement. {data.note}
        </p>
      </div>
      <CheckTable checks={data.checks} caseId={caseId} />
      {data.groups && <Coverage coverage={data.coverage} />}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Button size="sm" variant="outline" onClick={() => setShowDone(!showDone)} aria-pressed={showDone}>
          {showDone ? "Hide explained leads" : `Show explained leads (${explained})`}
        </Button>
      </div>
      {data.groups ? (
        <div className="grid gap-3 lg:grid-cols-3" data-guide="embezzlement-lead-groups">
          {GROUPS.map((g) => (
            <div key={g.key} className="min-w-0 space-y-2" aria-label={g.label} role="region">
              <h4 className="text-sm font-semibold">
                {g.label} <span className="font-normal text-muted-foreground">({data.groups![g.key].length})</span>
              </h4>
              {shown(data.groups![g.key]).map((l) => (
                <LeadCard key={l.id} lead={l} caseId={caseId} matterId={matterId} />
              ))}
              {data.groups![g.key].length === 0 && <p className="text-xs text-muted-foreground">No lead here.</p>}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-2">
          {shown(data.leads.map((l) => l.id)).map((l) => (
            <LeadCard key={l.id} lead={l} caseId={caseId} matterId={matterId} />
          ))}
          {data.leads.length === 0 && <p className="text-sm text-muted-foreground">No check raised a lead.</p>}
        </div>
      )}
    </section>
  )
}

function Coverage({ coverage }: { coverage: Record<string, unknown> | null }) {
  if (!coverage) return null
  const words = typeof coverage.words === "string" ? coverage.words : ""
  return (
    <p className="rounded border px-3 py-2 text-sm" data-testid="review-coverage">
      {words}
    </p>
  )
}

function CheckTable({ checks, caseId }: { checks: LeadCheck[]; caseId: string }) {
  const part = (group: LeadCheck["group"], title: string) => (
    <div className="min-w-0 overflow-x-auto">
      <h4 className="text-sm font-semibold">{title}</h4>
      <table className="mt-1 w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th className="py-1 pr-2 font-normal">Check</th>
            <th className="px-1 font-normal">Open</th>
            <th className="px-1 font-normal">Explained</th>
            <th className="px-1 font-normal">Unexplained</th>
            <th className="px-1 font-normal">Needs a record</th>
          </tr>
        </thead>
        <tbody>
          {checks
            .filter((c) => c.group === group)
            .map((c) => (
              <tr key={c.key} className={`border-t align-top ${c.on ? "" : "text-muted-foreground"}`}>
                <td className="py-1 pr-2">
                  <div>{c.label}</div>
                  {c.facts.map((f) => (
                    <div key={f.text} className="text-xs text-muted-foreground">
                      {f.text} <DocLink caseId={caseId} source={f.source} />
                    </div>
                  ))}
                  {c.words && <div className="text-xs text-muted-foreground">{c.words}</div>}
                </td>
                <td className={`px-1 ${c.counts.open ? "font-semibold text-red-700 dark:text-red-300" : ""}`}>{c.on ? c.counts.open : ""}</td>
                <td className="px-1">{c.on ? c.counts.explained : ""}</td>
                <td className="px-1">{c.on ? c.counts.unexplained : ""}</td>
                <td className="px-1">{c.on ? c.counts.needs_record : ""}</td>
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  )
  return (
    <div className="grid gap-3 xl:grid-cols-2" data-guide="embezzlement-lead-checks">
      {part("every", "Checks on every case")}
      {part("fact", "Checks a fact switches on")}
    </div>
  )
}

function LeadCard({ lead, caseId, matterId }: { lead: Lead; caseId: string; matterId: string }) {
  // Decided payments, open or not: a suggestion accepted for part of a lead leaves the lead open, and must still be undoable.
  const decidedCount = lead.counts.explained + lead.counts.unexplained + lead.counts.needs_record
  const decidedIds = lead.lines_shown === lead.line_count ? lead.lines.filter((l) => l.decision).map((l) => l.id) : null
  const { canEdit } = useFinancialAccess()
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState<"" | "explained" | "unexplained" | "needs_record">("")
  const [text, setText] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [line, setLine] = useState<string | null>(null)
  const [more, setMore] = useState<LeadLine[] | null>(null)
  const openIds = lead.lines.filter((l) => !l.decision).map((l) => l.id)
  const target = lead.counts.open > 0 && lead.counts.open < lead.line_count && openIds.length === lead.counts.open ? openIds : null
  const before = lead.marks.before_start
  const weak = lead.proof_totals.weak_count
  const payments = lead.payment_count ?? lead.line_count
  const arrivals = lead.line_count - payments

  const post = async (body: Record<string, unknown>) => {
    setBusy(true)
    setError("")
    try {
      await fetchAPI(leadsUrl(caseId, matterId, `/${lead.id}/decisions`), { method: "POST", body })
      await client.invalidateQueries({ queryKey: ["financial-leads", caseId, matterId] })
      setForm("")
      setText("")
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const loadMore = async () => {
    try {
      const page = linesResponse.parse(await fetchAPI(`${leadsUrl(caseId, matterId, `/${lead.id}/lines`)}&offset=0&limit=1000`))
      setMore(page.lines)
    } catch (e) {
      setError(errorText(e))
    }
  }
  const lines = more ?? lead.lines

  return (
    <article className={`min-w-0 rounded border bg-background p-3 text-sm ${edge(lead)}`} data-testid="lead-card" aria-label={lead.title}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h5 className="font-medium">{lead.title}</h5>
        <span className={lead.status === "explained" ? "text-green-700 dark:text-green-300" : "text-red-700 dark:text-red-300"}>
          {STATUS_WORDS[lead.status]}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">{lead.check_label}</p>
      <p className="mt-1">
        {payments} payment{payments === 1 ? "" : "s"}, {total(lead.proof_totals.counted)}
        {arrivals > 0 && <span className="text-muted-foreground"> (with the {arrivals === 1 ? "line" : `${arrivals} lines`} where the money arrived, not added again)</span>}
        {weak > 0 && (
          <span className="text-muted-foreground">
            {" "}
            (not counted: {weak} payment{weak === 1 ? "" : "s"} whose statement figures do not prove them, {total(lead.proof_totals.weak)})
          </span>
        )}
      </p>
      {lead.group_why && <p className="mt-1 text-xs">Placed here: {lead.group_why}.</p>}
      <p className="mt-1">{lead.explanation}</p>
      <p className="mt-1 text-xs text-muted-foreground">{lead.limitation}</p>
      {lead.lines_changed && (
        <p className="mt-1 text-xs text-red-700 dark:text-red-300">Lines changed since your decision: a payment was corrected. Check the decision still holds.</p>
      )}
      {before.line_ids.length > 0 && before.date && (
        <p className="mt-1 text-xs">
          {before.line_ids.length} of these {before.line_ids.length === 1 ? "is" : "are"} before {dayText(before.date)}, when the access began.{" "}
          <DocLink caseId={caseId} source={before.source} />
        </p>
      )}
      {lead.proposals.map((p) => (
        <div key={`${p.kind}-${p.authority_id ?? ""}`} className="mt-2 rounded border-2 border-dashed border-violet-500 p-2" data-testid="lead-proposal">
          <p>
            <span className="font-medium text-violet-700 dark:text-violet-300">Loupe suggests "explained: {p.label}"</span> for{" "}
            {p.line_ids.length} payment{p.line_ids.length === 1 ? "" : "s"}, {total(p.totals)}. {p.words}.
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            {canEdit && (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => post({ decision: "explained", proposal: p.kind, authority_id: p.authority_id ?? null, line_ids: p.line_ids })}
              >
                Accept for {p.line_ids.length}
              </Button>
            )}
            <DocLink caseId={caseId} source={p.source} />
          </div>
          {!p.source && (p.sources?.length ?? 0) > 1 && (
            <ul className="mt-1 space-y-0.5 text-xs">
              {p.sources!.map((s) => (
                <li key={s.authority_id ?? s.words}>
                  {s.words}. <DocLink caseId={caseId} source={s.source} />
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      {canEdit && (
        <div className="mt-2 flex flex-wrap gap-2">
          {(["explained", "unexplained", "needs_record"] as const).map((d) => (
            <Button key={d} size="sm" variant={form === d ? "secondary" : "outline"} onClick={() => setForm(form === d ? "" : d)} disabled={busy}>
              {STATUS_WORDS[d]}
              {target ? ` (${target.length} open)` : ""}
            </Button>
          ))}
          {decidedCount > 0 && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => post({ decision: "reopened", reason: "Back on the open list", line_ids: decidedIds })}
            >
              Back on the open list{lead.status === "open" ? ` (${decidedCount} decided)` : ""}
            </Button>
          )}
        </div>
      )}
      {form && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            className={`${field} min-w-0 flex-1`}
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label={form === "needs_record" ? "Which record would answer it" : "Why"}
            placeholder={form === "needs_record" ? "Which record would answer it" : form === "explained" ? "The reason, and the document it rests on" : "Why"}
          />
          <Button
            size="sm"
            disabled={busy || !text.trim()}
            onClick={() =>
              post(
                form === "needs_record"
                  ? { decision: form, record: text, line_ids: target }
                  : { decision: form, reason: text, line_ids: target },
              )
            }
          >
            Save
          </Button>
        </div>
      )}
      {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
      <Button size="sm" variant="ghost" className="mt-1 px-0" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide the payments" : `Show the ${lead.line_count} payment${lead.line_count === 1 ? "" : "s"}`}
      </Button>
      {open && (
        <ul className="mt-1 space-y-1">
          {lines.map((l) => (
            <li key={l.id} className="min-w-0 border-t pt-1 text-xs">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="min-w-0 break-words">
                  {dayText(l.date)} · {l.description} · {l.account_label}
                </span>
                <span className={l.proof_class === "p3" ? "text-muted-foreground" : ""}>{money(Number(l.amount_minor), l.currency)}</span>
              </div>
              {l.arrival && (
                <div className="text-muted-foreground">
                  Arrived {dayText(l.arrival.date)} in {l.arrival.account_label}: {l.arrival.description}
                </div>
              )}
              {l.proposals.map((p) => (
                <div key={p.kind} className="mt-0.5 inline-block rounded border border-dashed border-violet-500 px-1 text-violet-700 dark:text-violet-300">
                  Loupe suggests: {p.label}
                </div>
              ))}
              {l.decision && (
                <div className={l.decision.decision === "explained" ? "text-green-700 dark:text-green-300" : "text-red-700 dark:text-red-300"}>
                  {l.decision.label} by {l.decision.set_by}
                  {l.decision.set_at ? ` on ${dayText(l.decision.set_at)}` : ""}: {l.decision.reason}
                  {l.decision.lines_changed ? " (this payment was corrected since)" : ""}
                </div>
              )}
              <button type="button" className="text-primary underline underline-offset-2" onClick={() => setLine(l.id)}>
                Open the statement line
              </button>
            </li>
          ))}
          {lead.line_count > lines.length && (
            <li>
              <Button size="sm" variant="outline" onClick={loadMore}>
                Show all {lead.line_count} payments ({lines.length} shown)
              </Button>
            </li>
          )}
        </ul>
      )}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </article>
  )
}
