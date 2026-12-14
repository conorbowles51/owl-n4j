import { useMemo, useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { PaidForSection } from "./PaidForSection"
import {
  beforeAfterResponse,
  beforeAfterUrl,
  dayWords,
  KIND_WORDS,
  money,
  type Anchor,
  type BeforeAfter,
  type BeforeAfterLine,
  type ComparisonSection,
  type Figure,
  type Lead,
} from "../../lib/before-after"

/**
 * What changed (step 4 of the Embezzlement review). Colours carry one meaning each: red = ask about it, green =
 * explained with its document, grey = not counted, with its reason, dashed violet = Loupe suggests. Every figure
 * opens its printed statement lines.
 */
type Tone = "ask" | "grey" | "suggest" | "plain"
const TONE: Record<Tone, string> = {
  ask: "border border-status-error/50 bg-status-error-soft text-status-error",
  grey: "border border-border bg-muted/40 text-muted-foreground",
  suggest: "border border-dashed border-status-model text-status-model",
  plain: "border border-border text-foreground",
}

export function Step4WhatChanged({ caseId, matterId }: { caseId: string; matterId?: string | null }) {
  const query = useQuery({
    queryKey: ["financial-before-after", caseId, matterId ?? null],
    queryFn: async () => beforeAfterResponse.parse(await fetchAPI(beforeAfterUrl(caseId, matterId))) as BeforeAfter,
  })
  if (query.isLoading) return <p className="p-4 text-sm text-muted-foreground">Working out what changed in the accounts…</p>
  if (query.error || !query.data)
    return (
      <div className="space-y-2 p-4 text-sm" role="alert">
        <p>What changed could not be worked out: {query.error instanceof Error ? query.error.message : "no answer"}.</p>
        <Button size="sm" variant="outline" onClick={() => query.refetch()}>Try again</Button>
      </div>
    )
  return (
    <>
      <WhatChanged caseId={caseId} data={query.data} />
      <div className="p-3 sm:p-4">
        <PaidForSection caseId={caseId} part="changed" matterId={matterId ?? undefined} />
      </div>
    </>
  )
}

type Opened = { title: string; ids: string[]; lead?: Lead } | null

export function WhatChanged({ caseId, data }: { caseId: string; data: BeforeAfter }) {
  const [opened, setOpened] = useState<Opened>(null)
  const [anchorKey, setAnchorKey] = useState<string | null>(data.anchors.find((a) => a.used)?.key ?? null)
  const leads = useMemo(() => new Map(data.leads.map((l) => [l.id, l])), [data.leads])
  const owner = joinNames(data.people.owner) || "the owner"
  const trusted = joinNames(data.people.trusted) || "the trusted person"
  const open = (title: string, figure: Figure, leadId?: string) =>
    setOpened({ title, ids: figure.ids, lead: leadId ? leads.get(leadId) : undefined })
  const comparison = data.comparisons.find((c) => c.anchor.key === anchorKey)
  const fig = (title: string, figure: Figure, tone: Tone, leadId?: string) => (
    <FigureButton figure={figure} tone={tone} onOpen={() => open(title, figure, leadId)} />
  )

  return (
    <div className="space-y-6 p-3 sm:p-4" data-testid="what-changed">
      <header className="space-y-1">
        <h2 className="text-lg font-semibold">What changed in {possessive(owner)} accounts</h2>
        <p className="text-sm text-muted-foreground">
          {data.payments.toLocaleString("en")} payments checked, on every account in the case. Every figure opens
          its statement lines. A red figure is a lead to ask about, not a finding.
        </p>
        <Legend />
      </header>

      <Section title="The dates to compare">
        {data.anchors.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No date is recorded on Who&apos;s who. Enter the date the authority began or ended, or an event in{" "}
            {possessive(owner)} life, with its document, to compare before and after. Every other check below still
            runs.
          </p>
        ) : (
          <div className="flex flex-wrap gap-2" role="group" aria-label="Date to compare around">
            {data.anchors.map((a) =>
              a.used ? (
                <button
                  key={a.key}
                  type="button"
                  aria-pressed={a.key === anchorKey}
                  onClick={() => setAnchorKey(a.key)}
                  className={`rounded-md px-3 py-1.5 text-left text-sm ${a.key === anchorKey ? "bg-primary/10 ring-1 ring-primary" : "border border-border"}`}
                >
                  <span className="font-medium">{dayWords(a.date)}</span>: {a.label}
                  <span className="block text-xs text-muted-foreground">{anchorSource(a)}</span>
                </button>
              ) : (
                <div key={a.key} className={`max-w-sm rounded-md px-3 py-1.5 text-sm ${TONE.grey}`}>
                  <span className="font-medium">{dayWords(a.date)}</span>: {a.label}
                  <span className="block text-xs">{a.why_not_used}</span>
                </div>
              )
            )}
          </div>
        )}
      </Section>

      {comparison && (
        <Section guide="embezzlement-before-after" title={`Before and after ${dayWords(comparison.anchor.date)} (${comparison.anchor.label})`}>
          {comparison.accounts.length === 0 && (
            <p className="text-sm text-muted-foreground">No payments in {possessive(owner)} accounts after this date.</p>
          )}
          {comparison.accounts.map((s) => (
            <AccountComparison key={s.account_id} section={s} anchor={comparison.anchor} fig={fig} leads={leads} />
          ))}
        </Section>
      )}

      <Section title="Cash by month">
        {data.cash_months.length === 0 ? (
          <p className="text-sm text-muted-foreground">No cash withdrawals or cash deposits in the statements.</p>
        ) : (
          data.cash_months.map((c) => (
            <div key={c.account_id} className="space-y-2">
              <AccountName label={c.account_label} kind={c.kind} />
              {c.suggested_change && (
                <p className={`rounded-md px-3 py-2 text-sm ${TONE.suggest}`}>{c.suggested_change.words}</p>
              )}
              <div className="overflow-x-auto">
                <table className="w-full min-w-[18rem] text-sm">
                  <thead>
                    <tr className="text-left text-xs text-muted-foreground">
                      <th className="py-1 pr-3 font-normal">Month</th>
                      <th className="py-1 pr-3 font-normal">Cash paid in</th>
                      <th className="py-1 font-normal">Cash taken out</th>
                    </tr>
                  </thead>
                  <tbody>
                    {c.months.map((m) => (
                      <tr key={m.month} className="border-t border-border/60">
                        <td className="py-1 pr-3">{dayWords(m.month)}</td>
                        <td className="py-1 pr-3">
                          {m.cash_in.count ? fig(`Cash paid in, ${dayWords(m.month)}`, m.cash_in, "plain") : <Nil />}
                        </td>
                        <td className="py-1">
                          {m.cash_out.count ? fig(`Cash taken out, ${dayWords(m.month)}`, m.cash_out, "plain") : <Nil />}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))
        )}
      </Section>

      <Section title={`Deposits into ${possessive(trusted)} accounts`}>
        {data.deposits.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No account is marked as {possessive(trusted)} on Who&apos;s who, so no deposits are tested for a source.
          </p>
        ) : (
          data.deposits.map((d) => (
            <div key={d.account_id} className="space-y-2">
              <AccountName label={d.account_label} kind={d.kind} />
              {d.words && <p className="text-sm text-muted-foreground">{d.words}</p>}
              <ul className="space-y-1 text-sm">
                {d.classes.map((c) => (
                  <li key={c.key} className="flex flex-wrap items-center justify-between gap-2">
                    <span>{c.words}</span>
                    {c.figure.count === 0 ? (
                      <Nil />
                    ) : (
                      fig(`${c.words}: ${d.account_label}`, c.figure,
                        (c.key === "cash" || c.key === "other") && d.lead ? "ask" : "plain",
                        (c.key === "cash" || c.key === "other") ? d.lead : undefined)
                    )}
                  </li>
                ))}
              </ul>
              {d.lead && (
                <p className="text-sm">
                  With no source in the records:{" "}
                  {fig(`Deposits with no source in the records: ${d.account_label}`, d.no_source, "ask", d.lead)}
                </p>
              )}
            </div>
          ))
        )}
        {data.pooled.map((p) => (
          <div key={p.account_id} className="space-y-2">
            <AccountName label={p.account_label} kind="pooled" />
            <p className="flex flex-wrap items-center gap-2 text-sm">
              {possessive(trusted)} own money paid in:{" "}
              {p.trusted_money.count ? fig(`${possessive(trusted)} own money paid in`, p.trusted_money, "ask", p.lead) : <Nil />}
            </p>
            <p className="flex flex-wrap items-center gap-2 text-sm">
              Money received for the account&apos;s owners: {fig("Money received for the account's owners", p.received, "plain")}
            </p>
          </div>
        ))}
      </Section>

      <Section title={`Signs of harm on ${possessive(owner)} side`}>
        {data.harm.length === 0 && data.addresses.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No returned bills, insufficient funds, late or overdraft fees, stopped income or address changes in the
            statements.
          </p>
        )}
        {data.harm.map((h) => (
          <div key={h.account_id} className="space-y-1 text-sm">
            <AccountName label={h.account_label} kind={h.kind} />
            {h.returned.count > 0 && (
              <p className="flex flex-wrap items-center gap-2">
                Bills returned unpaid, late or overdraft fees: {fig("Bills returned unpaid, late or overdraft fees", h.returned, "ask", h.lead)}
              </p>
            )}
            {h.stopped_income.map((s) => (
              <p key={s.payer} className="flex flex-wrap items-center gap-2">
                Income that stopped after {dayWords(s.last)}: {s.payer} {fig(`Income that stopped: ${s.payer}`, s.figure, "ask", s.lead)}
              </p>
            ))}
          </div>
        ))}
        {data.addresses.map((a) => (
          <p key={a.id} className={`rounded-md px-3 py-2 text-sm ${a.status === "open" ? TONE.suggest : TONE.plain}`}>
            {a.status === "open" ? "Loupe suggests: " : a.status === "confirmed" ? `Recorded by ${a.resolved_by ?? "a person"}: ` : "Set aside: "}
            {a.summary}
          </p>
        ))}
      </Section>

      <Section title="Balances side by side">
        <Balances data={data} owner={owner} trusted={trusted} onOpen={(title, id) => setOpened({ title, ids: [id] })} />
      </Section>

      <p className="text-xs text-muted-foreground">{data.limitation}</p>

      {opened && <LinesDialog caseId={caseId} data={data} opened={opened} onClose={() => setOpened(null)} />}
    </div>
  )
}

function AccountComparison({
  section: s,
  anchor,
  fig,
  leads,
}: {
  section: ComparisonSection
  anchor: Anchor
  fig: (title: string, figure: Figure, tone: Tone, leadId?: string) => ReactNode
  leads: Map<string, Lead>
}) {
  const before = s.cash.before
  const after = s.cash.after
  // The red figure is exactly the lead's lines: when only some cash after the date is unlike the cash before it, the
  // whole after figure stays plain and the lead's own lines get the red figure.
  const cashLead = s.cash.lead ? leads.get(s.cash.lead) : undefined
  const sameLines = !!cashLead && [...cashLead.figure.ids].sort().join() === [...after.figure.ids].sort().join()
  const at = dayWords(anchor.date)
  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <AccountName label={s.account_label} kind={s.kind} />
      <p className="text-xs text-muted-foreground">
        {s.window.before_from ? `Before: ${dayWords(s.window.before_from)} to ${dayWords(s.window.before_to ?? s.window.before_from)}. ` : "No payments before the date. "}
        After: {dayWords(s.window.after_from)} to {dayWords(s.window.after_to)}.
      </p>
      <div className="grid gap-2 sm:grid-cols-[9rem_1fr]">
        <span className="text-sm font-medium">Cash taken out</span>
        <div className="space-y-1 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            Before: {before.count === 0 ? "none" : `${before.per_month} a month, ${rangeWords(before.range)}, ${placesWords(before.places)}`}
            {before.count > 0 && fig(`Cash taken out before ${at}`, before.figure, "plain")}
          </p>
          <p className="flex flex-wrap items-center gap-2">
            After: {after.count === 0 ? "none" : `${after.count} withdrawals, ${rangeWords(after.range)}, ${placesWords(after.places)}`}
            {after.count > 0 && fig(`Cash taken out after ${at}`, after.figure, cashLead && sameLines ? "ask" : "plain", sameLines ? s.cash.lead : undefined)}
          </p>
          {cashLead && !sameLines && (
            <p className="flex flex-wrap items-center gap-2">
              Ask about: {cashLead.reason}
              {fig(cashLead.title, cashLead.figure, "ask", cashLead.id)}
            </p>
          )}
        </div>
        {s.new_payees.length > 0 && (
          <>
            <span className="text-sm font-medium">New after the date</span>
            <ul className="space-y-1 text-sm">
              {s.new_payees.map((p) => (
                <li key={p.payee} className="flex flex-wrap items-center gap-2">
                  {p.payee} <span className="text-muted-foreground">from {dayWords(p.first ?? s.window.after_from)}</span>
                  {fig(`New after ${at}: ${p.payee}`, p.figure, "ask", p.lead)}
                </li>
              ))}
            </ul>
          </>
        )}
        {s.larger.length > 0 && (
          <>
            <span className="text-sm font-medium">Larger than before</span>
            <ul className="space-y-1 text-sm">
              {s.larger.map((p) => (
                <li key={p.payee} className="flex flex-wrap items-center gap-2">
                  {p.payee} <span className="text-muted-foreground">largest before: {money(p.largest_before_minor)}</span>
                  {fig(`Larger after ${at}: ${p.payee}`, p.figure, "ask", p.lead)}
                </li>
              ))}
            </ul>
          </>
        )}
        {s.new_kinds.length > 0 && (
          <>
            <span className="text-sm font-medium">New kinds of spending</span>
            <ul className="space-y-1 text-sm">
              {s.new_kinds.map((k) => (
                <li key={k.kind} className="flex flex-wrap items-center gap-2">
                  {k.kind} {fig(`New kind of spending after ${at}: ${k.kind}`, k.figure, "plain")}
                </li>
              ))}
            </ul>
          </>
        )}
        {s.own_moves && (
          <>
            <span className="text-sm font-medium">Not counted</span>
            <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              {s.own_moves.words} {fig("Moved between the owner's own accounts", s.own_moves.figure, "grey")}
            </p>
          </>
        )}
        {s.largest_uses.length > 0 && (
          <>
            <span className="text-sm font-medium">Largest uses after the date</span>
            <ul className="space-y-1 text-sm">
              {s.largest_uses.map((p) => (
                <li key={p.payee} className="flex flex-wrap items-center gap-2">
                  {p.payee} {fig(`Paid to ${p.payee} after ${at}`, p.figure, "plain")}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  )
}

function Balances({ data, owner, trusted, onOpen }: { data: BeforeAfter; owner: string; trusted: string;
  onOpen: (title: string, id: string) => void }) {
  if (data.balances.length === 0)
    return <p className="text-sm text-muted-foreground">No statement balances are recorded yet.</p>
  const label = (at: string, anchor?: string) => {
    const a = anchor ? data.anchors.find((x) => x.key === anchor) : undefined
    return a ? `${dayWords(at)} (before ${a.label})` : dayWords(at)
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        The printed balance of each account at its first statement, before each date and at its last statement.
        A fall in {possessive(owner)} balance can be honest, such as care fees: the largest uses after each date are
        listed above. {possessive(trusted)} accounts are shown beside {possessive(owner)}.
      </p>
      {data.balances.map((b) => (
        <div key={`${b.account_id}:${b.currency}:${b.balance_kind}`} className="space-y-1">
          <AccountName label={b.account_label} kind={b.kind} />
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {b.points.map((p, i) => (
              <li key={`${p.at}:${i}`} className="flex flex-wrap items-center gap-1">
                <span className="text-muted-foreground">{label(p.at, p.anchor)}:</span>
                {p.line ? (
                  <button type="button" className={`rounded px-1.5 py-0.5 tabular-nums ${TONE.plain}`}
                    onClick={() => onOpen(`Balance of ${b.account_label} on ${dayWords(p.at)}`, p.line as string)}>
                    {money(p.balance_minor)} {b.currency}
                  </button>
                ) : (
                  <span className="tabular-nums">{money(p.balance_minor)} {b.currency}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

function LinesDialog({ caseId, data, opened, onClose }: { caseId: string; data: BeforeAfter; opened: NonNullable<Opened>;
  onClose: () => void }) {
  const [source, setSource] = useState<string | null>(null)
  const lines = opened.lead
    ? opened.lead.lines
    : opened.ids.map((id) => data.lines[id]).filter((l): l is BeforeAfterLine => Boolean(l))
  return (
    <>
      <Dialog open={!source} onOpenChange={(o) => !o && onClose()}>
        <DialogContent className="max-h-[85vh] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{opened.title}</DialogTitle>
            <DialogDescription>
              {lines.length} statement {lines.length === 1 ? "line" : "lines"}. Open a line to see it on its statement page.
            </DialogDescription>
          </DialogHeader>
          {opened.lead && (
            <div className="space-y-1 text-sm">
              <p>{opened.lead.reason}</p>
              <p className="text-muted-foreground">{opened.lead.limitation}</p>
            </div>
          )}
          <ul className="divide-y divide-border text-sm">
            {lines.map((l) => (
              <li key={l.id}>
                <button type="button" className="grid w-full gap-1 py-2 text-left hover:bg-muted/50 sm:grid-cols-[6.5rem_1fr_auto]"
                  onClick={() => setSource(l.id)}>
                  <span className="tabular-nums">{dayWords(l.date)}</span>
                  <span>
                    {l.description}
                    <span className="block text-xs text-muted-foreground">{l.account_label}</span>
                  </span>
                  <span className="tabular-nums">
                    {l.direction === "debit" ? "-" : ""}{money(l.amount_minor)} {l.currency}
                    {l.proof_class === "p3" && <span className="block text-xs text-muted-foreground">not in the total: reading not proved</span>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
      {source && <LedgerSourceDialog caseId={caseId} transactionId={source} onClose={() => setSource(null)} />}
    </>
  )
}

function FigureButton({ figure, tone, onOpen }: { figure: Figure; tone: Tone; onOpen: () => void }) {
  const currency = figure.currency ?? figure.currencies.join(", ")
  return (
    <button type="button" onClick={onOpen}
      className={`inline-flex flex-wrap items-baseline gap-1 rounded-md px-2 py-0.5 text-sm tabular-nums ${TONE[tone]}`}>
      <span className="font-medium">{money(figure.total_minor)} {currency}</span>
      <span className="text-xs opacity-80">
        {figure.count} {figure.count === 1 ? "line" : "lines"}
        {figure.not_counted > 0 ? `, ${figure.not_counted} not in the total` : ""}
      </span>
    </button>
  )
}

function Legend() {
  return (
    <ul className="flex flex-wrap gap-2 pt-1 text-xs" aria-label="What the colours mean">
      <li className={`rounded px-2 py-0.5 ${TONE.ask}`}>Red: ask about it</li>
      <li className="rounded border border-status-success/50 bg-status-success-soft px-2 py-0.5 text-status-success">Green: explained with its document</li>
      <li className={`rounded px-2 py-0.5 ${TONE.grey}`}>Grey: not counted, with the reason</li>
      <li className={`rounded px-2 py-0.5 ${TONE.suggest}`}>Dashed violet: Loupe suggests</li>
    </ul>
  )
}

function Section({ title, children, guide }: { title: string; children: ReactNode; guide?: string }) {
  return (
    <section className="space-y-3" data-guide={guide}>
      <h3 className="text-base font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function AccountName({ label, kind }: { label: string; kind?: string | null }) {
  return (
    <p className="text-sm font-medium">
      {label}
      <span className="ml-2 text-xs font-normal text-muted-foreground">
        {kind ? KIND_WORDS[kind] ?? kind : "no kind recorded on Who's who"}
      </span>
    </p>
  )
}

function Nil() {
  return <span className="text-muted-foreground">none</span>
}

function anchorSource(a: Anchor) {
  if (a.source?.file) return `From ${a.source.file}${a.source.page ? `, page ${a.source.page}` : ""}`
  return a.not_in_production ? "Document not in the production" : "No document recorded"
}

function rangeWords(range: { smallest_minor: string; largest_minor: string } | null) {
  if (!range) return ""
  return range.smallest_minor === range.largest_minor ? money(range.smallest_minor) : `${money(range.smallest_minor)} to ${money(range.largest_minor)}`
}

function placesWords(places: { place: string; count: number }[]) {
  const shown = places.slice(0, 3).map((p) => `${p.place} (${p.count})`)
  return places.length > 3 ? `${shown.join(", ")} and ${places.length - 3} more places` : shown.join(", ")
}

function joinNames(names: string[]) {
  return names.length <= 2 ? names.join(" and ") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
}

function possessive(name: string) {
  return name.endsWith("s") ? `${name}'` : `${name}'s`
}
