import { dayText, minorText, type Matter } from "../../lib/matters"
import { SchedulePanel } from "./SchedulePanel"
import { StatedLoss } from "./StatedLoss"
import { useOwed, type OwedAccount, type OwedView } from "../../lib/owed"

const money = (v: number | string | null | undefined) => minorText(v == null ? null : Number(v))

function owners(account: OwedAccount) {
  const names = account.owners.filter((o) => o.owed_minor > 0).map((o) => o.name)
  if (names.length <= 3) return names.join(", ").replace(/, ([^,]*)$/, " and $1")
  return `${names.slice(0, 3).join(", ")} and ${names.length - 3} more`
}

function Sharing({ account, view }: { account: OwedAccount; view: OwedView }) {
  const t = account.tracing
  if (!t) return null
  if (!t.owners.length) return <p className="text-sm text-muted-foreground">{t.words}</p>
  return (
    <div className="space-y-2" data-tour="total-sharing-rules">
      <h5 className="text-sm font-medium">
        How the {money(t.pool_minor)} left on {dayText(t.date)} would be shared among the owners still owed, under each rule
      </h5>
      <p className="text-xs text-muted-foreground">
        Every rule&apos;s figure is shown and none is chosen: which rule applies is decided outside the statements.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left align-bottom">
              <th className="pr-2 font-medium">Owner</th>
              <th className="pr-2 text-right font-medium">Owed</th>
              {view.rules.map((r) => (
                <th key={r.key} className="pr-2 text-right font-medium" title={r.words}>
                  {r.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {t.owners.map((o) => (
              <tr key={o.id} className="border-t">
                <td className="pr-2">{o.name}</td>
                <td className="pr-2 text-right tabular-nums">{money(o.owed_minor)}</td>
                {view.rules.map((r) => (
                  <td key={r.key} className="pr-2 text-right tabular-nums">
                    {money(o.shares[r.key])}
                  </td>
                ))}
              </tr>
            ))}
            {t.totals && (
              <tr className="border-t font-medium">
                <td className="pr-2">All</td>
                <td className="pr-2 text-right tabular-nums">{money(t.owed_minor)}</td>
                {view.rules.map((r) => (
                  <td key={r.key} className="pr-2 text-right tabular-nums">
                    {money(t.totals?.[r.key])}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
        {view.rules.map((r) => (
          <li key={r.key}>
            <span className="font-medium text-foreground">{r.label}.</span> {r.words}
          </li>
        ))}
      </ul>
      {t.words && <p className="text-xs text-muted-foreground">{t.words}</p>}
    </div>
  )
}

/** The total (step 6): the schedule of payments marked unexplained, each sum counted once, then, for each account
 * holding several people's money, the shortfall against what is owed to its owners and how what is left would be shared
 * under each rule. */
export function Step6Total({ caseId, matter, canEdit = false }: { caseId: string; matter: Matter; canEdit?: boolean }) {
  const owed = useOwed(caseId, matter)
  const pooled = (owed.data?.accounts ?? []).filter((a) => a.kind === "pooled" && a.status !== "no_owners")
  return (
    <div className="space-y-3" data-guide="embezzlement-total">
      <SchedulePanel caseId={caseId} matter={matter} canEdit={canEdit} />
      {owed.isLoading && <p className="text-sm text-muted-foreground">Working out what is owed to each owner…</p>}
      {owed.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {owed.error instanceof Error ? owed.error.message : "This step could not be loaded."}
        </p>
      )}
      {owed.data &&
        pooled.map((a) => (
          <section key={a.account_id} className="space-y-2 rounded border bg-card p-3" data-tour="total-shortfall" aria-label={a.label}>
            <h4 className="text-sm font-semibold">
              Shortfall against what is owed to {owners(a) || "its owners"} (from the amounts you entered): {a.label}
            </h4>
            {a.last && (
              <p className="text-sm">
                On {dayText(a.last.date)} the account holds <span className="tabular-nums">{money(a.last.bank_minor)}</span> against{" "}
                <span className="tabular-nums">{money(a.last.owed_minor)}</span> owed:{" "}
                <span className={a.last.short_minor > 0 ? "font-medium text-red-700 dark:text-red-300" : ""}>
                  short <span className="tabular-nums">{money(a.last.short_minor)}</span>
                </span>
                .{a.status === "incomplete" && " The figures are incomplete: some deposits are attributed to no one."}
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              Whether any payment was allowed is outside the statements. The month by month figures and every line are on Follow the money.
            </p>
            <Sharing account={a} view={owed.data} />
          </section>
        ))}
      {owed.data && !pooled.length && matter.accounts.some((a) => a.kind === "pooled") && (
        <p className="text-sm text-muted-foreground">
          The account holding several people&apos;s money has no owners entered, so there is no shortfall to show. Enter whose money it holds on Follow the money.
        </p>
      )}
      <StatedLoss caseId={caseId} matter={matter} />
    </div>
  )
}
