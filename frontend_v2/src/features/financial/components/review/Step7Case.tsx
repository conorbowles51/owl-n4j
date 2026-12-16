import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { downloadProtectedFile } from "@/lib/protected-file"
import { Button } from "@/components/ui/button"
import { openCorroborate } from "@/features/leads/open"
import { searchCase } from "@/features/search/api"
import { GROUP_NAMES } from "@/features/search/lib/search-words"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { leadsUrl, linesResponse } from "../../lib/leads"
import { dayText, minorText } from "../../lib/matters"
import { errorText, evidenceUrl, hrefFor } from "../../lib/evidence-parts"
import { Coverage, HitList, NotFiled, ReadingCard, Rules, Searches, type EvidenceHit, type Kind, type Reading, type Search } from "./Step7Evidence"
import type { StepProps } from "./steps"

/** The case (step 7 of the Embezzlement review): the four parts side by side, each with every item the matter holds for
 * it, what Loupe found beside the statements, and what to look for. An item under two parts is one item, shown twice and
 * counted once. The page files and lists; it never says a part is made out.
 *
 * Colours carry one meaning each: red = ask about it, green = explained with its document, grey = not counted with its
 * reason, dashed violet = Loupe suggests. */

type Group = "from" | "outside" | "against"
type Colour = "ask" | "explained" | "entered" | "suggested" | "not_counted"
type CaseLine = { id: string; date: string | null; description: string; amount_minor: number | string; currency: string; direction: string; account_label: string | null }
export type CaseItem = {
  id: string
  parts: number[]
  kind: string
  kind_label: string
  colour: Colour
  title: string
  words: string
  detail?: string | null
  limitation?: string | null
  found_by?: { lead_id: string; check: string; label: string; title: string; why: string }[]
  decided?: string[]
  suggested?: { label: string; words: string; lines: number }[]
  confirmed?: { title: string; by: string | null }[]
  group?: string | null
  group_why?: string | null
  lines?: CaseLine[]
  line_count: number
  payment_ids?: string[]
  arrival_ids?: string[]
  first_date?: string | null
  last_date?: string | null
  sources?: { cite?: string | null; href?: string | null; label: string; text?: string }[]
  by?: string | null
  quote?: string | null
  reading?: Reading
  dossiers?: { id: string; name: string }[]
  opens_who?: boolean
  opens_brief?: boolean
  opens_total?: boolean
}
export type LookFor = {
  id: string
  text: string
  record: string
  searches: string[]
  from_brief: boolean
  quote: string | null
  payment_ids: string[]
  account_ids: string[]
  date_from: string | null
  date_to: string | null
}
export type CasePart = {
  part: number
  heading: string
  status: { key: "found" | "against" | "nothing"; words: string; total: number; by_kind: { label: string; count: number }[]; against: string[]; suggested: number }
  look_for: LookFor[]
  item_ids: string[]
  evidence_count: number
  evidence: { group: string | null; count: number; hits: EvidenceHit[] }[]
}
export type CaseView = {
  groups: Record<Group, string> | null
  parts: CasePart[]
  items: Record<string, CaseItem>
  unplaced: { id: string; title: string; check_label: string }[]
  not_filed: { count: number; hits: EvidenceHit[] }
  rejected_readings: Reading[]
  searches: Search[]
  kinds: Kind[]
  rules: { rule: string; part: number; label: string }[]
  total: number
  notes: string[]
  sentence: string
}

const FIRST = 3
const EDGE: Record<Colour, string> = {
  ask: "border border-l-4 border-l-red-600",
  explained: "border border-l-4 border-l-green-600",
  entered: "border",
  suggested: "border-2 border-dashed border-status-model",
  not_counted: "border bg-muted/40 text-muted-foreground",
}
const STATE: Record<Colour, string> = {
  ask: "Ask about it",
  explained: "Explained",
  entered: "",
  suggested: "Loupe suggests, not confirmed",
  not_counted: "Not counted",
}
const LEGEND: { colour: Colour; label: string }[] = [
  { colour: "ask", label: "Ask about it" },
  { colour: "explained", label: "Explained with its document" },
  { colour: "not_counted", label: "Not counted, with its reason" },
  { colour: "suggested", label: "Loupe suggests" },
]
const GROUP_ORDER: Group[] = ["from", "outside", "against"]
const casePath = (caseId: string, path: string) => `/cases/${encodeURIComponent(caseId)}/${path}`
const linkClass = "text-primary underline underline-offset-2"
const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`

export function Step7Case({ caseId, matter, canEdit, onStep }: StepProps) {
  const [line, setLine] = useState<string | null>(null)
  const view = useQuery({
    queryKey: ["financial-case-parts", caseId, matter.id],
    queryFn: async () => (await fetchAPI(evidenceUrl(caseId, matter.id, "/case"), { timeout: 240000 })) as CaseView,
  })
  if (view.isPending)
    return (
      <p className="text-sm text-muted-foreground" role="status">
        Putting the four parts together from the statements and every other kind of evidence. This can take up to a minute.
      </p>
    )
  if (view.isError)
    return (
      <div role="alert" className="space-y-2 text-sm">
        <p className="text-red-700 dark:text-red-300">{errorText(view.error)}</p>
        <Button size="sm" variant="outline" onClick={() => view.refetch()}>
          Try again
        </Button>
      </div>
    )
  const v = view.data
  const headings = Object.fromEntries(v.parts.map((p) => [p.part, p.heading])) as Record<number, string>
  const phones = v.kinds.some((k) => k.kind === "phone" && !!k.items)
  return (
    <div className="min-w-0 space-y-4" data-guide="evidence-by-part" data-tour="case-board">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <h3 className="text-sm font-semibold">The case, part by part</h3>
          <p className="text-sm">{v.sentence}</p>
        </div>
        <ExportButtons caseId={caseId} matterId={matter.id} />
      </div>
      <ul className="flex flex-wrap gap-2 text-xs" aria-label="What the colours mean" data-tour="case-colours">
        {LEGEND.map((l) => (
          <li key={l.colour} className={`rounded px-2 py-0.5 ${EDGE[l.colour]}`}>
            {l.label}
          </li>
        ))}
      </ul>
      <div className="grid min-w-0 grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {v.parts.map((p) => (
          <PartColumn key={p.part} caseId={caseId} matterId={matter.id} part={p} view={v} headings={headings} phones={phones} canEdit={canEdit} onStep={onStep} onLine={setLine} />
        ))}
      </div>
      {v.unplaced.length > 0 && (
        <div className="rounded border p-3 text-sm" data-testid="case-unplaced">
          <p className="font-medium">Found by a check, under no part yet</p>
          <ul className="list-disc pl-5">
            {v.unplaced.map((l) => (
              <li key={l.id}>
                {l.title} ({l.check_label})
              </li>
            ))}
          </ul>
        </div>
      )}
      {v.rejected_readings.length > 0 && (
        <details className="rounded border p-3 text-sm" data-tour="case-rejected-readings">
          <summary className="cursor-pointer font-medium">{plural(v.rejected_readings.length, "reading")} of Loupe&apos;s rejected</summary>
          <ul className="mt-2 space-y-2">
            {v.rejected_readings.map((r) => (
              <ReadingCard key={r.key} caseId={caseId} matterId={matter.id} reading={r} canEdit={canEdit} />
            ))}
          </ul>
        </details>
      )}
      <NotFiled caseId={caseId} matterId={matter.id} page={v.not_filed} />
      <Coverage kinds={v.kinds} />
      <Searches searches={v.searches} />
      <Rules rules={v.rules} headings={headings} />
      {v.notes.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
          {v.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}

function ExportButtons({ caseId, matterId }: { caseId: string; matterId: string }) {
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const save = async (format: "pdf" | "xlsx") => {
    setBusy(format)
    setError("")
    try {
      await downloadProtectedFile(`${evidenceUrl(caseId, matterId, "/case/export")}&format=${format}`, `the-case.${format}`)
    } catch {
      setError(format === "pdf" ? "The PDF could not be made. A case with more than 6,000 statement lines needs the workbook." : "The workbook could not be made. Try again in a minute.")
    } finally {
      setBusy("")
    }
  }
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => save("pdf")} data-tour="case-export-pdf">
          {busy === "pdf" ? "Making the PDF…" : "Export PDF"}
        </Button>
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => save("xlsx")} data-tour="case-export-workbook">
          {busy === "xlsx" ? "Making the workbook…" : "Export workbook"}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  )
}

type Shared = Pick<StepProps, "caseId" | "canEdit" | "onStep"> & { matterId: string; headings: Record<number, string>; onLine: (id: string) => void }

function PartColumn({ part: p, view, phones, ...shared }: Shared & { part: CasePart; view: CaseView; phones: boolean }) {
  const items = p.item_ids.map((id) => view.items[id]).filter(Boolean)
  const groups = view.groups
  const sections = groups
    ? GROUP_ORDER.map((g) => ({ key: g as string | null, label: groups[g], items: items.filter((i) => i.group === g), hits: p.evidence.find((e) => e.group === g) }))
    : [{ key: null, label: "", items, hits: p.evidence[0] }]
  return (
    <section className="min-w-0 space-y-3 rounded border bg-card p-3" aria-label={p.heading} data-testid={`case-part-${p.part}`} data-tour={`case-part-${p.part}`}>
      <div>
        <h4 className="font-semibold">{p.heading}</h4>
        <p className="text-sm font-medium">{p.status.words}</p>
        {p.status.by_kind.length > 0 && (
          <ul className="mt-1 flex flex-wrap gap-1 text-xs">
            {p.status.by_kind.map((k) => (
              <li key={k.label} className="rounded bg-muted px-1.5 py-0.5">
                {k.label}: {k.count}
              </li>
            ))}
          </ul>
        )}
        {p.status.against.length > 0 && <p className="mt-1 text-xs">Against: {p.status.against.join(", ")}.</p>}
        {p.status.suggested > 0 && (
          <p className="mt-1 text-xs text-violet-700 dark:text-violet-300">
            {plural(p.status.suggested, "suggestion")} of Loupe&apos;s not confirmed, not in these counts.
          </p>
        )}
      </div>
      {p.look_for.length > 0 && (
        <ul className="space-y-2" aria-label={`Look for: ${p.heading}`}>
          {p.look_for.map((c) => (
            <LookCard key={c.id} caseId={shared.caseId} card={c} heading={p.heading} phones={phones} />
          ))}
        </ul>
      )}
      {sections.map((s) => (
        <div key={s.key ?? "all"} data-testid={`case-part-${p.part}-${s.key ?? "all"}`}>
          {s.label && (
            <h5 className="border-b pb-1 text-sm font-medium">
              {s.label} ({s.items.length + (s.hits?.count ?? 0)})
            </h5>
          )}
          <ItemList items={s.items} part={p.part} {...shared} />
          {s.hits && s.hits.count > 0 && (
            <>
              <h6 className="mt-3 text-xs font-medium text-muted-foreground">Found in the other evidence ({s.hits.count})</h6>
              <HitList caseId={shared.caseId} matterId={shared.matterId} first={s.hits.hits} count={s.hits.count} part={p.part} group={s.key} />
            </>
          )}
          {s.items.length === 0 && !s.hits?.count && <p className="mt-1 text-xs text-muted-foreground">Nothing here.</p>}
        </div>
      ))}
    </section>
  )
}

function ItemList({ items, part, ...shared }: Shared & { items: CaseItem[]; part: number }) {
  const [visible, setVisible] = useState(FIRST)
  return (
    <>
      <ul className="mt-2 space-y-2">
        {items.slice(0, visible).map((i) =>
          i.reading && i.colour === "suggested" ? (
            <ReadingCard key={i.id} caseId={shared.caseId} matterId={shared.matterId} reading={i.reading} canEdit={shared.canEdit} />
          ) : (
            <ItemCard key={i.id} item={i} part={part} {...shared} />
          ),
        )}
      </ul>
      {items.length > visible && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">
            Showing {visible} of {items.length}.
          </span>
          <Button size="sm" variant="outline" onClick={() => setVisible(items.length)} data-tour="case-show-more">
            Show all
          </Button>
        </div>
      )}
    </>
  )
}

function ItemCard({ item: i, part, caseId, matterId, headings, canEdit, onStep, onLine }: Shared & { item: CaseItem; part: number }) {
  const also = i.parts.filter((p) => p !== part)
  const checks = [...new Set((i.found_by ?? []).map((f) => f.label))]
  const payments = (i.payment_ids ?? []).filter((id) => !(i.arrival_ids ?? []).includes(id))
  return (
    <li className={`min-w-0 rounded p-2 text-sm ${EDGE[i.colour]}`} data-testid="case-item" data-item={i.id}>
      <div className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
        <span className="rounded bg-muted px-1">{i.kind_label}</span>
        {STATE[i.colour] && <span className={i.colour === "suggested" ? "text-violet-700 dark:text-violet-300" : ""}>{STATE[i.colour]}</span>}
        {also.length > 0 && <span>Also under: {also.map((p) => headings[p]).join(", ")}</span>}
      </div>
      <div className="break-words font-medium">{i.title}</div>
      {i.words && <p className="break-words">{i.words}</p>}
      {i.quote && <blockquote className="mt-1 break-words border-l-2 pl-2 text-xs text-muted-foreground">&quot;{i.quote}&quot;</blockquote>}
      {(i.decided ?? []).map((d) => (
        <p key={d} className="text-xs">
          Reason given: {d}
        </p>
      ))}
      {(i.suggested ?? []).map((s) => (
        <p key={s.label + s.words} className="mt-1 rounded border border-dashed border-status-model px-1 text-xs text-violet-700 dark:text-violet-300">
          Loupe suggests {s.label}, {plural(s.lines, "line")}: {s.words}.
        </p>
      ))}
      {(i.confirmed ?? []).map((c) => (
        <p key={c.title} className="text-xs">
          Confirmed on Who&apos;s who: {c.title}
          {c.by ? `. ${c.by}.` : ""}
        </p>
      ))}
      <Sources caseId={caseId} sources={i.sources ?? []} />
      {(i.dossiers ?? []).length > 0 && (
        <p className="text-xs">
          Dossier:{" "}
          {i.dossiers!.map((d, n) => (
            <span key={d.id}>
              {n ? ", " : ""}
              <a className={linkClass} href={casePath(caseId, `dossiers?dossier=${encodeURIComponent(d.id)}`)} target="_blank" rel="noopener noreferrer" data-tour="case-open-dossier">
                {d.name}
              </a>
            </span>
          ))}
        </p>
      )}
      <Lines caseId={caseId} matterId={matterId} item={i} onLine={onLine} />
      {(i.detail || i.limitation || checks.length > 0 || i.group_why || i.by) && (
        <details className="mt-1 text-xs text-muted-foreground">
          <summary className="cursor-pointer">Why it is here</summary>
          {i.detail && <p>{i.detail}</p>}
          {checks.length > 0 && <p>Found by: {checks.join("; ")}.</p>}
          {i.group_why && <p>{i.group_why}.</p>}
          {i.by && <p>{i.by}.</p>}
          {i.limitation && <p>{i.limitation}</p>}
        </details>
      )}
      {(payments.length > 0 || i.opens_who || i.opens_brief || i.opens_total) && (
        <div className="mt-1 flex flex-wrap gap-2">
          {payments.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              data-tour="case-item-corroborate"
              onClick={() =>
                openCorroborate({
                  caseId,
                  screen: "The case",
                  label: i.title,
                  members: payments.map((id) => ({ type: "financial_transaction", id })),
                  scope: i.first_date && i.last_date ? { from: i.first_date, to: i.last_date } : undefined,
                })
              }
            >
              Ask Corroborate
            </Button>
          )}
          {canEdit && i.opens_who && onStep && (
            <Button size="sm" variant="outline" onClick={() => onStep("who")} data-tour="case-open-who">
              Decide on Who&apos;s who
            </Button>
          )}
          {i.opens_total && onStep && (
            <Button size="sm" variant="outline" onClick={() => onStep("total")} data-tour="case-open-total">
              Open on The total
            </Button>
          )}
          {i.opens_brief && onStep && (
            <Button size="sm" variant="outline" onClick={() => onStep("brief")}>
              Open the brief
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

function Sources({ caseId, sources }: { caseId: string; sources: NonNullable<CaseItem["sources"]> }) {
  const [all, setAll] = useState(false)
  if (!sources.length) return null
  return (
    <ul className="mt-1 space-y-0.5 text-xs">
      {sources.slice(0, all ? undefined : FIRST).map((s, n) => {
        const href = s.href ?? hrefFor(caseId, s.cite ?? null)
        return (
          <li key={`${s.label}${n}`} className="break-words">
            {href ? (
              <a className={linkClass} href={href} target="_blank" rel="noopener noreferrer" data-tour="case-open-source">
                Open {s.label}
              </a>
            ) : (
              s.label
            )}
            {s.text && <span className="text-muted-foreground"> &quot;{s.text}&quot;</span>}
          </li>
        )
      })}
      {sources.length > FIRST && !all && (
        <li>
          <button type="button" className={linkClass} onClick={() => setAll(true)}>
            Show all {sources.length} sources
          </button>
        </li>
      )}
    </ul>
  )
}

function Lines({ caseId, matterId, item, onLine }: { caseId: string; matterId: string; item: CaseItem; onLine: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const [whole, setWhole] = useState<CaseLine[] | null>(null)
  const [error, setError] = useState("")
  const lines = whole ?? item.lines ?? []
  const lead = item.found_by?.[0]?.lead_id
  if (!lines.length) return null
  const arrivals = new Set(item.arrival_ids ?? [])
  const readAll = async () => {
    setError("")
    try {
      const got: CaseLine[] = []
      for (let total = item.line_count; got.length < total; ) {
        const page = linesResponse.parse(await fetchAPI(`${leadsUrl(caseId, matterId, `/${lead}/lines`)}&offset=${got.length}&limit=1000`, { timeout: 240000 }))
        if (!page.lines.length) break
        got.push(...(page.lines as unknown as CaseLine[]))
        total = page.total
      }
      setWhole(got)
    } catch (e) {
      setError(errorText(e))
    }
  }
  return (
    <div className="mt-1 text-xs">
      <button type="button" className={linkClass} aria-expanded={open} onClick={() => setOpen(!open)} data-tour="case-open-lines">
        {open ? "Hide" : "Show"} {plural(item.line_count, "statement line")}
      </button>
      {open && (
        <>
          <ul className="mt-1 max-h-72 space-y-1 overflow-y-auto">
            {lines.map((l) => (
              <li key={l.id}>
                <button type="button" className="w-full min-w-0 rounded border px-1 py-0.5 text-left hover:bg-muted" onClick={() => onLine(l.id)} data-testid="case-line">
                  <span className="flex flex-wrap justify-between gap-x-2">
                    <span>{l.date ? dayText(l.date) : "No date"}</span>
                    <span className="tabular-nums">
                      {minorText(Number(l.amount_minor), l.currency)} {l.direction === "debit" ? "out" : "in"}
                    </span>
                  </span>
                  <span className="block break-words">{l.description}</span>
                  <span className="block break-words text-muted-foreground">
                    {l.account_label}
                    {arrivals.has(l.id) ? ". Where the money arrived, not added again" : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {lines.length < item.line_count && (
            <p className="mt-1">
              Showing {lines.length} of {item.line_count.toLocaleString("en-US")}.{" "}
              {lead ? (
                <button type="button" className={linkClass} onClick={readAll}>
                  Show all
                </button>
              ) : (
                `The rest are on ${item.opens_total ? "The total" : "Who's who"}.`
              )}
            </p>
          )}
          {error && <p className="text-red-700 dark:text-red-300">{error}</p>}
        </>
      )}
    </div>
  )
}

/** What a part lacks and the record that would answer it. "Search for it" runs each phrase over the case and links each
 * count to its list; "Ask Corroborate" opens its question with the payments, or the accounts, and their dates chosen. */
function LookCard({ caseId, card: c, heading, phones }: { caseId: string; card: LookFor; heading: string; phones: boolean }) {
  const [open, setOpen] = useState(false)
  const dated = c.date_from && c.date_to
  const members = c.payment_ids.length
    ? c.payment_ids.map((id) => ({ type: "financial_transaction", id }))
    : c.account_ids.map((id) => ({ type: "financial_account", id }))
  return (
    <li className="min-w-0 rounded border-2 border-dashed border-status-model p-2 text-sm" data-testid="case-look-for">
      <div className="text-xs text-violet-700 dark:text-violet-300">Look for{c.from_brief ? " · your brief asks this" : ""}</div>
      <p className="break-words">{c.text}</p>
      <p className="break-words text-xs text-muted-foreground">
        Record that would answer it: {c.record}.{dated ? ` Dates: ${dayText(c.date_from)} to ${dayText(c.date_to)}.` : ""}
      </p>
      <div className="mt-1 flex flex-wrap gap-2">
        {c.searches.length > 0 && (
          <Button size="sm" variant="outline" aria-expanded={open} onClick={() => setOpen(!open)} data-tour="case-look-search">
            Search for it
          </Button>
        )}
        {members.length > 0 && (
          <Button
            size="sm"
            variant="outline"
            data-tour="case-look-corroborate"
            onClick={() => openCorroborate({ caseId, screen: "The case", label: `${heading}: ${c.text}`, members, scope: dated ? { from: c.date_from!, to: c.date_to! } : undefined })}
          >
            Ask Corroborate
          </Button>
        )}
        {phones && dated && (
          <a className={`self-center text-xs ${linkClass}`} href={casePath(caseId, `conversations?window=${c.date_from}..${c.date_to}`)} target="_blank" rel="noopener noreferrer" data-tour="case-look-messages">
            Messages on those dates
          </a>
        )}
      </div>
      {open && <LookSearch caseId={caseId} phrases={c.searches} />}
    </li>
  )
}

function LookSearch({ caseId, phrases }: { caseId: string; phrases: string[] }) {
  return (
    <ul className="mt-2 space-y-1 text-xs" data-testid="case-look-results">
      {phrases.map((q) => (
        <PhraseCount key={q} caseId={caseId} q={q} />
      ))}
    </ul>
  )
}

function PhraseCount({ caseId, q }: { caseId: string; q: string }) {
  const found = useQuery({ queryKey: ["case-look-search", caseId, q], queryFn: ({ signal }) => searchCase(caseId, q, false, signal), retry: false })
  const groups = (found.data?.groups ?? []).filter((g) => g.total > 0)
  return (
    <li className="break-words">
      &quot;{q}&quot;:{" "}
      {found.isPending
        ? "searching…"
        : found.isError
          ? errorText(found.error)
          : groups.length === 0
            ? "nothing found"
            : groups.map((g, n) => (
                <span key={g.group}>
                  {n ? ", " : ""}
                  <a className={linkClass} href={casePath(caseId, `search?q=${encodeURIComponent(q)}&group=${g.group}`)} target="_blank" rel="noopener noreferrer">
                    {GROUP_NAMES[g.group] ?? g.group}: {g.total}
                  </a>
                </span>
              ))}
      {found.data && !found.data.complete && <span className="text-muted-foreground"> (some evidence is still being read)</span>}
    </li>
  )
}
