import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { mattersResponse, mattersUrl, type Matter, type MattersResponse } from "../../lib/matters"
import { partyOf, waysInUrl, type AccountView } from "../../lib/ways-in"
import type { WayInSubject } from "../../stores/way-in"
import { openWayIn } from "../../stores/way-in"
import { AccountFacts } from "./FromPerson"
import { MatterChooser } from "./MatterChooser"
import { Failed, SidesList, Waiting } from "./WayInParts"
import { useSuggestionsReady } from "../../hooks/use-suggestions-ready"

const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
const SHOWN = 12

/** From an account: its holders, the facts Loupe suggests about it, who it paid and was paid by, and a matter started
 * with it. */
export function FromAccount({ caseId, matters, canEdit, subject, onStarted }: {
  caseId: string
  matters: Matter[]
  canEdit: boolean
  subject?: WayInSubject
  onStarted: (matter: Matter) => void
}) {
  const list = useQuery({
    queryKey: ["financial-matters", caseId],
    queryFn: async () => mattersResponse.parse(await fetchAPI(mattersUrl(caseId))) as MattersResponse,
  })
  const [search, setSearch] = useState("")
  const [picked, setPicked] = useState(subject?.accountId ?? "")
  const accounts = list.data?.case_accounts
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  const matching = (accounts?.accounts ?? []).filter((a) => words.every((w) => a.label.toLocaleLowerCase().includes(w)))
  return (
    <div className="space-y-3" data-tour="way-in-account">
      <label className="grid max-w-md gap-1 text-sm">
        Find an account by holder, bank or number
        <input className={field} value={search} placeholder="Holder, bank or last digits" onChange={(e) => setSearch(e.target.value)} />
      </label>
      {list.isLoading && <Waiting>Reading the accounts in this case…</Waiting>}
      {accounts && (
        <>
          <ul className="space-y-1">
            {matching.slice(0, SHOWN).map((a) => (
              <li key={a.id}>
                <Button
                  size="sm"
                  variant={picked === a.id ? "primary" : "outline"}
                  aria-pressed={picked === a.id}
                  className="h-auto py-1 max-w-full whitespace-normal break-words text-left"
                  onClick={() => setPicked(a.id)}
                >
                  {a.label}
                </Button>
              </li>
            ))}
          </ul>
          {matching.length > SHOWN && (
            <p className="text-xs text-muted-foreground">
              Showing {SHOWN} of {matching.length} accounts. Type part of the holder, bank or number to narrow them.
            </p>
          )}
          {accounts.total > accounts.shown && (
            <p className="text-xs text-muted-foreground">
              This list holds {accounts.shown} of the case&apos;s {accounts.total} accounts.
            </p>
          )}
          {matching.length === 0 && <p className="text-sm text-muted-foreground">No account matches.</p>}
        </>
      )}
      {picked && <Account key={picked} caseId={caseId} accountId={picked} matters={matters} canEdit={canEdit} onStarted={onStarted} />}
    </div>
  )
}

function Account({ caseId, accountId, matters, canEdit, onStarted }: {
  caseId: string
  accountId: string
  matters: Matter[]
  canEdit: boolean
  onStarted: (matter: Matter) => void
}) {
  const suggestions = useSuggestionsReady(caseId)
  const view = useQuery({
    queryKey: ["financial-matters", caseId, "ways-in", "account", accountId],
    queryFn: async () => (await fetchAPI(waysInUrl(caseId, "account", { account_id: accountId }))) as AccountView,
    enabled: suggestions.ready,
  })
  const [line, setLine] = useState<string | null>(null)
  if (view.isError) return <Failed error={view.error} retry={() => void view.refetch()} />
  if (!view.data) return <Waiting>Reading this account against every other in the case. A large case takes about half a minute.</Waiting>
  const { account, limitation } = view.data
  const several = account.holders.length !== 1
  const subject = { account_id: accountId }
  return (
    <div className="space-y-4 border-t pt-3">
      <h3 className="break-words text-base font-semibold">{account.label}</h3>
      <ul className="text-sm">
        <AccountFacts account={account} />
      </ul>
      {account.suggested.map((f) => (
        <p key={f.suggestion_id} className="rounded border border-dashed border-violet-600 p-2 text-sm" data-tour="way-in-suggestions">
          Loupe suggests: {f.reason} {f.status === "confirmed" ? "Confirmed on Who's who." : "It counts only if you say so below or confirm it on Who's who."}
        </p>
      ))}
      <div className="grid gap-4 lg:grid-cols-2">
        <SidesList caseId={caseId} title="Largest paid in by" way="in" items={view.data.in} subject={subject} onOpen={setLine} />
        <SidesList caseId={caseId} title="Largest paid out to" way="out" items={view.data.out} subject={subject} onOpen={setLine} />
      </div>
      {account.holders.length > 0 && (
        <p className="flex flex-wrap items-center gap-2 text-sm">
          {account.holders.map((name) => (
            <Button
              key={name}
              size="sm"
              variant="outline"
              className="h-auto py-1 max-w-full whitespace-normal"
              onClick={() => {
                const party = several ? { name } : partyOf(account.holder_key, name)
                openWayIn(caseId, "person", { name, partyId: "party_id" in party ? party.party_id : null })
              }}
            >
              Everything {name} holds and received
            </Button>
          ))}
        </p>
      )}
      {canEdit && (
        <MatterChooser
          caseId={caseId}
          way="account"
          holders={
            several
              ? [
                  { key: account.holder_key, name: account.holders.join(" and ") || account.label, several: true, accounts: [account] },
                  ...account.holders.map((name) => ({ key: `name:${name}`, name, accounts: [] })),
                ]
              : [{ key: account.holder_key, name: account.holders[0], accounts: [account] }]
          }
          matters={matters}
          onStarted={onStarted}
        />
      )}
      <p className="text-xs text-muted-foreground">{limitation}</p>
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}
