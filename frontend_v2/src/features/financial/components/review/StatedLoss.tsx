import { useState } from "react"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText, minorText, type Matter, type StatedLine } from "../../lib/matters"
import {
  totalsText,
  useStatedLoss,
  type StatedFigure,
  type StatedLossView,
  type StatedPart,
  type StatedPayment,
  type StatedTone,
  type TestedLine,
} from "../../lib/stated-loss"

// One meaning per colour: red, ask about it; green, explained with its document; grey, not counted, with the reason;
// dashed violet, Loupe suggests.
const TONE: Record<StatedTone, string> = {
  ask: "border-l-4 border-l-red-600",
  explained: "border-l-4 border-l-emerald-600",
  grey: "border-l-4 border-l-zinc-400 bg-zinc-50 dark:bg-zinc-900/40",
  suggests: "border border-dashed border-violet-600",
}

type Open = (id: string) => void

function PageLink({ caseId, source }: { caseId: string; source: { evidence_file_id: string; page: number; file: string } }) {
  return (
    <a
      className="text-primary underline underline-offset-2"
      href={`/cases/${caseId}/evidence?${new URLSearchParams({ file: source.evidence_file_id, page: String(source.page) })}`}
      target="_blank"
      rel="noopener noreferrer"
    >
      {source.file}, page {source.page}
    </a>
  )
}

function Payments({ lines, total, onOpen }: { lines: StatedPayment[]; total: number; onOpen: Open }) {
  return (
    <>
      <ul className="max-h-80 space-y-0.5 overflow-auto text-xs">
        {lines.map((l) => (
          <li key={l.id}>
            <button
              type="button"
              onClick={() => onOpen(l.id)}
              title="Open this line on its statement"
              className="w-full rounded px-1 py-0.5 text-left hover:bg-muted focus-visible:outline focus-visible:outline-2"
            >
              <span className="tabular-nums">{dayText(l.date) || "No date printed"}</span> ·{" "}
              <span className="tabular-nums">
                {l.direction === "debit" ? "out" : "in"} {minorText(l.amount_minor)}
              </span>{" "}
              · <span className="break-words">{l.description}</span>
              {l.account_label && <span className="text-muted-foreground"> · {l.account_label}</span>}
              {l.proof_class === "p3" && <span className="text-muted-foreground"> · read with too little support to add</span>}
            </button>
          </li>
        ))}
      </ul>
      {total > lines.length && (
        <p className="pt-1 text-xs text-muted-foreground">
          The first {lines.length} of {total} payments are listed. The amount counts all of them.
        </p>
      )}
    </>
  )
}

function Part({ caseId, part, onOpen }: { caseId: string; part: StatedPart; onOpen: Open }) {
  const listed = part.lines.length > 0
  return (
    <li className={`rounded border p-2 text-sm ${TONE[part.tone]}`} data-verdict={part.verdict}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-medium">
          {part.label}
          {part.suggested && <span className="font-normal text-violet-700 dark:text-violet-300"> · Loupe suggests</span>}
        </span>
        <span className="font-medium tabular-nums">{minorText(part.amount_minor)}</span>
      </div>
      <p className="break-words text-xs">
        {part.reason}
        {part.source && (
          <>
            {" "}
            <PageLink caseId={caseId} source={part.source} />
          </>
        )}
      </p>
      {listed && (
        <details className="pt-1">
          <summary className="cursor-pointer text-xs text-muted-foreground">
            {part.count} {part.count === 1 ? "statement line" : "statement lines"}
          </summary>
          <div className="pt-1">
            <Payments lines={part.lines} total={part.count} onOpen={onOpen} />
            {part.also_lines.length > 0 && (
              <div className="pt-2">
                <p className="text-xs font-medium">Lines this rests on</p>
                <Payments lines={part.also_lines} total={part.also_lines.length} onOpen={onOpen} />
              </div>
            )}
          </div>
        </details>
      )}
    </li>
  )
}

function Line({ caseId, line, entered, onOpen }: { caseId: string; line: TestedLine; entered?: StatedLine; onOpen: Open }) {
  return (
    <li className="space-y-2 rounded border bg-card p-3" data-tour="stated-loss-line" aria-label={`Line ${line.line}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h5 className="min-w-0 break-words text-sm font-semibold">
          <span className="text-muted-foreground">{line.line}</span> {line.text}
        </h5>
        <span className="text-sm tabular-nums">
          {minorText(line.amount_minor, line.currency)} <span className="text-muted-foreground">stated</span>
        </span>
      </div>
      <ul className="space-y-1.5">
        {line.parts.map((p, i) => (
          <Part key={`${p.verdict}-${i}`} caseId={caseId} part={p} onOpen={onOpen} />
        ))}
      </ul>
      <div className="space-y-0.5 text-xs text-muted-foreground">
        {entered && (
          <p className="break-words">
            Stated in {entered.source ? <PageLink caseId={caseId} source={entered.source} /> : "a document that is not in the production"}.
          </p>
        )}
        {line.looked_for && <p className="break-words">Loupe looked for {line.looked_for}.</p>}
        {line.notes.map((n) => (
          <p key={n}>{n}</p>
        ))}
      </div>
    </li>
  )
}

function Group({ title, figure, tone, onOpen }: { title: string; figure: StatedFigure; tone: string; onOpen: Open }) {
  return (
    <details className={`rounded border p-2 text-sm ${tone}`}>
      <summary className="cursor-pointer break-words">
        {title}: <span className="font-medium tabular-nums">{totalsText(figure.totals)}</span> in {figure.count}{" "}
        {figure.count === 1 ? "payment" : "payments"}
        {figure.not_counted > 0 && `, ${figure.not_counted} of them read with too little support to add`}
      </summary>
      <div className="pt-2">
        {figure.in_part > 0 && (
          <p className="pb-1 text-xs text-muted-foreground">
            {figure.in_part} {figure.in_part === 1 ? "deposit counts" : "deposits count"} in part: the rest may be cash already counted where it was withdrawn.
          </p>
        )}
        <Payments lines={figure.lines} total={figure.count} onOpen={onOpen} />
      </div>
    </details>
  )
}

function LeftOut({ view, onOpen }: { view: StatedLossView; onOpen: Open }) {
  const omitted = view.omitted
  if (!omitted) return null
  const { unexplained, unexplained_groups: groups, open_leads: leads } = omitted
  return (
    <section className="space-y-2 rounded border bg-card p-3" data-tour="stated-loss-left-out" aria-label="Money the lines leave out">
      <h4 className="text-sm font-semibold">
        Money the stated lines leave out: <span className="tabular-nums">{totalsText(unexplained.totals)}</span> marked unexplained
      </h4>
      <p className="text-xs text-muted-foreground">{omitted.words}</p>
      {groups.map((g) => (
        <Group key={g.title} title={g.title} figure={g} tone={TONE.ask} onOpen={onOpen} />
      ))}
      {leads.length > 0 && (
        <div className="space-y-1.5">
          <h5 className="text-sm font-medium">Open leads on payments no stated line names</h5>
          {leads.map((g) => (
            <Group key={g.lead_id} title={g.title} figure={g} tone={TONE.suggests} onOpen={onOpen} />
          ))}
        </div>
      )}
      {!groups.length && !leads.length && <p className="text-sm">No payment marked unexplained and no open lead is missing from the lines.</p>}
    </section>
  )
}

function Shortfalls({ view }: { view: StatedLossView }) {
  return view.shortfalls.map((s) => (
    <section key={s.account_id} className="space-y-1 rounded border bg-card p-3 text-sm" data-tour="stated-loss-shortfall" aria-label={`Loss on ${s.label}`}>
      <h4 className="font-semibold">
        {s.label} on {dayText(s.date)}: short <span className="tabular-nums text-red-700 dark:text-red-300">{minorText(s.short_minor, s.currency)}</span>
      </h4>
      <p className="tabular-nums">
        {totalsText(s.supported.totals)} supported out of the account, less {totalsText(s.put_back.totals)} of {s.trusted}&apos;s own money put back
      </p>
      <p className="text-xs text-muted-foreground">
        {s.words}
        {s.incomplete && " The amounts owed on this account are not all entered, so its shortfall may change."}
      </p>
    </section>
  ))
}

/** A loss figure or schedule someone else stated, tested line by line against the statements: each line's amount split
 * into parts, each part with one verdict, its reason and its statement lines. Nothing here is a finding. */
export function StatedLoss({ caseId, matter }: { caseId: string; matter: Matter; canEdit?: boolean }) {
  const query = useStatedLoss(caseId, matter)
  const [payment, setPayment] = useState<string | null>(null)
  if (query.isLoading) return <p className="text-sm text-muted-foreground">Testing the stated loss against the statements…</p>
  if (query.isError)
    return (
      <p role="alert" className="text-sm text-red-700 dark:text-red-300">
        The stated loss could not be tested: {query.error instanceof Error ? query.error.message : "the request failed."}
      </p>
    )
  const view = query.data
  if (!view) return null
  if (!view.lines.length)
    return (
      <p className="text-sm text-muted-foreground" data-tour="stated-loss">
        No stated loss is entered for this matter. When someone has put a figure or a schedule on the loss, enter it as a stated figure and each line
        is tested here.
      </p>
    )
  return (
    <section className="space-y-3" data-tour="stated-loss" aria-label="The stated loss, tested line by line">
      <div className="space-y-2">
        <h3 className="text-base font-semibold">
          The stated loss, tested line by line: <span className="tabular-nums">{totalsText(view.stated)}</span> in {view.lines.length}{" "}
          {view.lines.length === 1 ? "line" : "lines"}
        </h3>
        <dl className="grid gap-1.5 sm:grid-cols-2 xl:grid-cols-3" data-tour="stated-loss-verdicts">
          {view.verdicts.map((v) => (
            <div key={v.verdict} className={`flex items-baseline justify-between gap-3 rounded border p-2 text-sm ${TONE[v.tone]}`}>
              <dt className="min-w-0 break-words">{v.label}</dt>
              <dd className="font-medium tabular-nums">{totalsText(v.totals)}</dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-muted-foreground">{view.note}</p>
      </div>
      <ol className="space-y-2">
        {view.lines.map((l) => (
          <Line key={l.stated_id} caseId={caseId} line={l} entered={matter.stated?.find((s) => s.id === l.stated_id)} onOpen={setPayment} />
        ))}
      </ol>
      <Shortfalls view={view} />
      <LeftOut view={view} onOpen={setPayment} />
      {payment && <LedgerSourceDialog caseId={caseId} transactionId={payment} onClose={() => setPayment(null)} />}
    </section>
  )
}
