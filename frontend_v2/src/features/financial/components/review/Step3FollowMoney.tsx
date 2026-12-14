import { useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { PaidForSection } from "./PaidForSection"
import { dayText, minorText, type Matter } from "../../lib/matters"
import {
  firstName,
  reachingUrl,
  type GroupItem,
  type Reaching,
  type ReachLine,
  type ReachPair,
  type ReachPerson,
  type Route,
  type Totals,
} from "../../lib/reaching"

// One meaning per colour: red, ask about it; green, explained with its document; grey, not counted, with the reason;
// dashed violet, Loupe suggests.
const ASK = "border-l-4 border-l-red-600"
const NOT_COUNTED = "border-l-4 border-l-zinc-400 bg-zinc-50 dark:bg-zinc-900/40"

function amounts(values: Record<string, number>) {
  const keys = Object.keys(values).sort()
  if (!keys.length) return "0.00"
  return keys.map((k) => minorText(values[k], keys.length > 1 || k !== "USD" ? k : null)).join(" and ")
}

/** The counted figure, with lines of the lowest proof class listed beside it and never added. */
function Figure({ totals }: { totals: Totals }) {
  return (
    <span className="tabular-nums">
      {amounts(totals.counted)}
      {totals.p3.count > 0 && (
        <span className="ml-1 text-xs text-muted-foreground">
          (and {totals.p3.count} {totals.p3.count === 1 ? "line" : "lines"} of {amounts(totals.p3.totals)} read with too
          little support to add)
        </span>
      )}
    </span>
  )
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`
}

function LineButton({ line, onOpen }: { line: ReachLine; onOpen: (id: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onOpen(line.id)}
      className="w-full rounded px-1 text-left hover:bg-muted focus-visible:outline focus-visible:outline-2"
      title="Open this line on its statement"
    >
      <span className="tabular-nums">{dayText(line.date)}</span> · <span className="tabular-nums">{minorText(line.amount_minor)}</span>{" "}
      · <span className="break-words">{line.description}</span>
      <span className="text-muted-foreground"> · {line.account_label}{line.page ? `, page ${line.page}` : ""}</span>
    </button>
  )
}

function PairList({ pairs, onOpen }: { pairs: ReachPair[]; onOpen: (id: string) => void }) {
  return (
    <ul className="max-h-96 space-y-2 overflow-auto text-xs">
      {pairs.map((p) => (
        <li key={p.out.id} className="rounded border p-1.5">
          <LineButton line={p.out} onOpen={onOpen} />
          {p.into ? (
            <div className="pl-3">
              <span className="text-muted-foreground">
                arrived {p.days === 0 ? "the same day" : p.days && p.days < 0 ? `${-p.days} ${-p.days === 1 ? "day" : "days"} before` : `${p.days} ${p.days === 1 ? "day" : "days"} later`}:
              </span>
              <LineButton line={p.into} onOpen={onOpen} />
            </div>
          ) : (
            <p className="pl-4 text-muted-foreground">The line names them; the money is not seen arriving in an account in the case.</p>
          )}
        </li>
      ))}
    </ul>
  )
}

function Lines({ lines, onOpen }: { lines: ReachLine[]; onOpen: (id: string) => void }) {
  return (
    <ul className="max-h-96 space-y-1 overflow-auto text-xs">
      {lines.map((l) => (
        <li key={l.id}>
          <LineButton line={l} onOpen={onOpen} />
        </li>
      ))}
    </ul>
  )
}

/** A figure that opens into its statement lines. */
function Openable({ summary, children, tone = "" }: { summary: ReactNode; children: ReactNode; tone?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`rounded border p-2 ${tone}`}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="w-full text-left text-sm">
        <span aria-hidden="true" className="mr-1 inline-block w-3">{open ? "▾" : "▸"}</span>
        {summary}
      </button>
      {open && <div className="mt-2">{children}</div>}
    </div>
  )
}

function RouteBlock({ route, onOpen, owner }: { route: Route; onOpen: (id: string) => void; owner: string }) {
  const ownPay = route.key === "own_pay"
  return (
    <Openable
      tone={ownPay ? NOT_COUNTED : ASK}
      summary={
        <>
          <span className="font-medium">{route.label}</span> · {plural(route.count, "payment", "payments")} ·{" "}
          <Figure totals={route} /> left {owner}&apos;s money
          {ownPay && <span className="text-muted-foreground"> · kept apart, not in the figure above</span>}
          {!!route.not_seen_arriving && (
            <span className="text-muted-foreground"> · {route.not_seen_arriving} not seen arriving</span>
          )}
        </>
      }
    >
      {(route.through ?? []).map((t) => (
        <div key={t.account_id} className="mb-2 space-y-1 rounded bg-muted/40 p-2 text-xs">
          <p>
            Through {t.account}: the same amount went on to them for {t.same_amount_onward} of these; it differs for{" "}
            {t.differs_onward}.{t.names_a_bill > 0 && ` ${plural(t.names_a_bill, "line names", "lines name")} an invoice or bill.`}
          </p>
          {t.tracing.stopped ? (
            <p className="text-muted-foreground">{t.tracing.stopped}</p>
          ) : t.tracing.rules?.length ? (
            <>
              <p>How much of {owner}&apos;s money went on to them depends on the tracing rule. Each rule is shown; none is chosen.</p>
              <table className="w-full max-w-md text-left">
                <tbody>
                  {t.tracing.rules.map((r) => (
                    <tr key={r.rule} className="border-t">
                      <th scope="row" className="py-0.5 font-normal">{r.label}</th>
                      <td className="py-0.5 text-right tabular-nums">{minorText(r.reached_minor)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
        </div>
      ))}
      <PairList pairs={route.pairs} onOpen={onOpen} />
    </Openable>
  )
}

function asked(person: ReachPerson): Totals {
  const counted: Record<string, number> = {}
  const p3: Record<string, number> = {}
  let count = 0
  let p3count = 0
  for (const r of person.routes) {
    if (r.key === "own_pay") continue
    count += r.count
    p3count += r.p3.count
    for (const [k, v] of Object.entries(r.counted)) counted[k] = (counted[k] ?? 0) + v
    for (const [k, v] of Object.entries(r.p3.totals)) p3[k] = (p3[k] ?? 0) + v
  }
  return { count, counted, p3: { count: p3count, totals: p3 } }
}

function PersonCard({ person, owner, onOpen, routes }: { person: ReachPerson; owner: string; onOpen: (id: string) => void; routes?: Route[] }) {
  const name = firstName(person.name)
  const shown = routes ?? person.routes
  const total = asked({ ...person, routes: shown })
  return (
    <div className="space-y-2 rounded border bg-card p-3">
      <h4 className="text-sm font-semibold">
        Money reaching {person.name}
        <span className="font-normal text-muted-foreground"> · {person.role === "trusted" ? "trusted with it" : "who else benefited"}</span>
      </h4>
      <p className="text-sm">
        <Figure totals={total} /> in {plural(total.count, "payment", "payments")} left {owner}&apos;s money for {name}.
      </p>
      {shown.length === 0 && <p className="text-sm text-muted-foreground">No payment from {owner}&apos;s accounts reaches {name}&apos;s accounts.</p>}
      {shown.map((r) => (
        <RouteBlock key={r.key} route={r} onOpen={onOpen} owner={owner} />
      ))}
      {!routes && person.next_step.count > 0 && (
        <Openable
          tone={NOT_COUNTED}
          summary={
            <>
              The same money passed on to {name}: {plural(person.next_step.count, "payment", "payments")}, <Figure totals={person.next_step} />{" "}
              · not counted again
            </>
          }
        >
          <PairList pairs={person.next_step.pairs} onOpen={onOpen} />
        </Openable>
      )}
      {!routes && person.other_from_control.count > 0 && (
        <Openable
          tone={NOT_COUNTED}
          summary={
            <>
              Other transfers to {name} from an account under their control: {plural(person.other_from_control.count, "payment", "payments")},{" "}
              <Figure totals={person.other_from_control} /> · not counted; the tracing rules above say how much was {owner}&apos;s
            </>
          }
        >
          <PairList pairs={person.other_from_control.pairs} onOpen={onOpen} />
        </Openable>
      )}
      {!routes && person.returned.count > 0 && (
        <Openable
          tone={NOT_COUNTED}
          summary={
            <>
              Paid back into {owner}&apos;s accounts by {name}: {plural(person.returned.count, "payment", "payments")}, <Figure totals={person.returned} /> ·
              shown, never subtracted
            </>
          }
        >
          <PairList pairs={person.returned.pairs} onOpen={onOpen} />
        </Openable>
      )}
    </div>
  )
}

function GroupEntry({ item, owner, onOpen }: { item: GroupItem; owner: string; onOpen: (id: string) => void }) {
  const written = (item.as_written ?? {}) as Record<string, string | number | undefined>
  switch (item.kind) {
    case "person":
      return (
        <PersonCard
          person={{ name: item.name ?? "", role: (item.role as "trusted") ?? "trusted", routes: item.routes ?? [] } as ReachPerson}
          owner={owner}
          onOpen={onOpen}
          routes={item.routes ?? []}
        />
      )
    case "into_joint":
      return (
        <Openable tone={NOT_COUNTED} summary={<>Moved into an account held in several names ({(item.accounts ?? []).join(", ")}): <Figure totals={item} /> · still {owner}&apos;s money there; only what leaves it for someone is counted</>}>
          <PairList pairs={item.pairs ?? []} onOpen={onOpen} />
        </Openable>
      )
    case "cash":
      return (
        <Openable tone={ASK} summary={<>Cash taken out: {plural(item.count, "withdrawal", "withdrawals")}, <Figure totals={item} /></>}>
          <Lines lines={item.lines ?? []} onOpen={onOpen} />
        </Openable>
      )
    case "rest":
      return (
        <div className="space-y-1">
          <p className="text-sm">
            Everything else that left {owner}&apos;s accounts: <Figure totals={item} />, by payee as the line prints it.
          </p>
          {(item.payees ?? []).map((p) => (
            <Openable key={p.payee} summary={<>{p.payee}: {plural(p.count, "payment", "payments")}, <Figure totals={p} /></>}>
              <Lines lines={p.lines} onOpen={onOpen} />
            </Openable>
          ))}
          {!!item.more_payees && item.more && (
            <Openable summary={<>{plural(item.more_payees, "other payee", "other payees")}: <Figure totals={item.more} /></>}>
              <Lines lines={item.more.lines} onOpen={onOpen} />
            </Openable>
          )}
        </div>
      )
    case "paid_for":
      return (
        <Openable tone={ASK} summary={<>Paid for someone in the circle from {owner}&apos;s money: {plural(item.count, "payment", "payments")}, <Figure totals={item} /> · the reasons are on What changed</>}>
          <Lines lines={item.lines ?? []} onOpen={onOpen} />
        </Openable>
      )
    case "paid_for_missing":
      return <p className="rounded border p-2 text-sm text-muted-foreground">{item.words}</p>
    case "before_date":
      return (
        <Openable tone={ASK} summary={<>Reached {firstName(item.name ?? "")} before {dayText(item.date)}, the date in your brief: {plural(item.count, "payment", "payments")}, <Figure totals={item} /></>}>
          {item.words && <p className="mb-1 text-xs text-muted-foreground">{item.words}</p>}
          <PairList pairs={item.pairs ?? []} onOpen={onOpen} />
        </Openable>
      )
    case "date_not_tested":
      return <p className="rounded border p-2 text-sm text-muted-foreground">{item.words}</p>
    case "figure":
      return (
        <div className="space-y-1 rounded border p-2 text-sm">
          <p>
            Your brief says &ldquo;{String(written.quote ?? "")}&rdquo;
            {written.what ? ` (${String(written.what)})` : ""}. The statements show:
          </p>
          <ul className="space-y-0.5 text-xs">
            {(item.balances ?? []).map((b) => (
              <li key={b.account_id}>
                {b.account}:{" "}
                {b.fell_by_minor == null
                  ? "no printed opening or closing balance to compare"
                  : b.fell_by_minor >= 0
                    ? <>fell by <span className="tabular-nums">{minorText(b.fell_by_minor)}</span></>
                    : <>rose by <span className="tabular-nums">{minorText(-b.fell_by_minor)}</span></>}
                {b.closing_minor != null && <>, with <span className="tabular-nums">{minorText(b.closing_minor)}</span> still there on {dayText(b.end)}</>}
              </li>
            ))}
            {item.reached_named && (
              <li>
                Money that reached the people your brief names: <Figure totals={item.reached_named} />
              </li>
            )}
          </ul>
        </div>
      )
    case "own_moves":
      return (
        <Openable tone={NOT_COUNTED} summary={<>Moved between {owner}&apos;s own accounts: <Figure totals={item} /> · stayed {owner}&apos;s money, not counted</>}>
          <PairList pairs={item.pairs ?? []} onOpen={onOpen} />
        </Openable>
      )
    default:
      return null
  }
}

function Group({ title, items, owner, onOpen, empty }: { title: string; items: GroupItem[]; owner: string; onOpen: (id: string) => void; empty: string }) {
  return (
    <section aria-label={title} className="min-w-0 space-y-2 rounded border bg-background p-3">
      <h4 className="text-sm font-semibold">{title}</h4>
      {items.length === 0 && <p className="text-sm text-muted-foreground">{empty}</p>}
      {items.map((item, i) => (
        <GroupEntry key={`${item.kind}-${item.name ?? ""}-${i}`} item={item} owner={owner} onOpen={onOpen} />
      ))}
    </section>
  )
}

/** Follow the money (step 3): every route by which money left the owner's accounts for a trusted person or someone
 * else who benefited, each sum counted once, and with a brief, the three groups and the coverage line. */
export function Step3FollowMoney({ caseId, matter }: { caseId: string; matter: Matter; canEdit?: boolean }) {
  const reaching = useQuery({
    queryKey: ["financial-matters", caseId, "reaching", matter.id, matter.revision],
    queryFn: async () => (await fetchAPI(reachingUrl(caseId, matter.id))) as Reaching,
  })
  const [line, setLine] = useState<string | null>(null)
  const data = reaching.data
  const owner = data?.owners[0] ? firstName(data.owners[0]) : "the owner"
  return (
    <div data-guide="embezzlement-reaching" className="space-y-3">
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="What the colours mean">
        <span><span className="mr-1 inline-block h-3 w-3 bg-red-600 align-middle" />ask about it</span>
        <span><span className="mr-1 inline-block h-3 w-3 bg-emerald-600 align-middle" />explained, with its document</span>
        <span><span className="mr-1 inline-block h-3 w-3 bg-zinc-400 align-middle" />not counted, with the reason</span>
        <span><span className="mr-1 inline-block h-3 w-3 border border-dashed border-violet-600 align-middle" />Loupe suggests</span>
      </div>
      {reaching.isLoading && <p className="text-sm text-muted-foreground">Following the money through every account…</p>}
      {reaching.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {reaching.error instanceof Error ? reaching.error.message : "This step could not be loaded."}
        </p>
      )}
      {data && (
        <>
          <div className="space-y-1 text-sm">
            <h3 className="text-base font-semibold">
              Follow the money · {owner}&apos;s money
              {data.period.start && (
                <span className="font-normal text-muted-foreground"> · {dayText(data.period.start)} to {dayText(data.period.end)}</span>
              )}
            </h3>
            <p className="text-xs text-muted-foreground">
              Two lines are paired when the amount is the same to the cent: transfers within {data.rules.transfer_window_days} days,
              checks within {data.rules.check_window_days} days before or after. Each sum is counted once, where it left {owner}&apos;s
              money. Every figure opens into its statement lines.
            </p>
          </div>
          {data.unmarked_accounts.length > 0 && (
            <p className={`rounded border p-2 text-xs ${NOT_COUNTED}`}>
              Not counted until you say whose they are on Who&apos;s who: {data.unmarked_accounts.map((a) => a.label).join(", ")}.
            </p>
          )}
          {data.people.length === 0 && (
            <p className="rounded border p-3 text-sm">
              Nobody is marked as trusted with the money or as someone else who benefited. Add them on Who&apos;s who and their
              routes appear here.
            </p>
          )}
          {data.brief ? (
            <>
              <p className="rounded border bg-card p-3 text-sm font-medium" data-guide="embezzlement-coverage">
                Your brief points at <Figure totals={{ count: 0, counted: data.brief.coverage.named, p3: { count: 0, totals: {} } }} /> of
                the <Figure totals={{ count: data.brief.coverage.left_count, counted: data.brief.coverage.left, p3: data.brief.coverage.left_p3 }} /> that
                left {owner}&apos;s accounts (moves between them left out). The rest is shown.
              </p>
              <div className="grid gap-3 lg:grid-cols-3">
                <Group title="From your brief" items={data.brief.from_brief} owner={owner} onOpen={setLine} empty="Nobody your brief names is marked in the matter." />
                <Group title="Found outside your brief" items={data.brief.outside} owner={owner} onOpen={setLine} empty="Nothing outside your brief." />
                <Group title="Against your brief" items={data.brief.against} owner={owner} onOpen={setLine} empty="Nothing in the statements goes against your brief's dates or figures." />
              </div>
            </>
          ) : (
            <>
              {data.people.map((p) => (
                <PersonCard key={`${p.role_id}-${p.name}`} person={p} owner={owner} onOpen={setLine} />
              ))}
              {data.into_joint.count > 0 && (
                <GroupEntry item={{ ...data.into_joint, kind: "into_joint", accounts: [...new Set(data.into_joint.pairs.map((x) => x.into?.account_label ?? ""))] }} owner={owner} onOpen={setLine} />
              )}
              {data.moves_own.count > 0 && <GroupEntry item={{ ...data.moves_own, kind: "own_moves" }} owner={owner} onOpen={setLine} />}
            </>
          )}
          {data.unassigned.count > 0 && (
            <Openable tone={NOT_COUNTED} summary={<>Reached an account in the circle that is not tied to one person: <Figure totals={data.unassigned} /> · mark whose account it is on Who&apos;s who</>}>
              <PairList pairs={data.unassigned.pairs} onOpen={setLine} />
            </Openable>
          )}
          {!data.brief && <PaidForSection caseId={caseId} part="money" matterId={matter.id} />}
          <p className="text-xs text-muted-foreground">{data.limitation}</p>
        </>
      )}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}
