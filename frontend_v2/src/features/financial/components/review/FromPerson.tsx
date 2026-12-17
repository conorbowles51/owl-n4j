import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText, type Matter } from "../../lib/matters"
import { shortName } from "../../lib/reaching"
import { waysInUrl, type PersonView, type WayAccount, type WayPerson } from "../../lib/ways-in"
import type { WayInSubject } from "../../stores/way-in"
import { MatterChooser, type ChooserHolder } from "./MatterChooser"
import { Figure, PersonCard } from "./Step3FollowMoney"
import { Failed, PairsFigure, SidesList, Waiting } from "./WayInParts"
import { useSuggestionsReady } from "../../hooks/use-suggestions-ready"

const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"

export function AccountFacts({ account }: { account: WayAccount }) {
  return (
    <li className="min-w-0 break-words">
      <span className="font-medium">{account.label}</span>
      <span className="text-muted-foreground">
        {" "}
        · held by {account.holders.join(" and ") || "nobody printed on the statements"} · {account.payments.toLocaleString("en-US")}{" "}
        {account.payments === 1 ? "payment" : "payments"}
        {account.first && `, ${dayText(account.first)} to ${dayText(account.last)}`}
        {account.also_printed.length > 0 && ` · also printed as ${account.also_printed.join(", ")}`}
      </span>
    </li>
  )
}

/** From a person or business: their accounts, the money that reached them, who else they dealt with, and a matter
 * started with them in the role the investigator picks. */
export function FromPerson({ caseId, matters, canEdit, subject, onStarted }: {
  caseId: string
  matters: Matter[]
  canEdit: boolean
  subject?: WayInSubject
  onStarted: (matter: Matter) => void
}) {
  const people = useQuery({
    queryKey: ["financial-matters", caseId, "ways-in", "people"],
    queryFn: async () => (await fetchAPI(waysInUrl(caseId, "people"))) as { people: WayPerson[]; total: number },
  })
  const [search, setSearch] = useState("")
  const [picked, setPicked] = useState<WayInSubject | null>(subject?.name || subject?.partyId ? subject : null)
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  const matching = (people.data?.people ?? []).filter((p) => words.every((w) => p.name.toLocaleLowerCase().includes(w)))
  const shown = matching.slice(0, 20)
  return (
    <div className="space-y-3" data-tour="way-in-person">
      <div className="space-y-2">
        <label className="grid max-w-md gap-1 text-sm">
          Find a person or business in this case
          <input className={field} value={search} placeholder="Name" onChange={(e) => setSearch(e.target.value)} />
        </label>
        {people.isLoading && <Waiting>Reading the names in this case…</Waiting>}
        {people.isError && <Failed error={people.error} retry={() => void people.refetch()} />}
        {people.data && (
          <>
            <ul className="flex flex-wrap gap-2">
              {shown.map((p) => {
                const on = picked?.partyId ? picked.partyId === p.party_id : picked?.name === p.name
                return (
                  <li key={p.party_id ?? p.name} className="max-w-full">
                    <Button
                      size="sm"
                      variant={on ? "primary" : "outline"}
                      aria-pressed={on}
                      className="h-auto py-1 max-w-full whitespace-normal text-left"
                      onClick={() => setPicked({ partyId: p.party_id, name: p.name })}
                    >
                      {p.name} · {p.accounts ? `${p.accounts} ${p.accounts === 1 ? "account" : "accounts"}` : "no account in the case"}
                    </Button>
                  </li>
                )
              })}
            </ul>
            {matching.length > shown.length && (
              <p className="text-xs text-muted-foreground">
                Showing {shown.length} of {matching.length} names. Type more of the name to narrow them.
              </p>
            )}
            {search.trim().length > 2 && !matching.some((p) => p.name.toLocaleLowerCase() === search.trim().toLocaleLowerCase()) && (
              <Button size="sm" variant="outline" className="h-auto py-1 whitespace-normal" onClick={() => setPicked({ name: search.trim() })}>
                Look for &ldquo;{search.trim()}&rdquo; on the statement lines
              </Button>
            )}
          </>
        )}
      </div>
      {picked && <Person key={picked.partyId ?? picked.name} caseId={caseId} subject={picked} matters={matters} canEdit={canEdit} onStarted={onStarted} />}
    </div>
  )
}

function Person({ caseId, subject, matters, canEdit, onStarted }: {
  caseId: string
  subject: WayInSubject
  matters: Matter[]
  canEdit: boolean
  onStarted: (matter: Matter) => void
}) {
  const suggestions = useSuggestionsReady(caseId)
  const params = { party_id: subject.partyId, name: subject.partyId ? null : subject.name }
  const view = useQuery({
    queryKey: ["financial-matters", caseId, "ways-in", "person", subject.partyId ?? subject.name],
    queryFn: async () => (await fetchAPI(waysInUrl(caseId, "person", params))) as PersonView,
    enabled: suggestions.ready,
  })
  const [line, setLine] = useState<string | null>(null)
  const data = view.data
  const holders = useMemo(() => (data ? chooserHolders(data) : []), [data])
  if (view.isError) return <Failed error={view.error} retry={() => void view.refetch()} />
  if (!data) return <Waiting>Reading every account in the case for {subject.name}. A large case takes about half a minute.</Waiting>
  const name = shortName(data.name)
  return (
    <div className="space-y-4 border-t pt-3">
      <h3 className="text-base font-semibold">{data.name}</h3>
      <section aria-label="Accounts" className="space-y-1 text-sm">
        <h4 className="font-semibold">Accounts {name} holds</h4>
        {data.accounts.length + data.shared_accounts.length === 0 && (
          <p className="text-muted-foreground">No account in the case is recorded under this exact name.</p>
        )}
        <ul className="space-y-1">
          {[...data.accounts, ...data.shared_accounts].map((a) => (
            <AccountFacts key={a.id} account={a} />
          ))}
        </ul>
      </section>
      <section aria-label="Money that reached them" className="space-y-2" data-tour="way-in-reached">
        <h4 className="text-sm font-semibold">Money that reached {name} from other account holders</h4>
        <p className="text-xs text-muted-foreground">
          Read by the same rules as Follow the money: the same amount to the cent, transfers within{" "}
          {data.rules.transfer_window_days} days, checks within {data.rules.check_window_days} days. Every line opens on its statement.
        </p>
        {data.reached.length === 0 && (
          <p className="text-sm text-muted-foreground">No payment from another account holder in the case reaches {name}.</p>
        )}
        {data.reached.map((r) => (
          <div key={r.from_key} className="space-y-1">
            <p className="text-sm">
              From <span className="font-medium">{r.from_name}</span> ({r.accounts.map((a) => a.label).join(", ")}
              {r.joint_accounts.length > 0 && `, and out of the account both hold: ${r.joint_accounts.map((a) => a.label).join(", ")}`})
            </p>
            <PersonCard person={r.person} owner={`${shortName(r.from_name)}'s`} onOpen={setLine} neutral />
          </div>
        ))}
      </section>
      {data.behind.length > 0 && (
        <section aria-label="One step back" className="space-y-2" data-tour="way-in-behind">
          <h4 className="text-sm font-semibold">One step back: who paid the accounts that paid {name}</h4>
          <p className="text-xs text-muted-foreground">Shown to follow, not counted as reaching {name}.</p>
          {data.behind.map((b) => (
            <PairsFigure
              key={`${b.account.id}-${b.into.id}`}
              caseId={caseId}
              figure={b}
              kind="between"
              from={b.from_key}
              to={b.to_key}
              accounts={[b.account.id, b.into.id]}
              grey
              onOpen={setLine}
              summary={
                <>
                  <span className="break-words font-medium">{b.account.holders.join(" and ")}</span>, {b.account.label}, paid{" "}
                  {b.into.holders.join(" and ")}, {b.into.label}: <Figure totals={b} /> in {b.count} {b.count === 1 ? "payment" : "payments"}
                </>
              }
            />
          ))}
        </section>
      )}
      {data.accounts.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-2">
          <SidesList caseId={caseId} title={`Paid into ${name}'s own accounts`} way="in" items={data.in} subject={params} onOpen={setLine} />
          <SidesList caseId={caseId} title={`Paid out of ${name}'s own accounts`} way="out" items={data.out} subject={params} onOpen={setLine} />
        </div>
      )}
      <Suggested suggestions={data.suggestions} failed={suggestions.failed} />
      {canEdit && <MatterChooser caseId={caseId} way="person" holders={holders} matters={matters} onStarted={onStarted} />}
      <p className="text-xs text-muted-foreground">{data.limitation}</p>
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}

/** Loupe's suggestions that touch this person or account, to confirm on Who's who once a matter exists. */
export function Suggested({ suggestions, failed }: { suggestions: PersonView["suggestions"]; failed: boolean }) {
  if (failed) return <p className="text-sm text-muted-foreground">Loupe&apos;s suggestions could not be read. Who&apos;s who shows them when they can.</p>
  if (!suggestions.length) return null
  return (
    <section aria-label="Loupe suggests" className="space-y-1 rounded border border-dashed border-violet-600 p-2 text-sm" data-tour="way-in-suggestions">
      <h4 className="font-semibold">Loupe suggests</h4>
      <ul className="list-disc space-y-1 pl-5">
        {suggestions.map((s) => (
          <li key={s.id} className="break-words">
            {s.summary} {s.status === "confirmed" && <span className="text-muted-foreground">(confirmed on Who&apos;s who)</span>}
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">None of these counts until someone confirms it. Once a matter is started, confirm or reject each on Who&apos;s who.</p>
    </section>
  )
}

/** Everyone on the screen who can be given a role: this person first, then the holders whose money reached them. */
function chooserHolders(data: PersonView): ChooserHolder[] {
  const out: ChooserHolder[] = [{ key: data.holder_key, name: data.name, accounts: data.accounts }]
  const seen = new Set([data.holder_key])
  for (const a of data.shared_accounts) {
    if (seen.has(a.holder_key)) continue
    seen.add(a.holder_key)
    out.push({ key: a.holder_key, name: a.holders.join(" and "), several: true, accounts: data.shared_accounts.filter((x) => x.holder_key === a.holder_key) })
  }
  for (const r of data.reached) {
    if (seen.has(r.from_key)) continue
    seen.add(r.from_key)
    out.push({ key: r.from_key, name: r.from_name, several: r.from_key.includes(" + "), accounts: r.accounts })
  }
  for (const b of data.behind) {
    if (seen.has(b.from_key)) continue
    seen.add(b.from_key)
    out.push({ key: b.from_key, name: b.account.holders.join(" and "), several: b.from_key.includes(" + "), accounts: [{ id: b.account.id, label: b.account.label }] })
  }
  return out
}
