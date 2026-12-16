import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText } from "../../lib/matters"
import { waysInUrl, type PairFigure, type Production } from "../../lib/ways-in"
import { openWayIn } from "../../stores/way-in"
import { Figure } from "./Step3FollowMoney"
import { Failed, Pager, PairsFigure, Waiting } from "./WayInParts"

const HOLDERS = 10
const FLOWS = 10

/** The whole production: every account with its holder, and the largest sums that moved between holders. */
export function FromProduction({ caseId }: { caseId: string }) {
  const view = useQuery({
    queryKey: ["financial-matters", caseId, "ways-in", "production"],
    queryFn: async () => (await fetchAPI(waysInUrl(caseId, "production"))) as Production,
  })
  const [line, setLine] = useState<string | null>(null)
  const [holderFrom, setHolderFrom] = useState(0)
  const [flowFrom, setFlowFrom] = useState(0)
  if (view.isError) return <Failed error={view.error} retry={() => void view.refetch()} />
  if (!view.data) return <Waiting>Reading every account and payment in the case. A large case takes about half a minute.</Waiting>
  const d = view.data
  const apart: [string, PairFigure, string][] = [
    ["own", d.own_moves, "Moved between one holder's own accounts: not money between people"],
    ["shared", d.shared_moves, "Moved between an account and one the same person holds with someone else: not counted as money between people"],
    ["unknown", d.unknown_moves, "Moved to or from an account with no holder printed: nothing says whose it is"],
    ["amount_only", d.not_counted, "The same amount on close dates in two accounts, with nothing else tying the lines: not counted"],
  ]
  return (
    <div className="space-y-4" data-tour="way-in-production">
      <section aria-label="Money between account holders" className="space-y-2" data-tour="way-in-flows">
        <h3 className="text-sm font-semibold">Largest sums between account holders</h3>
        <p className="text-xs text-muted-foreground">
          A payment out of one account and into another: the same amount to the cent, within {d.rules.transfer_window_days} days (a check,{" "}
          {d.rules.check_window_days}), where the lines name the other side, print its number or are worded as a transfer or a check. Each
          payment is counted once. The sums are not added together, because money can pass through more than one holder.
        </p>
        {d.flow_count === 0 && <p className="text-sm">No payment between two different account holders in this case was found.</p>}
        <ol className="space-y-2">
          {d.flows.slice(flowFrom, flowFrom + FLOWS).map((f) => (
            <li key={`${f.from_key}>${f.to_key}`}>
              <PairsFigure
                caseId={caseId}
                figure={f}
                kind="between"
                from={f.from_key}
                to={f.to_key}
                onOpen={setLine}
                summary={
                  <>
                    <span className="break-words font-medium">{f.from_name}</span> paid <span className="break-words font-medium">{f.to_name}</span>:{" "}
                    <Figure totals={f} /> in {f.count.toLocaleString("en-US")} {f.count === 1 ? "payment" : "payments"}
                    {f.passed_on.count > 0 && (
                      <span className="text-muted-foreground">
                        {" "}
                        · <Figure totals={f.passed_on} /> of it passes on the same amount received from someone else within{" "}
                        {d.rules.transfer_window_days} days
                      </span>
                    )}
                  </>
                }
              />
            </li>
          ))}
        </ol>
        {d.flow_count > 0 && <Pager from={flowFrom} size={FLOWS} total={d.flow_count} what="pairs of holders" onMove={setFlowFrom} />}
        {apart
          .filter(([, figure]) => figure.count > 0)
          .map(([kind, figure, words]) => (
            <PairsFigure
              key={kind}
              caseId={caseId}
              figure={figure}
              kind={kind}
              grey
              onOpen={setLine}
              summary={
                <>
                  {words}: <Figure totals={figure} /> in {figure.count.toLocaleString("en-US")} {figure.count === 1 ? "pair of lines" : "pairs of lines"}
                </>
              }
            />
          ))}
      </section>
      <section aria-label="Accounts and holders" className="space-y-2" data-tour="way-in-accounts">
        <h3 className="text-sm font-semibold">
          Every account in the case: {d.accounts.toLocaleString("en-US")} {d.accounts === 1 ? "account" : "accounts"} with{" "}
          {d.payments.toLocaleString("en-US")} {d.payments === 1 ? "payment" : "payments"}
        </h3>
        <p className="text-xs text-muted-foreground">
          Grouped by the holder&apos;s name as recorded, whole. The same name can belong to two people, and one person can appear under two
          spellings.
          {d.accounts_as_recorded > d.accounts && ` The case holds ${d.accounts_as_recorded} account records; those someone joined as one account are shown as one.`}
        </p>
        <ul className="space-y-2">
          {d.holders.slice(holderFrom, holderFrom + HOLDERS).map((h) => (
            <li key={h.key} className="min-w-0 space-y-1 rounded border p-2 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="min-w-0 break-words font-medium">{h.name}</span>
                {h.printed && h.holders.length === 1 && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => openWayIn(caseId, "person", { name: h.name, partyId: h.key.startsWith("party:") ? h.key.slice(6) : null })}
                  >
                    Start from this person or business
                  </Button>
                )}
              </div>
              <ul className="space-y-1">
                {h.accounts.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 pl-3">
                    <span className="min-w-0 break-words">
                      {a.label}
                      <span className="text-muted-foreground">
                        {" "}
                        · {a.payments.toLocaleString("en-US")} {a.payments === 1 ? "payment" : "payments"}
                        {a.first && `, ${dayText(a.first)} to ${dayText(a.last)}`}
                        {a.also_printed.length > 0 && ` · also printed as ${a.also_printed.join(", ")}`}
                      </span>
                    </span>
                    <Button size="sm" variant="ghost" onClick={() => openWayIn(caseId, "account", { accountId: a.id })}>
                      Start from this account
                    </Button>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
        <Pager from={holderFrom} size={HOLDERS} total={d.holders.length} what="holders" onMove={setHolderFrom} />
      </section>
      <p className="text-xs text-muted-foreground">{d.limitation}</p>
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}
