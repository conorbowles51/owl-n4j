import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { mattersResponse, mattersUrl, type Matter, type MattersResponse } from "../../lib/matters"
import { firstName } from "../../lib/reaching"
import { partyOf, waysInUrl, type SuggestedKind } from "../../lib/ways-in"
import type { WayIn } from "../../stores/way-in"

const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
const SUGGESTS = "rounded border border-dashed border-violet-600 px-2 py-1"
const BUSINESS = /\b(LLC|INC|PLLC|LTD|LLP|LP|CORP|CO|COMPANY|BANK|TRUST|LAW|FUND|CLUB|CHURCH|UNION|ACCOUNT|SUPPLY|CONSULTING)\b/i

export type ChooserHolder = {
  key: string
  name: string
  /** More than one printed holder: no single role fits, so only the account's kind is asked. */
  several?: boolean
  accounts: { id: string; label: string; suggested?: SuggestedKind[] }[]
}

/** Loupe's suggestion for whose an account is: a fact read from its statements, or what the chosen role implies. */
function suggestion(holder: ChooserHolder, account: ChooserHolder["accounts"][number], role: string) {
  const read = account.suggested?.[0]
  if (read) return { kind: read.kind, why: read.reason }
  if (holder.several) return { kind: "joint", why: "its statements print more than one holder" }
  if (role === "owner") return { kind: "owner", why: `it is held in ${firstName(holder.name)}'s name` }
  if ((role === "trusted" || role === "beneficiary") && !BUSINESS.test(holder.name))
    return { kind: "trusted_own", why: `it is held in ${firstName(holder.name)}'s name alone` }
  return null
}

/** Open a matter, or add to one, from the people and accounts on the screen. Every role and account is the person's
 * own choice: a suggestion is shown beside the choice and never filled in. */
export function MatterChooser({ caseId, way, holders, matters, onStarted }: {
  caseId: string
  way: WayIn
  holders: ChooserHolder[]
  matters: Matter[]
  onStarted: (matter: Matter) => void
}) {
  const client = useQueryClient()
  const words = useQuery({
    queryKey: ["financial-matters", caseId],
    queryFn: async () => mattersResponse.parse(await fetchAPI(mattersUrl(caseId))) as MattersResponse,
  }).data?.choices
  const [roles, setRoles] = useState<Record<string, string>>({})
  const [kinds, setKinds] = useState<Record<string, string>>({})
  const [target, setTarget] = useState("")
  const [title, setTitle] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const into = matters.find((m) => m.id === target)
  const chosenRoles = holders.filter((h) => roles[h.key])
  const chosenKinds = Object.entries(kinds).filter(([, kind]) => kind)
  const nothing = chosenRoles.length === 0 && chosenKinds.length === 0

  const save = async () => {
    setBusy(true)
    setError("")
    try {
      const matter = (await fetchAPI(waysInUrl(caseId, "start"), {
        method: "POST",
        body: {
          way,
          ...(into ? { matter_id: into.id, expected_revision: into.revision } : title.trim() ? { title: title.trim() } : {}),
          roles: chosenRoles.map((h) => ({ role: roles[h.key], party: partyOf(h.key, h.name) })),
          accounts: chosenKinds.map(([account_id, kind]) => ({ account_id, kind })),
        },
      })) as Matter
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
      onStarted(matter)
    } catch (e) {
      setError(e instanceof Error ? e.message : "The matter could not be started. Nothing was saved.")
    } finally {
      setBusy(false)
    }
  }

  if (!words) return null
  return (
    <section aria-label="Start a matter" className="space-y-3 rounded border bg-card p-3" data-tour="way-in-start">
      <div>
        <h4 className="text-sm font-semibold">Start a matter from here</h4>
        <p className="text-xs text-muted-foreground">
          Say what you know and leave the rest. Every check still runs on the whole case, and you can write a brief later.
        </p>
      </div>
      <ul className="space-y-3">
        {holders.map((h) => (
          <li key={h.key} className="min-w-0 space-y-2 border-t pt-2 first:border-t-0 first:pt-0">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="min-w-0 break-words font-medium">{h.name}</span>
              {!h.several && (
                <select
                  aria-label={`Role of ${h.name}`}
                  data-tour="way-in-role"
                  className={field}
                  value={roles[h.key] ?? ""}
                  onChange={(e) => setRoles({ ...roles, [h.key]: e.target.value })}
                >
                  <option value="">Role not said</option>
                  {["owner", "trusted", "beneficiary"].map((r) => (
                    <option key={r} value={r}>
                      {words.roles[r]}
                    </option>
                  ))}
                </select>
              )}
            </div>
            {h.accounts.map((a) => {
              const s = suggestion(h, a, roles[h.key] ?? "")
              return (
                <div key={a.id} className="flex flex-wrap items-center gap-2 pl-3 text-sm">
                  <span className="min-w-0 break-words">{a.label}</span>
                  <select
                    aria-label={`Whose account is ${a.label}`}
                    className={field}
                    value={kinds[a.id] ?? ""}
                    onChange={(e) => setKinds({ ...kinds, [a.id]: e.target.value })}
                  >
                    <option value="">Not said</option>
                    {Object.entries(words.account_kinds).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                  {s && kinds[a.id] !== s.kind && (
                    <span className={`text-xs ${SUGGESTS}`}>
                      Loupe suggests &ldquo;{words.account_kinds[s.kind] ?? s.kind}&rdquo;: {s.why}{" "}
                      <button type="button" className="font-medium underline" onClick={() => setKinds({ ...kinds, [a.id]: s.kind })}>
                        Use this
                      </button>
                    </span>
                  )}
                </div>
              )
            })}
          </li>
        ))}
      </ul>
      <TargetFields matters={matters} target={target} onTarget={setTarget} title={title} onTitle={setTitle} />
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      <Button size="sm" disabled={busy || nothing} onClick={() => void save()} data-tour="way-in-save">
        {busy ? "Saving…" : into ? `Add to ${into.title}` : "Start the matter"}
      </Button>
      {nothing && <p className="text-xs text-muted-foreground">Choose at least one role, or say whose one account is.</p>}
    </section>
  )
}

/** A new matter with an optional name, or one already in the case. */
export function TargetFields({ matters, target, onTarget, title, onTitle }: {
  matters: Matter[]
  target: string
  onTarget: (id: string) => void
  title: string
  onTitle: (title: string) => void
}) {
  return (
    <div className="flex flex-wrap items-end gap-2 text-sm">
      {matters.length > 0 && (
        <label className="grid min-w-0 gap-1">
          Where it goes
          <select className={field} value={target} onChange={(e) => onTarget(e.target.value)}>
            <option value="">A new matter</option>
            {matters.map((m) => (
              <option key={m.id} value={m.id}>
                Add to {m.title}
              </option>
            ))}
          </select>
        </label>
      )}
      {!target && (
        <label className="grid min-w-0 gap-1">
          Name (optional)
          <input className={field} value={title} maxLength={200} placeholder={`Matter ${matters.length + 1}`} onChange={(e) => onTitle(e.target.value)} />
        </label>
      )}
    </div>
  )
}
