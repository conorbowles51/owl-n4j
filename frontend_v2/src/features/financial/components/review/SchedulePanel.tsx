import { useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { fetchAPI } from "@/lib/api-client"
import { downloadProtectedFile } from "@/lib/protected-file"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText, minorText, type Matter } from "../../lib/matters"
import { totalsText } from "../../lib/leads"
import {
  foundResponse,
  scheduleUrl,
  useSchedule,
  type Schedule,
  type ScheduleLine,
  type StatementLine,
} from "../../lib/schedule"

// One meaning per colour: red, ask about it; green, explained with its document; grey, not counted, with the reason.
const ASK = "border-l-4 border-l-red-600"
const EXPLAINED = "border-l-4 border-l-green-600"
const NOT_COUNTED = "border-l-4 border-l-zinc-400 bg-zinc-50 dark:bg-zinc-900/40"
const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"

const money = (minor: number, currency?: string) => minorText(minor, currency)
const sum = (t: Record<string, number>) => totalsText(t, money) || "0.00"
const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error))
const payments = (n: number) => `${n.toLocaleString("en-US")} payment${n === 1 ? "" : "s"}`

function StatementLines({ lines, onOpen }: { lines: StatementLine[]; onOpen: (id: string) => void }) {
  return (
    <ul className="max-h-96 space-y-1 overflow-auto text-xs">
      {lines.map((l) => (
        <li key={l.id}>
          <button
            type="button"
            onClick={() => onOpen(l.id)}
            className="w-full rounded px-1 py-0.5 text-left hover:bg-muted focus-visible:outline focus-visible:outline-2"
            title="Open this line on its statement"
          >
            <span className="tabular-nums">{dayText(l.date)}</span> · {l.direction === "credit" ? "in" : "out"}{" "}
            <span className="tabular-nums">{money(l.amount_minor)}</span> · <span className="break-words">{l.description}</span>
            {l.account_label && <span className="text-muted-foreground"> · {l.account_label}</span>}
            {l.proof_class === "p3" && <span className="text-muted-foreground"> · not added: its statement has not passed the check against its printed balances</span>}
            {l.decision?.lines_changed && <span className="text-red-700 dark:text-red-300"> · corrected since it was marked</span>}
          </button>
          {l.why && <p className="px-1 text-muted-foreground">{l.why}</p>}
        </li>
      ))}
    </ul>
  )
}

/** One line of the schedule: what it is, why it was marked, its amount, and every statement line behind it. */
function Line({ line, canEdit, busy, onOpen, onTakeOut }: {
  line: ScheduleLine
  canEdit: boolean
  busy: boolean
  onOpen: (id: string) => void
  onTakeOut: (line: ScheduleLine, reason: string) => Promise<boolean>
}) {
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState("")
  return (
    <li className={`rounded border bg-background p-3 text-sm ${ASK}`} data-testid="schedule-line" data-tour="total-schedule-line">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="min-w-0 break-words font-medium">
          {line.number}. {line.title}
        </span>
        <span className="font-semibold tabular-nums">{sum(line.counted)}</span>
      </div>
      <p className="text-xs text-muted-foreground">
        {payments(line.count)}, {dayText(line.first_date)}
        {line.last_date !== line.first_date && ` to ${dayText(line.last_date)}`}
        {line.p3.count > 0 && `. Listed, not added: ${payments(line.p3.count)} on statements that have not passed the check against their printed balances, ${sum(line.p3.totals)}`}
      </p>
      {line.reasons.slice(0, 3).map((r) => (
        <p key={`${r.reason}${r.set_by}`} className="mt-1 break-words text-xs">
          Marked unexplained by {r.set_by}: {r.reason}
          {line.reasons.length > 1 && ` (${r.payments})`}
        </p>
      ))}
      {line.reasons.length > 3 && <p className="text-xs text-muted-foreground">{line.reasons.length - 3} more reasons, in the download.</p>}
      {line.note && <p className="mt-1 text-xs text-muted-foreground">{line.note}</p>}
      {line.doubt && <p className="mt-1 text-xs text-red-700 dark:text-red-300">{line.doubt}</p>}
      {line.changed > 0 && (
        <p className="mt-1 text-xs text-red-700 dark:text-red-300">
          {payments(line.changed)} corrected since marked. The corrected amount is used here; the original stays on its statement.
        </p>
      )}
      <details className="mt-2" data-tour="total-statement-lines">
        <summary className="cursor-pointer text-xs">Show the {payments(line.count)}</summary>
        <StatementLines lines={line.payments} onOpen={onOpen} />
        {line.shown < line.count && (
          <p className="text-xs text-muted-foreground">
            The first {line.shown.toLocaleString("en-US")} of {line.count.toLocaleString("en-US")} are shown. The amount counts all of them, and the download lists all of them.
          </p>
        )}
      </details>
      {canEdit &&
        (asking ? (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input className={`${field} min-w-0 flex-1`} value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Why it comes out" placeholder="Why it comes out" />
            <Button size="sm" disabled={busy || !reason.trim()} onClick={async () => { if (await onTakeOut(line, reason)) setAsking(false) }}>
              Back on the open list
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        ) : (
          <Button size="sm" variant="ghost" className="mt-1 h-7 px-2 text-xs" onClick={() => setAsking(true)}>
            Take out of the schedule
          </Button>
        ))}
    </li>
  )
}

/** Find a payment in the case and add it. Adding a payment that is the same money as one already counted adds 0. */
function AddPayment({ caseId, matterId, busy, onAdd, onOpen }: {
  caseId: string
  matterId: string
  busy: boolean
  onAdd: (ids: string[], reason: string) => Promise<boolean>
  onOpen: (id: string) => void
}) {
  const [q, setQ] = useState("")
  const [asked, setAsked] = useState("")
  const [found, setFound] = useState<{ total: number; payments: StatementLine[] } | null>(null)
  const [chosen, setChosen] = useState<string[]>([])
  const [reason, setReason] = useState("")
  const [error, setError] = useState("")
  const find = async (words: string, offset: number) => {
    setError("")
    try {
      const page = foundResponse.parse(
        await fetchAPI(`${scheduleUrl(caseId, matterId, "/payments")}&q=${encodeURIComponent(words)}&offset=${offset}`, { timeout: 240000 })
      )
      setFound((was) => ({ total: page.total, payments: offset && was ? [...was.payments, ...page.payments] : page.payments }))
      setAsked(words)
      if (!offset) setChosen([])
    } catch (e) {
      setError(errorText(e))
    }
  }
  return (
    <details className="rounded border p-3 text-sm" data-tour="total-add-payment">
      <summary className="cursor-pointer font-medium">Add a payment to the schedule</summary>
      <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); void find(q, 0) }}>
        <input className={`${field} min-w-0 flex-1`} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find a payment" placeholder="Words on the statement line, an amount or a date" />
        <Button size="sm" type="submit" disabled={!q.trim()}>Find</Button>
      </form>
      {error && <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">{error}</p>}
      {found && (
        <div className="mt-2 space-y-2">
          <p className="text-xs text-muted-foreground">
            {found.total === 0 ? "No payment in the case matches." : `Showing ${found.payments.length} of ${payments(found.total)}.`}
          </p>
          <ul className="max-h-72 space-y-1 overflow-auto text-xs">
            {found.payments.map((p) => {
              const inSchedule = p.decision?.label === "Unexplained"
              return (
                <li key={p.id} className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    aria-label={`Choose ${p.description}, ${dayText(p.date)}, ${money(p.amount_minor)}`}
                    disabled={inSchedule}
                    checked={chosen.includes(p.id)}
                    onChange={() => setChosen(chosen.includes(p.id) ? chosen.filter((i) => i !== p.id) : [...chosen, p.id])}
                  />
                  <button type="button" className="min-w-0 text-left hover:underline" title="Open this line on its statement" onClick={() => onOpen(p.id)}>
                    {dayText(p.date)} · {p.direction === "credit" ? "in" : "out"} {money(p.amount_minor)} · {p.description} · {p.account_label}
                    {p.decision?.label && <span className="text-muted-foreground"> · {p.decision.label}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
          {found.payments.length < found.total && (
            <Button size="sm" variant="outline" onClick={() => void find(asked, found.payments.length)}>Show more</Button>
          )}
          {chosen.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <input className={`${field} min-w-0 flex-1`} value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Why it is unexplained" placeholder="Why it is unexplained" />
              <Button
                size="sm"
                disabled={busy || !reason.trim()}
                onClick={async () => {
                  if (await onAdd(chosen, reason)) {
                    setFound(null)
                    setChosen([])
                    setReason("")
                    setQ("")
                  }
                }}
              >
                Mark {payments(chosen.length)} unexplained
              </Button>
            </div>
          )}
        </div>
      )}
    </details>
  )
}

function Total({ data }: { data: Schedule }) {
  const split = Object.keys(data.arrived).length > 0 && Object.keys(data.left_owner).length > 0
  return (
    <div className={`rounded border bg-background p-3 ${ASK}`} data-tour="total-figure">
      <p className="text-2xl font-semibold tabular-nums" data-testid="schedule-total">{sum(data.total)}</p>
      <p className="text-sm">
        {payments(data.payments)} marked unexplained, each sum counted once. {data.authorised}
      </p>
      {split && (
        <p className="mt-1 text-xs text-muted-foreground">
          {sum(data.left_owner)} seen leaving the owner&apos;s accounts, and {sum(data.arrived)} deposited with no source in the records.
        </p>
      )}
      {data.p3.count > 0 && (
        <p className="mt-1 text-xs text-muted-foreground">
          Listed, not added: {payments(data.p3.count)} on statements that have not passed the check against their printed balances, {sum(data.p3.totals)}.
        </p>
      )}
      {data.corrected_hold && <p className="mt-1 text-sm" data-testid="schedule-corrected">{data.corrected_hold.words}</p>}
    </div>
  )
}

function Bridge({ data, onOpen }: { data: Schedule; onOpen: (id: string) => void }) {
  if (!data.pooled.length && !data.put_back.count) return null
  return (
    <section className="space-y-2 rounded border bg-card p-3 text-sm" data-tour="total-put-back" aria-label="Money put back">
      {data.pooled.map((a) => (
        <dl key={a.account_id} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1" data-testid="schedule-bridge">
          <dt>Payments in the schedule out of {a.label}</dt>
          <dd className="text-right tabular-nums">{money(a.payments_minor)}</dd>
          <dt>Put back into it, shown and not subtracted from the total</dt>
          <dd className="text-right tabular-nums">{money(a.put_back_minor)}</dd>
          <dt className="border-t pt-1 font-medium">Shortfall against what is owed, on {dayText(a.date)}</dt>
          <dd className="border-t pt-1 text-right font-medium tabular-nums text-red-700 dark:text-red-300">{money(a.short_minor)}</dd>
          <dd className="col-span-2 text-xs text-muted-foreground">{a.words}</dd>
        </dl>
      ))}
      {data.put_back.count > 0 && (
        <details>
          <summary className="cursor-pointer text-xs">
            Put back from the trusted person&apos;s accounts: {payments(data.put_back.count)}, {sum(data.put_back.totals)}. Not subtracted from the total.
          </summary>
          <StatementLines lines={data.put_back.lines} onOpen={onOpen} />
        </details>
      )}
    </section>
  )
}

/** The schedule (step 6, The total): the payments a person marked unexplained, each sum counted once, at the point it
 * left the owner's money. */
export function SchedulePanel({ caseId, matter, canEdit }: { caseId: string; matter: Matter; canEdit: boolean }) {
  const schedule = useSchedule(caseId, matter.id, matter.revision)
  const client = useQueryClient()
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError("")
    try {
      await work()
      return true
    } catch (e) {
      setError(errorText(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  const decide = (decision: "unexplained" | "reopened", ids: string[], reason: string) =>
    run(async () => {
      await fetchAPI(scheduleUrl(caseId, matter.id, "/decisions"), { method: "POST", body: { decision, line_ids: ids, reason } })
      await client.invalidateQueries({ queryKey: ["financial-leads", caseId, matter.id] })
    })

  if (schedule.isLoading) return <p className="text-sm text-muted-foreground">Counting the payments marked unexplained…</p>
  if (schedule.isError)
    return (
      <p role="alert" className="text-sm text-red-700 dark:text-red-300">
        The schedule could not be loaded: {errorText(schedule.error)}
      </p>
    )
  const data = schedule.data as Schedule
  return (
    <section className="space-y-3 rounded border bg-card p-3" data-guide="embezzlement-schedule" data-tour="total-schedule" aria-label="Schedule">
      <div className="flex flex-col items-start gap-2 sm:flex-row sm:justify-between">
        <h4 className="min-w-0 text-sm font-semibold">{data.title}</h4>
        {data.marked > 0 && (
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            data-tour="total-download"
            onClick={() => void run(() => downloadProtectedFile(scheduleUrl(caseId, matter.id, "/export"), "schedule.xlsx"))}
          >
            Download the schedule
          </Button>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p>}
      {!data.ready && (
        <p className={`rounded p-3 text-sm ${NOT_COUNTED}`}>
          No account has a role yet. Set whose each account is on Who&apos;s who, so Loupe can tell which payments left the owner&apos;s money.
        </p>
      )}
      {data.marked === 0 ? (
        <p className={`rounded p-3 text-sm ${NOT_COUNTED}`}>
          No payment is marked unexplained yet. Mark leads unexplained in Review, or add a payment here, and it joins this schedule.
        </p>
      ) : (
        <>
          <Total data={data} />
          <p className="text-xs text-muted-foreground">{data.rule} {data.coverage}</p>
          {data.sections.map((s) => {
            const lines = data.lines.filter((l) => l.section === s.key)
            return lines.length ? (
              <div key={s.key} className="space-y-2">
                <h5 className="text-sm font-medium">{s.label}</h5>
                <ol className="space-y-2">
                  {lines.map((l) => (
                    <Line key={l.ids.join()} line={l} canEdit={canEdit} busy={busy} onOpen={setOpen} onTakeOut={(x, why) => decide("reopened", x.ids, why)} />
                  ))}
                </ol>
              </div>
            ) : null
          })}
          {data.not_added_count > 0 && (
            <details className={`rounded border p-3 text-sm ${NOT_COUNTED}`} data-tour="total-adds-zero" data-testid="schedule-adds-zero">
              <summary className="cursor-pointer">Adds 0, each with its reason: {payments(data.not_added_count)}</summary>
              <StatementLines lines={data.not_added} onOpen={setOpen} />
              {data.not_added.length < data.not_added_count && (
                <p className="text-xs text-muted-foreground">
                  The first {data.not_added.length.toLocaleString("en-US")} are shown. The download lists all of them.
                </p>
              )}
            </details>
          )}
          <Bridge data={data} onOpen={setOpen} />
        </>
      )}
      {data.pooled_words && <p className="text-xs text-red-700 dark:text-red-300">{data.pooled_words}</p>}
      {data.explained.payments > 0 && (
        <p className={`rounded border p-2 text-sm ${EXPLAINED}`}>
          Explained in Review, not in the total: {payments(data.explained.payments)}, {sum(data.explained.totals)}.
        </p>
      )}
      {data.needs_record.payments > 0 && (
        <p className={`rounded border p-2 text-sm ${NOT_COUNTED}`}>
          Waiting for a record, not in the total: {payments(data.needs_record.payments)}, {sum(data.needs_record.totals)}.
        </p>
      )}
      {canEdit && <AddPayment caseId={caseId} matterId={matter.id} busy={busy} onAdd={(ids, why) => decide("unexplained", ids, why)} onOpen={setOpen} />}
      {open && <LedgerSourceDialog caseId={caseId} transactionId={open} onClose={() => setOpen(null)} />}
    </section>
  )
}
