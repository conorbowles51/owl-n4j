import { useState, type ReactNode } from "react"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { openWayIn } from "../../stores/way-in"
import { dayText } from "../../lib/matters"
import { shortName, type ReachLine } from "../../lib/reaching"
import { partyOf, waysInUrl, type Counterparty, type PairFigure, type WayPair } from "../../lib/ways-in"
import { Figure, LineButton, Openable } from "./Step3FollowMoney"

// One meaning per colour: grey, not counted, with the reason; dashed violet, Loupe suggests.
const NOT_COUNTED = "border-l-4 border-l-zinc-400 bg-zinc-50 dark:bg-zinc-900/40"
const PAGE = 10
type More = { path: string; params: Record<string, string | null | undefined> }

function count(n: number, one: string, many = `${one}s`) {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`
}

export function Waiting({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="text-sm text-muted-foreground">
      {children}
    </p>
  )
}

export function Failed({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <p role="alert" className="text-sm text-red-700 dark:text-red-300">
      {error instanceof Error ? error.message : "This could not be loaded."}{" "}
      <button type="button" className="underline" onClick={retry}>
        Try again
      </button>
    </p>
  )
}

/** A list read a page at a time: the first rows come with the figure, the rest from the server, and the words always
 * say how many are shown. */
function PagedLines<T>({ first, total, more, pick, render }: {
  first: T[]
  total: number
  more: More
  pick: (body: Record<string, unknown>) => T[]
  render: (items: T[]) => ReactNode
}) {
  const [items, setItems] = useState(first)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState("")
  const { path, params } = more
  return (
    <div className="space-y-2">
      {render(items)}
      {items.length < total && (
        <p className="flex flex-wrap items-center gap-2 text-xs">
          Showing {items.length.toLocaleString("en-US")} of {total.toLocaleString("en-US")}.
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              setFailed("")
              try {
                const url = new URL(path, window.location.origin)
                for (const [k, v] of Object.entries(params)) if (v) url.searchParams.set(k, v)
                url.searchParams.set("offset", String(items.length))
                const body = (await fetchAPI(url.pathname + url.search)) as Record<string, unknown>
                setItems([...items, ...pick(body)])
              } catch (e) {
                setFailed(e instanceof Error ? e.message : "The next lines could not be loaded.")
              } finally {
                setBusy(false)
              }
            }}
          >
            {busy ? "Loading…" : "Show more"}
          </Button>
          {failed && <span role="alert" className="text-red-700 dark:text-red-300">{failed}</span>}
        </p>
      )}
    </div>
  )
}

function Pairs({ pairs, onOpen }: { pairs: WayPair[]; onOpen: (id: string) => void }) {
  return (
    <ul className="max-h-96 space-y-2 overflow-auto text-xs">
      {pairs.map((p) => (
        <li key={p.out.id} className="rounded border p-1.5">
          <LineButton line={p.out} onOpen={onOpen} />
          <div className="pl-3">
            <span className="text-muted-foreground">
              arrived {p.days === 0 ? "the same day" : `${count(Math.abs(p.days), "day")} ${p.days < 0 ? "before" : "later"}`}:
            </span>
            <LineButton line={p.into} onOpen={onOpen} />
          </div>
          <p className="px-1 text-muted-foreground">
            Paired because {p.why === "the same amount and dates only" ? "the amount is the same and the dates are close, and nothing else" : p.why}.
            {p.paid_in && <> Passes on the same amount that came in on {dayText(p.paid_in.date)}.</>}
          </p>
        </li>
      ))}
    </ul>
  )
}

/** A figure made of paired lines, opening into every pair. */
export function PairsFigure({ caseId, figure, summary, kind, from, to, accounts, grey, onOpen }: {
  caseId: string
  figure: PairFigure
  summary: ReactNode
  kind: string
  from?: string
  to?: string
  /** Only the pairs from the first account to the second, where a figure is one pair of accounts. */
  accounts?: [string, string]
  grey?: boolean
  onOpen: (id: string) => void
}) {
  return (
    <Openable tone={grey ? NOT_COUNTED : ""} summary={summary}>
      <PagedLines
        first={figure.pairs}
        total={figure.count}
        more={{ path: waysInUrl(caseId, "production/lines"), params: { kind, from_key: from, to_key: to, from_account: accounts?.[0], to_account: accounts?.[1] } }}
        pick={(body) => body.pairs as WayPair[]}
        render={(pairs) => <Pairs pairs={pairs} onOpen={onOpen} />}
      />
    </Openable>
  )
}

function where(c: Counterparty) {
  if (c.kind === "holder") {
    const held = c.accounts.map((a) => a.label).join(", ")
    if (c.relation === "same") return `the same holder's other account: ${held}`
    if (c.relation === "shared") return `an account they share a holder with: ${held}`
    return `holds an account in the case: ${held}`
  }
  if (c.kind === "named_holder")
    return `the line names them${c.how === "initial and surname" ? " by initial and surname" : ""}; they hold ${c.accounts
      .map((a) => a.label)
      .join(", ")}, where no matching line is seen`
  return null
}

/** Who an account or a person paid and was paid by, largest first. */
export function SidesList({ caseId, title, way, items, subject, onOpen }: {
  caseId: string
  title: string
  way: "in" | "out"
  items: Counterparty[]
  subject: Record<string, string | null | undefined>
  onOpen: (id: string) => void
}) {
  const [shown, setShown] = useState(PAGE)
  return (
    <section aria-label={title} className="min-w-0 space-y-2" data-tour={`way-in-paid-${way}`}>
      <h4 className="text-sm font-semibold">{title}</h4>
      {items.length === 0 && <p className="text-sm text-muted-foreground">No payments this way.</p>}
      {items.slice(0, shown).map((c) => {
        const held = where(c)
        return (
          <Openable
            key={c.key}
            summary={
              <>
                <span className="break-words font-medium">{c.name}</span> · <Figure totals={c} /> in {count(c.count, "payment")}
                {held && <span className="block pl-4 text-xs text-muted-foreground">{held}</span>}
              </>
            }
          >
            {c.kind !== "no_name" && c.relation !== "same" && (
              <p className="mb-2">
                <Button size="sm" variant="outline" onClick={() => openWayIn(caseId, "person", { ...personSubject(c.holder_key, c.name) })}>
                  Start from {shortName(c.name)}
                </Button>
              </p>
            )}
            <PagedLines
              first={c.lines}
              total={c.count}
              more={{ path: waysInUrl(caseId, "counterparty-lines"), params: { ...subject, way, key: c.key } }}
              pick={(body) => body.lines as ReachLine[]}
              render={(lines) => (
                <ul className="max-h-96 space-y-1 overflow-auto text-xs">
                  {lines.map((l) => (
                    <li key={l.id}>
                      <LineButton line={l} onOpen={onOpen} />
                    </li>
                  ))}
                </ul>
              )}
            />
          </Openable>
        )
      })}
      {items.length > PAGE && (
        <p className="flex flex-wrap items-center gap-2 text-xs">
          Showing {Math.min(shown, items.length)} of {items.length}, largest first.
          {shown < items.length && (
            <Button size="sm" variant="outline" onClick={() => setShown(shown + PAGE)}>
              Show more
            </Button>
          )}
        </p>
      )}
    </section>
  )
}

function personSubject(key: string | null, name: string) {
  const party = partyOf(key, name)
  return { partyId: "party_id" in party ? party.party_id : null, name }
}

/** A client-side pager for a list already on the page. */
export function Pager({ from, size, total, what, onMove }: { from: number; size: number; total: number; what: string; onMove: (from: number) => void }) {
  return (
    <p className="flex flex-wrap items-center gap-2 text-xs" data-tour={`way-in-pager-${what}`}>
      Showing {total ? from + 1 : 0} to {Math.min(from + size, total)} of {total.toLocaleString("en-US")} {what}.
      {total > size && (
        <>
          <Button size="sm" variant="outline" disabled={from === 0} onClick={() => onMove(Math.max(0, from - size))}>
            Previous
          </Button>
          <Button size="sm" variant="outline" disabled={from + size >= total} onClick={() => onMove(from + size)}>
            Next
          </Button>
        </>
      )}
    </p>
  )
}
