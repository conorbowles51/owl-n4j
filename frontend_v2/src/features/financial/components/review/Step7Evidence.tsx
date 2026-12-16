import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { citationHref } from "../../lib/judgements"
import { minorText } from "../../lib/matters"

/** Cards and lists of The case (step 7, Step7Case.tsx) for evidence beyond the statements: a hit filed under the part it
 * supports by a rule shown on its card, what was not filed, what each kind of evidence held, and Loupe's readings of
 * documents for a person to confirm.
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
  /** Against the brief: from it, outside it or against it, with why (null with no brief). */
  group?: string | null
  group_why?: string | null
  /** Graph facts read from this page: a model's readings of the page's words, shown under it, not as hits. */
  graph_facts?: { id: string; title: string; words: string; read_by: string | null }[]
}
export type Search = { id: string; origin: string; label: string; forms: { form: string; how: string }[]; why: string; hits: number }
export type Kind = { kind: string; label: string; items: number | null; searched: number | null; matched: number; not_read: string[]; missing?: string; note?: string; failed?: string | null; grouped?: number }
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
const PAGE = 50
const FIRST = 3

const ORIGIN_WORDS: Record<string, string> = {
  person: "People",
  account: "Accounts",
  address: "Addresses",
  date: "Dates",
  amount: "Amounts",
  part: "Words of each part",
  brief: "From your brief",
}

export function evidenceUrl(caseId: string, matterId: string, extra = "") {
  return `/api/financial/evidence-parts${extra}?case_id=${encodeURIComponent(caseId)}&matter_id=${encodeURIComponent(matterId)}`
}

export function hrefFor(caseId: string, cite: string | null) {
  if (!cite) return null
  if (cite.startsWith("/")) return cite
  return citationHref(caseId, cite)
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

export function NotFiled({ caseId, matterId, page }: { caseId: string; matterId: string; page: { count: number; hits: EvidenceHit[] } }) {
  const [open, setOpen] = useState(false)
  if (!page.count) return <p className="text-xs text-muted-foreground">Every item found fits a part.</p>
  return (
    <div className="min-w-0 rounded border border-dashed bg-muted/30 p-3" data-tour="evidence-not-filed">
      <button type="button" className="text-sm font-medium underline-offset-2 hover:underline" onClick={() => setOpen(!open)}>
        Not filed under a part: {page.count} {page.count === 1 ? "item" : "items"} {open ? "(hide)" : "(show)"}
      </button>
      <p className="text-xs text-muted-foreground">Found by a search, but no rule fits its words. Kept and counted, never dropped.</p>
      {open && <HitList caseId={caseId} matterId={matterId} first={page.hits} count={page.count} part={0} />}
    </div>
  )
}

/** A list of hits with its first page and full count; more are read page by page from the server. */
export function HitList({ caseId, matterId, first, count, part, group }: { caseId: string; matterId: string; first: EvidenceHit[]; count: number; part: number; group?: string | null }) {
  const [more, setMore] = useState<EvidenceHit[]>([])
  const [visible, setVisible] = useState(part === 0 ? PAGE : FIRST)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const loaded = [...first, ...more]
  const shown = Math.min(visible, loaded.length)
  const next = async () => {
    setError("")
    const want = Math.min(visible + PAGE, count)
    if (want > loaded.length) {
      setBusy(true)
      try {
        const page = (await fetchAPI(
          `${evidenceUrl(caseId, matterId, "/case/evidence")}&part=${part}&offset=${loaded.length}${group ? `&group=${group}` : ""}`,
          { timeout: 240000 },
        )) as { hits: EvidenceHit[] }
        setMore([...more, ...page.hits])
      } catch (e) {
        setError(errorText(e))
        return
      } finally {
        setBusy(false)
      }
    }
    setVisible(want)
  }
  return (
    <>
      <ul className="mt-2 space-y-2">
        {loaded.slice(0, shown).map((h) => (
          <HitCard key={h.id} caseId={caseId} hit={h} />
        ))}
      </ul>
      {shown < count && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">
            Showing {shown} of {count}.
          </span>
          <Button size="sm" variant="outline" disabled={busy} onClick={next} data-tour="evidence-show-more">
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

export function HitCard({ caseId, hit }: { caseId: string; hit: EvidenceHit }) {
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
      <p className="mt-1 line-clamp-6 break-words" title={hit.words}>{hit.words}</p>
      {hit.read_by && <p className="text-xs text-muted-foreground">{hit.read_by}</p>}
      <details className="mt-1 text-xs text-muted-foreground">
        <summary className="cursor-pointer">Why it is here</summary>
        {hit.rules.length > 0 && (
          <div>Filed because it {hit.rules.map((r) => r.label.charAt(0).toLowerCase() + r.label.slice(1)).join("; ")}.</div>
        )}
        {hit.group_why && <div>{hit.group_why}.</div>}
        Found by:{" "}
        {hit.matched.map((m, i) => (
          <span key={m.search_id}>
            {i ? "; " : ""}"{m.form}" ({m.how})
          </span>
        ))}
      </details>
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
      {href && (
        <a className="text-xs text-primary underline underline-offset-2" href={href} target="_blank" rel="noopener noreferrer" data-tour="evidence-open-source">
          Open {hit.opens}
        </a>
      )}
    </li>
  )
}

const DECIDED: Record<string, string> = { confirmed: "Confirmed", rejected: "Rejected" }

export function ReadingCard({ caseId, matterId, reading: r, canEdit }: { caseId: string; matterId: string; reading: Reading; canEdit: boolean }) {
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
      await client.invalidateQueries({ queryKey: ["financial-case-parts", caseId, matterId] })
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

export function Coverage({ kinds }: { kinds: Kind[] }) {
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

export function Searches({ searches }: { searches: Search[] }) {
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

export function Rules({ rules, headings }: { rules: { rule: string; part: number; label: string }[]; headings: Record<number, string> }) {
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
