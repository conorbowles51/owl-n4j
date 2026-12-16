import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { fetchAPI } from "@/lib/api-client"
import { correctionMoney } from "../../lib/correction-contract"
import { beforeAfterResponse, beforeAfterUrl, dayWords, depositTotals, type BeforeAfter, type DepositFill } from "../../lib/before-after"

const plain = (minor: string, currency: string) => correctionMoney(minor, currency).replace(` ${currency}`, "")

/**
 * Fills the bank deposits worksheet from the ledger figures What changed shows. The amount and its basis are filled;
 * the person still cites the statements and calculates, so every figure stays theirs to check.
 */
export function DepositsFromWhatChanged({ caseId, currency, start, end, onUse }: {
  caseId: string; currency: string; start: string; end: string; onUse: (fill: DepositFill) => void
}) {
  const [asked, setAsked] = useState(false)
  const query = useQuery({
    queryKey: ["financial-before-after", caseId, null],
    queryFn: async () => beforeAfterResponse.parse(await fetchAPI(beforeAfterUrl(caseId))) as BeforeAfter,
    enabled: asked,
    staleTime: 60_000,
  })
  if (!asked)
    return (
      <Button size="sm" variant="outline" onClick={() => setAsked(true)}>
        Show the trusted person's deposits from What changed
      </Button>
    )
  if (query.isPending) return <p>Reading the deposits…</p>
  if (query.isError) return <p role="alert">The deposits could not be read. {(query.error as Error).message}</p>
  if (!currency) return <p>Choose the currency above first; only deposits in that currency are filled.</p>
  const t = depositTotals(query.data, currency, start, end)
  if (!t.accounts.length)
    return <p>No account is marked as the trusted person's on Who's who, so there are no deposits to fill from.</p>
  const where = `into ${t.accounts.join("; ")}`
  const when = t.first ? ` from ${dayWords(t.first)} to ${dayWords(t.last)}` : ""
  const basis = (what: string, count: number) =>
    `From What changed: ${count} ${what}${when} ${where}. Every line opens on its statement page there. Cite the statements below.`
  return (
    <div className="space-y-2 rounded border p-3" data-testid="deposits-from-what-changed">
      <p>Deposits {where}{start || end ? ", inside the period above" : ""}:</p>
      <ul className="list-disc pl-5">
        {t.classes.map((c) => (
          <li key={c.key}>{c.words}: {c.count} {c.count === 1 ? "deposit" : "deposits"}, {plain(c.minor, currency)} {currency}</li>
        ))}
      </ul>
      {(t.outside > 0 || t.otherCurrency > 0) && (
        <p className="text-muted-foreground">
          Not filled: {t.outside > 0 ? `${t.outside} outside the period` : ""}
          {t.outside > 0 && t.otherCurrency > 0 ? ", " : ""}
          {t.otherCurrency > 0 ? `${t.otherCurrency} in another currency` : ""}.
        </p>
      )}
      <p className="text-muted-foreground">
        Non-income here is only money from their own other accounts and refunds. Money from the owner&apos;s accounts,
        or from an account with no role on Who&apos;s who, stays in the deposits. Loans or gifts a person has recorded
        are not in these figures: add them to the non-income amount yourself.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={!t.all.count} disabledReason="No deposit in this period and currency can be filled in."
          onClick={() => onUse({ term: "deposits", amount: plain(t.all.minor, currency), basis: basis("deposits", t.all.count) })}>
          Fill total deposits ({plain(t.all.minor, currency)})
        </Button>
        <Button size="sm" variant="outline" disabled={!t.notIncome.count}
          disabledReason="No deposit here comes from their own other accounts or a refund."
          onClick={() => onUse({ term: "nonincome", amount: plain(t.notIncome.minor, currency),
            basis: basis("deposits from their own other accounts or refunds", t.notIncome.count) })}>
          Fill transfers from their other accounts and refunds as non-income ({plain(t.notIncome.minor, currency)})
        </Button>
      </div>
    </div>
  )
}
