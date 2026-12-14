import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { citationHref } from "../../lib/judgements"
import { minorText } from "../../lib/matters"

/** The case (step 7 of the Embezzlement review), evidence beyond the statements: the matter's searches run over every
 * kind of evidence in the case, each hit filed under the part it supports by a rule shown on its card, with what was
 * not filed, what each kind of evidence held, and Loupe's readings of documents for a person to confirm.
 *
 * Colours carry one meaning each: dashed violet = Loupe suggests (a reading not confirmed); grey = not counted, with
 * its reason. Nothing here is a finding. */

export type EvidenceHit = {
  id: string
  kind: string
  kind_label: string
  title: string
  page: number | null
  cite: string | null
  opens: string
  words: string
  record_label: string | null
  read_by: string | null
  parts: number[]
  rules: { rule: string; part: number; label: string }[]
  matched: { search_id: string; search: string; origin: string; form: string; how: string }[]
  /** Graph facts read from this page: a model's readings of the page's words, shown under it, not as hits. */
  graph_facts?: { id: string; title: string; words: string; read_by: string | null }[]
}
type HitPage = { count: number; shown: number; offset: number; hits: EvidenceHit[]; by_kind: { kind: string; label: string; count: number }[] }
export type EvidencePart = HitPage & { part: number; heading: string; empty?: string }
type Search = { id: string; origin: string; label: string; forms: { form: string; how: string }[]; why: string; hits: number }
type Kind = { kind: string; label: string; items: number | null; searched: number | null; matched: number; not_read: string[]; missing?: string; note?: string; failed?: string | null; grouped?: number }
export type Reading = {
  key: string
  rule: string
  rule_label: string
  summary: string
  quote: string
  file: string
  page: number
  cite: string
  complete: boolean
  read_from: string | null
  status: "open" | "confirmed" | "rejected"
  resolved_by?: string | null
  resolution_reason?: string | null
  lines?: { id: string; date: string | null; description: string; amount_minor: number; currency: string; account_label: string }[]
}
export type EvidenceView = {
  searches: Search[]
  searches_from_brief: number
  parts: EvidencePart[]
  not_filed: HitPage
  total: number
  kinds: Kind[]
  rules: { rule: string; part: number; label: string }[]
  readings: { items: Reading[]; limitation: string; counts: Record<string, number> }
  notes: string[]
  note: string
}

const ORIGIN_WORDS: Record<string, string> = {
  person: "People",
  account: "Accounts",
  address: "Addresses",
  date: "Dates",
  amount: "Amounts",
  part: "Words of each part",
  brief: "From your brief",
}

function evidenceUrl(caseId: string, matterId: string, extra = "") {
  return `/api/financial/evidence-parts${extra}?case_id=${encodeURIComponent(caseId)}&matter_id=${encodeURIComponent(matterId)}`
}

function hrefFor(caseId: string, cite: string | null) {
  if (!cite) return null
  if (cite.startsWith("/")) return cite
  return citationHref(caseId, cite)
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

export function Step7Evidence({ caseId, matter, canEdit }: { caseId: string; matter: { id: string }; canEdit: boolean }) {
  const view = useQuery({
    queryKey: ["financial-evidence-parts", caseId, matter.id],
    queryFn: async () => (await fetchAPI(evidenceUrl(caseId, matter.id))) as EvidenceView,
  })
  if (view.isLoading) return <p className="text-sm text-muted-foreground">Searching the case's evidence...</p>
  if (view.error) return <p className="text-sm text-destructive">The evidence could not be searched: {errorText(view.error)}</p>
  const data = view.data
  if (!data) return null
  return (
    <section className="min-w-0 space-y-4" data-tour="evidence-by-part" data-guide="evidence-by-part">
      <div className="space-y-1">
        <h3 className="text-base font-semibold">Evidence beyond the statements</h3>
        <p className="text-sm text-muted-foreground">{data.note}</p>
        <p className="text-sm" data-testid="evidence-total">
          {data.total} {data.total === 1 ? "item" : "items"} found by {data.searches.length} searches
          {data.searches_from_brief ? ` (${data.searches_from_brief} from your brief)` : ""}.
        </p>
        {data.notes.map((n) => (
          <p key={n} className="text-xs text-muted-foreground">
            {n}
          </p>
        ))}
      </div>
      <Readings caseId={caseId} matterId={matter.id} readings={data.readings} canEdit={canEdit} />
      <div className="grid min-w-0 gap-3 lg:grid-cols-2" data-tour="evidence-parts">
        {data.parts.map((p) => (
          <PartSection key={p.part} caseId={caseId} matterId={matter.id} part={p} />
        ))}
      </div>
      <NotFiled caseId={caseId} matterId={matter.id} page={data.not_filed} />
      <Coverage kinds={data.kinds} />
      <Searches searches={data.searches} />
      <Rules rules={data.rules} headings={Object.fromEntries(data.parts.map((p) => [p.part, p.heading]))} />
    </section>
  )
}

function PartSection({ caseId, matterId, part }: { caseId: string; matterId: string; part: EvidencePart }) {
  return (
    <div className="min-w-0 rounded border bg-card p-3" data-tour={`evidence-part-${part.part}`} data-testid={`evidence-part-${part.part}`}>
      <h4 className="font-medium">{part.heading}</h4>
      <p className="text-xs text-muted-foreground">
        {part.count} {part.count === 1 ? "item" : "items"}
        {part.by_kind.length ? `: ${part.by_kind.map((k) => `${k.count} ${k.label.toLowerCase()}`).join(", ")}` : ""}
      </p>
      {part.empty && <p className="mt-1 text-sm text-muted-foreground">{part.empty}</p>}
      <HitList caseId={caseId} matterId={matterId} first={part} part={part.part} />
    </div>
  )
}

function NotFiled({ caseId, matterId, page }: { caseId: string; matterId: string; page: HitPage }) {
  const [open, setOpen] = useState(false)
  if (!page.count) return <p className="text-xs text-muted-foreground">Every item found fits a part.</p>
  return (
    <div className="min-w-0 rounded border border-dashed bg-muted/30 p-3" data-tour="evidence-not-filed">
      <button type="button" className="text-sm font-medium underline-offset-2 hover:underline" onClick={() => setOpen(!open)}>
        Not filed under a part: {page.count} {page.count === 1 ? "item" : "items"} {open ? "(hide)" : "(show)"}
      </button>
      <p className="text-xs text-muted-foreground">Found by a search, but no rule fits its words. Kept and counted, never dropped.</p>
      {open && <HitList caseId={caseId} matterId={matterId} first={page} part={0} />}
    </div>
  )
}

function HitList({ caseId, matterId, first, part }: { caseId: string; matterId: string; first: HitPage; part: number }) {
  const [pages, setPages] = useState<EvidenceHit[][]>([first.hits])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const shown = pages.reduce((n, p) => n + p.length, 0)
  const more = async () => {
    setBusy(true)
    setError("")
    try {
      const next = (await fetchAPI(`${evidenceUrl(caseId, matterId)}&part=${part}&offset=${shown}`)) as EvidenceView
      const page = part === 0 ? next.not_filed : next.parts.find((p) => p.part === part)
      setPages([...pages, page?.hits ?? []])
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <ul className="mt-2 space-y-2">
        {pages.flat().map((h) => (
          <HitCard key={h.id} caseId={caseId} hit={h} />
        ))}
      </ul>
      {shown < first.count && (
        <div className="mt-2 flex items-center gap-2 text-xs">
          <span className="text-muted-foreground">
            Showing {shown} of {first.count}.
          </span>
          <Button size="sm" variant="outline" disabled={busy} onClick={more} data-tour="evidence-show-more">
            Show more
          </Button>
          {error && <span className="text-destructive">{error}</span>}
        </div>
      )}
    </>
  )
}

function grouped(count?: number) {
  if (!count) return ""
  return count === 1
    ? " 1 is shown under the document page it was read from."
    : ` ${count} are shown under the document pages they were read from.`
}

function HitCard({ caseId, hit }: { caseId: string; hit: EvidenceHit }) {
  const href = hrefFor(caseId, hit.cite)
  return (
    <li className={`min-w-0 rounded p-2 text-sm ${hit.read_by ? "border border-dashed border-status-model" : "border"}`} data-testid="evidence-hit">
      <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
        <span className="rounded bg-muted px-1">{hit.kind_label}</span>
        <span className="break-all">
          {hit.title}
          {hit.page ? `, page ${hit.page}` : ""}
        </span>
      </div>
      {hit.record_label && <div className="text-xs text-muted-foreground">{hit.record_label}</div>}
      <p className="mt-1 break-words">{hit.words}</p>
      {hit.read_by && <p className="text-xs text-muted-foreground">{hit.read_by}</p>}
      <div className="mt-1 text-xs text-muted-foreground">
        Found by:{" "}
        {hit.matched.map((m, i) => (
          <span key={m.search_id}>
            {i ? "; " : ""}"{m.form}" ({m.how})
          </span>
        ))}
      </div>
      {hit.graph_facts && hit.graph_facts.length > 0 && (
        <details className="mt-1 rounded border border-dashed border-status-model p-1 text-xs" data-testid="evidence-graph-facts">
          <summary className="cursor-pointer text-muted-foreground">
            {hit.graph_facts.length} graph {hit.graph_facts.length === 1 ? "fact" : "facts"} read from this page
          </summary>
          <ul className="mt-1 space-y-1">
            {hit.graph_facts.map((f) => (
              <li key={f.id} className="break-words">
                {f.title && <span className="font-medium">{f.title}: </span>}
                {f.words}
                {f.read_by && <span className="block text-muted-foreground">{f.read_by}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
      {hit.rules.length > 0 && (
        <div className="text-xs text-muted-foreground">
          Filed because it {hit.rules.map((r) => r.label.charAt(0).toLowerCase() + r.label.slice(1)).join("; ")}
        </div>
      )}
      {href && (
        <a className="text-xs text-primary underline underline-offset-2" href={href} target="_blank" rel="noopener noreferrer" data-tour="evidence-open-source">
          Open {hit.opens}
        </a>
      )}
    </li>
  )
}

function Readings({ caseId, matterId, readings, canEdit }: { caseId: string; matterId: string; readings: EvidenceView["readings"]; canEdit: boolean }) {
  if (!readings.items.length)
    return <p className="text-xs text-muted-foreground">Loupe read no approval limit, agreed pay, gift clause, signing date or move into care in the case's documents.</p>
  return (
    <div className="min-w-0 space-y-2" data-tour="evidence-readings">
      <h4 className="font-medium">What the documents say, as Loupe read them</h4>
      <p className="text-xs text-muted-foreground">{readings.limitation}</p>
      <ul className="space-y-2">
        {readings.items.map((r) => (
          <ReadingCard key={r.key} caseId={caseId} matterId={matterId} reading={r} canEdit={canEdit} />
        ))}
      </ul>
    </div>
  )
}

const DECIDED: Record<string, string> = { confirmed: "Confirmed", rejected: "Rejected" }

function ReadingCard({ caseId, matterId, reading: r, canEdit }: { caseId: string; matterId: string; reading: Reading; canEdit: boolean }) {
  const client = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [line, setLine] = useState(r.lines?.length === 1 ? r.lines[0].id : "")
  const href = hrefFor(caseId, r.cite)
  const act = async (what: "confirm" | "reject" | "reopen") => {
    setBusy(true)
    setError("")
    try {
      await fetchAPI(`/api/financial/evidence-parts/readings/${what}?case_id=${encodeURIComponent(caseId)}`, {
        method: "POST",
        body: { key: r.key, matter_id: matterId, ...(line ? { line_id: line } : {}) },
      })
      await client.invalidateQueries({ queryKey: ["financial-evidence-parts", caseId, matterId] })
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const open = r.status === "open"
  return (
    <li
      className={`min-w-0 rounded p-2 text-sm ${open ? "border-2 border-dashed border-status-model" : "border"}`}
      data-testid="evidence-reading"
    >
      <div className="text-xs text-violet-700 dark:text-violet-300">
        {open ? "Loupe's reading, not confirmed" : DECIDED[r.status]}
        {r.resolved_by ? ` by ${r.resolved_by}` : ""} · {r.rule_label}
      </div>
      <div className="font-medium">{r.summary}</div>
      <blockquote className="mt-1 break-words border-l-2 pl-2 text-xs text-muted-foreground">"{r.quote}"</blockquote>
      {r.read_from && <p className="text-xs text-muted-foreground">The page's words: {r.read_from.charAt(0).toLowerCase() + r.read_from.slice(1)}.</p>}
      {r.lines && r.lines.length > 0 && (
        <label className="mt-1 block text-xs">
          Statement line
          <select className="ml-2 max-w-full rounded border bg-background px-1" value={line} onChange={(e) => setLine(e.target.value)} disabled={!open}>
            <option value="">Choose</option>
            {r.lines.map((l) => (
              <option key={l.id} value={l.id}>
                {l.date} {l.description} {minorText(l.amount_minor, l.currency)}
              </option>
            ))}
          </select>
        </label>
      )}
      {!r.complete && open && (
        <p className="text-xs text-muted-foreground">
          {r.rule === "check_image_pair"
            ? "No statement line has this check's number, amount and date."
            : "No cap and no habit are stated: enter what the clause allows by hand on Who's who, citing this page."}
        </p>
      )}
      <div className="mt-1 flex flex-wrap items-center gap-2">
        {href && (
          <a className="text-xs text-primary underline underline-offset-2" href={href} target="_blank" rel="noopener noreferrer">
            Open {r.file}, page {r.page}
          </a>
        )}
        {canEdit && open && (
          <>
            <Button size="sm" disabled={busy || !r.complete} onClick={() => act("confirm")} data-tour="evidence-reading-confirm">
              Confirm
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => act("reject")} data-tour="evidence-reading-reject">
              Reject
            </Button>
          </>
        )}
        {canEdit && r.status === "rejected" && (
          <Button size="sm" variant="outline" disabled={busy} onClick={() => act("reopen")}>
            Reopen
          </Button>
        )}
        {error && <span className="text-xs text-destructive">{error}</span>}
      </div>
    </li>
  )
}

function Coverage({ kinds }: { kinds: Kind[] }) {
  return (
    <div className="min-w-0 rounded border p-3 text-sm" data-tour="evidence-coverage">
      <h4 className="font-medium">What was searched</h4>
      <ul className="mt-1 space-y-1">
        {kinds.map((k) => (
          <li key={k.kind} className="break-words">
            <span className="font-medium">{k.label}:</span>{" "}
            {k.failed
              ? `could not be read (${k.failed}).`
              : k.missing
                ? k.missing
                : k.note
                  ? `${k.matched} found. ${k.note}`
                  : `${k.searched} of ${k.items} searched, ${k.matched} found.${grouped(k.grouped)}`}
            {k.not_read.length > 0 && (
              <span className="text-muted-foreground">
                {" "}
                Not read yet, so not searched: {k.not_read.join(", ")}. Process them on Evidence to search them.
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function Searches({ searches }: { searches: Search[] }) {
  const [open, setOpen] = useState(false)
  const groups = Object.entries(ORIGIN_WORDS).map(([origin, label]) => [label, searches.filter((s) => s.origin === origin)] as const)
  return (
    <div className="min-w-0 rounded border p-3 text-sm" data-tour="evidence-searches">
      <button type="button" className="font-medium underline-offset-2 hover:underline" onClick={() => setOpen(!open)}>
        What was looked for: {searches.length} searches {open ? "(hide)" : "(show)"}
      </button>
      {open &&
        groups
          .filter(([, list]) => list.length)
          .map(([label, list]) => (
            <div key={label} className="mt-2">
              <div className="text-xs font-medium text-muted-foreground">{label}</div>
              <ul className="space-y-0.5">
                {list.map((s) => (
                  <li key={s.id} className="break-words text-xs">
                    {s.forms.map((f) => `"${f.form}"`).join(", ")}: {s.hits} found
                    <span className="text-muted-foreground"> ({s.why})</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
    </div>
  )
}

function Rules({ rules, headings }: { rules: { rule: string; part: number; label: string }[]; headings: Record<number, string> }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="min-w-0 text-xs" data-tour="evidence-rules">
      <button type="button" className="underline-offset-2 hover:underline" onClick={() => setOpen(!open)}>
        How items are filed {open ? "(hide)" : "(show)"}
      </button>
      {open && (
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {rules.map((r) => (
            <li key={r.rule}>
              {headings[r.part]}: {r.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
