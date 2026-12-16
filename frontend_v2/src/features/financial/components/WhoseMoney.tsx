import { useMemo, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { Disclosure } from "./Disclosure"
import { LedgerSourceDialog } from "./LedgerSourceDialog"
import { MatterBrief } from "./WhoseMoneyBrief"
import { useFinancialAccess } from "../hooks/use-financial-access"
import {
  dayText,
  filesResponse,
  mattersResponse,
  mattersUrl,
  minorText,
  parseMinor,
  partiesResponse,
  suggestionsResponse,
  type Matter,
  type MatterAuthority,
  type MatterSource,
  type MattersResponse,
  type Suggestion,
} from "../lib/matters"

/**
 * "Whose money" on People & businesses (fraud plan U1, U1B): the matter a person records (the brief, roles, account
 * kinds, authority with its documents) and Loupe's suggestions, which count only once a person confirms them. There
 * is no kind of case: the main checks run on every case and a fact from a document switches on the rest.
 */

export type WhoseMoneyAccount = { id: string; label: string }
type Party = { id: string; name: string }

// max-w-full: a picker sizes itself to its longest choice, which is wider than the section on a phone.
const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
const ROLE_ORDER = ["owner", "trusted", "beneficiary"] as const

function errorText(error: unknown) {
  if (error instanceof Error) return error.message
  return String(error)
}

function setBy(item: { set_by?: string; set_at?: string }) {
  if (!item.set_by) return null
  return (
    <span className="text-xs text-muted-foreground">
      set by {item.set_by}
      {item.set_at ? `, ${dayText(item.set_at)}` : ""}
    </span>
  )
}

function fileLink(caseId: string, fileId: string | null | undefined, page: number, children: ReactNode) {
  if (!fileId) return <span>{children}</span>
  return (
    <a
      className="text-primary underline underline-offset-2"
      href={`/cases/${encodeURIComponent(caseId)}/evidence/${encodeURIComponent(fileId)}/text?page=${page}`}
      target="_blank"
      rel="noopener noreferrer"
    >
      {children}
    </a>
  )
}

function sourceText(caseId: string, source: MatterSource | null | undefined, notInProduction: boolean) {
  if (notInProduction) return <span className="text-muted-foreground">Not in the production</span>
  if (!source) return null
  return fileLink(caseId, source.evidence_file_id, source.page, `${source.file}, page ${source.page}`)
}

/** A button that asks why before it acts. */
function WithReason({
  label,
  onSave,
  disabled,
  placeholder = "Why?",
}: {
  label: string
  onSave: (reason: string) => Promise<unknown>
  disabled?: boolean
  placeholder?: string
}) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  if (!open)
    return (
      <Button size="sm" variant="outline" disabled={disabled} onClick={() => setOpen(true)}>
        {label}
      </Button>
    )
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <input
        aria-label={`${label}: why`}
        className={field}
        placeholder={placeholder}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
      <Button
        size="sm"
        disabled={busy || !reason.trim()}
        onClick={async () => {
          setBusy(true)
          try {
            await onSave(reason.trim())
            setOpen(false)
            setReason("")
          } finally {
            setBusy(false)
          }
        }}
      >
        {label}
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
        Cancel
      </Button>
    </span>
  )
}

function authorityText(item: MatterAuthority, choices: MattersResponse["choices"]) {
  const money = (minor: number | null | undefined) => minorText(minor, item.currency)
  switch (item.kind) {
    case "dates":
      return [
        item.what,
        item.date_from ? `from ${dayText(item.date_from)}` : null,
        item.date_to ? `to ${dayText(item.date_to)}` : null,
      ]
        .filter(Boolean)
        .join(" ")
    case "allowed_pay":
      return `${money(item.amount_minor)} ${choices.cadences[item.cadence ?? ""] ?? ""}`.trim()
    case "allowed_gifts":
      return [
        item.amount_minor != null ? `up to ${money(item.amount_minor)}` : null,
        item.habit_before_date ? "of the kind the owner made before the date" : null,
      ]
        .filter(Boolean)
        .join(", ")
    case "approval_limit":
      return money(item.amount_minor)
    case "expected_receipts":
      return [
        `${money(item.amount_minor)} ${choices.cadences[item.cadence ?? ""] ?? ""}`.trim(),
        item.what ? `(${item.what})` : null,
        item.date_from ? `from ${dayText(item.date_from)}` : null,
        item.date_to ? `to ${dayText(item.date_to)}` : null,
      ]
        .filter(Boolean)
        .join(" ")
    case "life_event":
      return `${choices.life_events[item.event ?? ""] ?? item.event} on ${dayText(item.date_from)}`
  }
}

/** ``matterId``: the matter open in the Embezzlement review, so both show the same one. */
export function WhoseMoney({ caseId, matterId }: { caseId: string; matterId?: string }) {
  const { canEdit } = useFinancialAccess()
  const client = useQueryClient()
  const matters = useQuery({
    queryKey: ["financial-matters", caseId],
    queryFn: async () => mattersResponse.parse(await fetchAPI(mattersUrl(caseId))) as MattersResponse,
  })
  const suggestions = useQuery({
    queryKey: ["financial-matters", caseId, "suggestions"],
    queryFn: async () => suggestionsResponse.parse(await fetchAPI(mattersUrl(caseId, "/suggestions"))),
  })
  const [chosen, setChosen] = useState("")
  const [error, setError] = useState("")
  const list = matters.data?.matters ?? []
  const matter = list.find((m) => m.id === (chosen || matterId)) ?? list[0]

  const post = async (path: string, body: unknown) => {
    setError("")
    try {
      const result = await fetchAPI(mattersUrl(caseId, path), { method: "POST", body })
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
      return result
    } catch (e) {
      setError(errorText(e))
      throw e
    }
  }

  return (
    <section aria-labelledby="whose-money-title" className="space-y-4 rounded border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="whose-money-title" className="text-base font-semibold">
          Whose money
        </h2>
        {list.length > 1 && (
          <select
            aria-label="Matter"
            className={field}
            value={matter?.id ?? ""}
            onChange={(e) => setChosen(e.target.value)}
          >
            {list.map((m) => (
              <option key={m.id} value={m.id}>
                {m.title}
              </option>
            ))}
          </select>
        )}
      </div>
      <p className="text-sm text-muted-foreground">
        Start from your brief, or record whose money this was, who was trusted with it, who else benefited and which
        accounts are whose. Each entry keeps who set it and why. Loupe&apos;s suggestions count only once you confirm
        them.
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {matters.isError && <p className="text-sm text-destructive">The matters could not be read. {errorText(matters.error)}</p>}
      {matters.isLoading && <p className="text-sm text-muted-foreground">Reading the matters…</p>}
      {matters.data && !matter && (
        <StartMatter caseId={caseId} canEdit={canEdit} post={post} first />
      )}
      {matters.data && matter && (
        <MatterBody
          caseId={caseId}
          matter={matter}
          choices={matters.data.choices}
          accounts={matters.data.case_accounts}
          canEdit={canEdit}
          post={post}
        />
      )}
      {matters.data && matter && canEdit && (
        <StartMatter caseId={caseId} canEdit={canEdit} post={post} />
      )}
      <Suggestions
        caseId={caseId}
        data={suggestions.data}
        loading={suggestions.isLoading}
        failed={suggestions.isError ? errorText(suggestions.error) : ""}
        matter={matter}
        canEdit={canEdit}
        post={post}
      />
    </section>
  )
}

type Post = (path: string, body: unknown) => Promise<unknown>

function StartMatter({
  canEdit,
  post,
  first = false,
}: {
  caseId: string
  canEdit: boolean
  post: Post
  first?: boolean
}) {
  const [title, setTitle] = useState("")
  if (!canEdit) return first ? <p className="text-sm text-muted-foreground">No matter is recorded for this case yet.</p> : null
  const form = (
    <div className="flex flex-wrap items-end gap-2">
      <label className="grid gap-1 text-sm">
        Name (optional)
        <input className={field} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Matter 1" />
      </label>
      <Button
        size="sm"
        onClick={() =>
          post("", {
            ...(title.trim() ? { title: title.trim() } : {}),
            reason: "Started a matter",
          }).catch(() => undefined)
        }
      >
        Start a matter
      </Button>
    </div>
  )
  return first ? form : <Disclosure label="Start another matter in this case">{<div className="pt-2">{form}</div>}</Disclosure>
}

function MatterBody({
  caseId,
  matter,
  choices,
  accounts: accountList,
  canEdit,
  post,
}: {
  caseId: string
  matter: Matter
  choices: MattersResponse["choices"]
  accounts: MattersResponse["case_accounts"]
  canEdit: boolean
  post: Post
}) {
  const accounts = accountList.accounts
  const change = (body: Record<string, unknown>, reason: string) =>
    post(`/${matter.id}/changes`, { expected_revision: matter.revision, reason, ...body })
  const kinds = new Map(matter.accounts.map((a) => [a.account_id, a]))
  const every = matter.tests.tests.filter((t) => t.group === "every")
  const byFact = matter.tests.tests.filter((t) => t.group === "fact")
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">{matter.title}</span>
      </div>

      <MatterBrief caseId={caseId} matter={matter} canEdit={canEdit} post={post} />

      <div className="space-y-4" data-guide="embezzlement-whos-who">
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">People</h3>
          {matter.roles.length === 0 && <p className="text-sm text-muted-foreground">No one is recorded yet.</p>}
          <ul className="space-y-1 text-sm">
            {ROLE_ORDER.flatMap((role) =>
              matter.roles
                .filter((r) => r.role === role)
                .map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center gap-2">
                    <span className="w-40 shrink-0 text-muted-foreground">{choices.roles[r.role]}</span>
                    <span className="font-medium">{r.party.name}</span>
                    {r.label && <span>({r.label})</span>}
                    {(r.effective_from || r.effective_to) && (
                      <span>
                        {r.effective_from ? `from ${dayText(r.effective_from)}` : ""} {r.effective_to ? `to ${dayText(r.effective_to)}` : ""}
                      </span>
                    )}
                    {r.basis === "suggestion" && <span className="text-xs">from Loupe&apos;s suggestion, confirmed</span>}
                    {r.basis === "brief" && !r.from_earlier_brief && <span className="text-xs">from your brief, confirmed</span>}
                    {r.from_earlier_brief && (
                      <span className="text-xs font-medium text-status-warning" data-testid="role-earlier-brief">
                        from version {r.brief_version} of your brief, not the current one. It still counts in the checks; remove it if the brief no longer holds.
                      </span>
                    )}
                    {r.sources.map((s) => (
                      <span key={`${s.evidence_file_id}-${s.page}`} className="text-xs">
                        {sourceText(caseId, s, false)}
                      </span>
                    ))}
                    {setBy(r)}
                    {canEdit && <WithReason label="Remove" onSave={(reason) => change({ remove_role: r.id }, reason)} />}
                  </li>
                ))
            )}
          </ul>
          {canEdit && <AddRole caseId={caseId} choices={choices} onSave={(body, reason) => change({ add_role: body }, reason)} />}
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Accounts</h3>
          {accounts.length === 0 && <p className="text-sm text-muted-foreground">No accounts are saved in this case.</p>}
          <ul className="space-y-1 text-sm">
            {accounts.map((a) => (
              <AccountRow
                key={a.id}
                account={a}
                kind={kinds.get(a.id)}
                choices={choices}
                canEdit={canEdit}
                onSave={(kind, reason) => change({ account_kind: { account_id: a.id, kind } }, reason)}
              />
            ))}
          </ul>
          {accountList.shown < accountList.total && (
            <p className="text-xs text-muted-foreground">
              Showing the first {accountList.shown} of {accountList.total} accounts.
            </p>
          )}
          {matter.accounts.some((a) => a.kind === "pooled" || a.kind === "joint") && (
            <p className="text-xs text-muted-foreground">
              Money in an account that holds several people&apos;s money stays theirs until it leaves for the trusted
              person. Each holder&apos;s contribution decides a share; that is not a ruling on ownership.
            </p>
          )}
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Authority</h3>
          {matter.authority.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No authority is recorded. Enter dates, agreed pay, allowed gifts, an approval limit or an event in the
              owner&apos;s life from the document that sets it.
            </p>
          )}
          <ul className="space-y-1 text-sm">
            {matter.authority.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-2">
                <span className="w-40 shrink-0 text-muted-foreground">{choices.authority_kinds[item.kind]}</span>
                <span>{authorityText(item, choices)}</span>
                <span>({sourceText(caseId, item.source, item.not_in_production)})</span>
                {item.note && <span className="text-xs text-muted-foreground">{item.note}</span>}
                {setBy(item)}
                {canEdit && <WithReason label="Remove" onSave={(reason) => change({ remove_authority: item.id }, reason)} />}
              </li>
            ))}
          </ul>
          {canEdit && <AddAuthority caseId={caseId} choices={choices} onSave={(body, reason) => change({ add_authority: body }, reason)} />}
        </div>
      </div>

      {matter.connections.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Connections you confirmed</h3>
          <ul className="space-y-1 text-sm">
            {matter.connections.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-2">
                <span>{c.summary}</span>
                {setBy(c)}
                {canEdit && <WithReason label="Remove" onSave={(reason) => change({ remove_connection: c.id }, reason)} />}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2">
        <h3 className="text-sm font-semibold">Checks on every case</h3>
        <p className="text-xs text-muted-foreground">{matter.tests.note}</p>
        <ul className="grid gap-1 text-sm md:grid-cols-2">
          {every.map((t) => (
            <li key={`every-${t.key}`} className="rounded border px-2 py-1">
              <div>{t.label}</div>
              <div className={t.ready ? "text-xs text-status-success" : "text-xs text-muted-foreground"}>
                {t.ready ? "Has what it needs" : `Needs ${t.missing.join(", ")}`}
              </div>
            </li>
          ))}
        </ul>
        <h3 className="pt-2 text-sm font-semibold">Checks a fact switches on</h3>
        <ul className="grid gap-1 text-sm md:grid-cols-2">
          {byFact.map((t) => (
            <li key={`fact-${t.key}`} className="rounded border px-2 py-1" data-check={t.key} data-on={t.on ? "yes" : "no"}>
              <div>{t.label}</div>
              {t.on ? (
                <ul className="text-xs">
                  {t.facts.map((f, i) => (
                    <li key={`${t.key}-${i}`} className="text-status-success">
                      On: {f.text}
                      {f.source && <> ({sourceText(caseId, f.source, false)})</>}
                      {!f.source && f.account_id && <> (account kind you set)</>}
                    </li>
                  ))}
                  {t.missing.length > 0 && <li className="text-muted-foreground">Also needs {t.missing.join(", ")}</li>}
                </ul>
              ) : (
                <div className="text-xs text-muted-foreground">Off: {t.switched_by}, none in the documents</div>
              )}
            </li>
          ))}
        </ul>
      </div>

      <Disclosure label={`History (${matter.history.length})`}>
        <ol className="space-y-1 pt-2 text-sm">
          {[...matter.history].reverse().map((h) => (
            <li key={h.id}>
              {dayText(h.recorded_at)} · {h.actor} · {PART_LABEL[h.part] ?? h.part} · {h.reason}
            </li>
          ))}
        </ol>
      </Disclosure>
    </div>
  )
}

const PART_LABEL: Record<string, string> = {
  title: "Name",
  relationship: "Kind of case (no longer used)",
  brief: "Brief",
  brief_points: "Brief points",
  roles: "People",
  accounts: "Accounts",
  authority: "Authority",
  connections: "Connections",
}

function AccountRow({
  account,
  kind,
  choices,
  canEdit,
  onSave,
}: {
  account: WhoseMoneyAccount
  kind: Matter["accounts"][number] | undefined
  choices: MattersResponse["choices"]
  canEdit: boolean
  onSave: (kind: string | null, reason: string) => Promise<unknown>
}) {
  const [next, setNext] = useState<string | null>(null)
  return (
    <li className="flex flex-wrap items-center gap-2">
      <span className="min-w-0 break-words font-medium">{account.label}</span>
      {canEdit ? (
        <select
          aria-label={`Kind of account: ${account.label}`}
          className={field}
          value={next ?? kind?.kind ?? ""}
          onChange={(e) => setNext(e.target.value)}
        >
          <option value="">Not set</option>
          {Object.entries(choices.account_kinds).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      ) : (
        <span>{kind ? choices.account_kinds[kind.kind] : "Not set"}</span>
      )}
      {kind && next === null && setBy(kind)}
      {next !== null && next !== (kind?.kind ?? "") && (
        <WithReason label="Save" onSave={(reason) => onSave(next || null, reason).then(() => setNext(null))} />
      )}
    </li>
  )
}

function AddRole({
  caseId,
  choices,
  onSave,
}: {
  caseId: string
  choices: MattersResponse["choices"]
  onSave: (body: Record<string, unknown>, reason: string) => Promise<unknown>
}) {
  const [role, setRole] = useState("owner")
  const [name, setName] = useState("")
  const [label, setLabel] = useState("")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [reason, setReason] = useState("")
  // The case's people and businesses are read once a name is typed, not with the page.
  const partyList = useQuery({
    queryKey: ["financial-matters", caseId, "parties"],
    queryFn: async () => partiesResponse.parse(await fetchAPI(mattersUrl(caseId, "/parties"))),
    enabled: name.trim().length > 0,
    staleTime: 60_000,
  })
  const parties: Party[] = partyList.data?.parties ?? []
  const known = parties.find((p) => p.name.toLowerCase() === name.trim().toLowerCase())
  return (
    <Disclosure label="Add a person or business">
      <div className="flex flex-wrap items-end gap-2 pt-2 text-sm">
        <label className="grid gap-1">
          Role
          <select className={field} value={role} onChange={(e) => setRole(e.target.value)}>
            {Object.entries(choices.roles).map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          Name
          <input className={field} list="whose-money-parties" value={name} onChange={(e) => setName(e.target.value)} />
          <datalist id="whose-money-parties">
            {parties.map((p) => (
              <option key={p.id} value={p.name} />
            ))}
          </datalist>
        </label>
        <label className="grid gap-1">
          Described as (optional)
          <input className={field} placeholder="agent, bookkeeper, trustee" value={label} onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label className="grid gap-1">
          From (optional)
          <input type="date" className={field} value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="grid gap-1">
          To (optional)
          <input type="date" className={field} value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <label className="grid gap-1">
          Why
          <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <Button
          size="sm"
          disabled={!name.trim() || !reason.trim()}
          onClick={() =>
            onSave(
              {
                role,
                party: known ? { party_id: known.id } : { name: name.trim() },
                ...(label.trim() ? { label: label.trim() } : {}),
                ...(from ? { effective_from: from } : {}),
                ...(to ? { effective_to: to } : {}),
              },
              reason.trim()
            )
              .then(() => {
                setName("")
                setLabel("")
                setReason("")
              })
              .catch(() => undefined)
          }
        >
          Add
        </Button>
      </div>
    </Disclosure>
  )
}

function AddAuthority({
  caseId,
  choices,
  onSave,
}: {
  caseId: string
  choices: MattersResponse["choices"]
  onSave: (body: Record<string, unknown>, reason: string) => Promise<unknown>
}) {
  const [kind, setKind] = useState("dates")
  const [what, setWhat] = useState("")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [amount, setAmount] = useState("")
  const [currency, setCurrency] = useState("USD")
  const [cadence, setCadence] = useState("monthly")
  const [receiptCadence, setReceiptCadence] = useState("monthly")
  const [habit, setHabit] = useState(false)
  const [event, setEvent] = useState("moved_into_care")
  const [search, setSearch] = useState("")
  const [fileId, setFileId] = useState("")
  const [page, setPage] = useState("1")
  const [missing, setMissing] = useState(false)
  const [note, setNote] = useState("")
  const [reason, setReason] = useState("")
  const files = useQuery({
    queryKey: ["financial-matters", caseId, "files", search],
    queryFn: async () =>
      filesResponse.parse(
        await fetchAPI(`/api/financial/matters/files?${new URLSearchParams({ case_id: caseId, q: search })}`)
      ),
  })
  const minor = amount.trim() ? parseMinor(amount) : null
  const body = useMemo(() => {
    const out: Record<string, unknown> = { kind, ...(note.trim() ? { note: note.trim() } : {}) }
    if (missing) out.not_in_production = true
    else if (fileId) out.source = { evidence_file_id: fileId, page: Math.max(1, Number(page) || 1) }
    if (kind === "dates") Object.assign(out, from ? { date_from: from } : {}, to ? { date_to: to } : {}, what.trim() ? { what: what.trim() } : {})
    if (kind === "allowed_pay") Object.assign(out, { amount_minor: minor, currency, cadence })
    if (kind === "approval_limit") Object.assign(out, { amount_minor: minor, currency })
    if (kind === "expected_receipts")
      Object.assign(
        out,
        { amount_minor: minor, currency, cadence: receiptCadence },
        what.trim() ? { what: what.trim() } : {},
        from ? { date_from: from } : {},
        to ? { date_to: to } : {}
      )
    if (kind === "allowed_gifts") Object.assign(out, minor != null ? { amount_minor: minor, currency } : {}, { habit_before_date: habit })
    if (kind === "life_event") Object.assign(out, { event, date_from: from })
    return out
  }, [kind, note, missing, fileId, page, from, to, what, minor, currency, cadence, receiptCadence, habit, event])
  const needsAmount = kind === "allowed_pay" || kind === "approval_limit" || kind === "expected_receipts"
  const ready =
    reason.trim() &&
    (missing || fileId) &&
    (!needsAmount || minor != null) &&
    (kind !== "dates" || from || to) &&
    (kind !== "life_event" || from) &&
    (kind !== "allowed_gifts" || habit || minor != null)
  return (
    <Disclosure label="Add an authority item">
      <div className="grid gap-2 pt-2 text-sm">
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1">
            What
            <select className={field} value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.entries(choices.authority_kinds).map(([key, text]) => (
                <option key={key} value={key}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          {kind === "dates" && (
            <label className="grid gap-1">
              Which authority
              <input className={field} placeholder="power of attorney signed" value={what} onChange={(e) => setWhat(e.target.value)} />
            </label>
          )}
          {kind === "expected_receipts" && (
            <label className="grid gap-1">
              What comes in
              <input
                className={field}
                placeholder="dues, 140 members at 15.00"
                value={what}
                onChange={(e) => setWhat(e.target.value)}
                data-guide="embezzlement-expected-receipts"
              />
            </label>
          )}
          {kind === "life_event" && (
            <label className="grid gap-1">
              Event
              <select className={field} value={event} onChange={(e) => setEvent(e.target.value)}>
                {Object.entries(choices.life_events).map(([key, text]) => (
                  <option key={key} value={key}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(kind === "dates" || kind === "life_event" || kind === "expected_receipts") && (
            <label className="grid gap-1">
              {kind === "life_event" ? "Date" : kind === "expected_receipts" ? "From (optional)" : "From"}
              <input type="date" className={field} value={from} onChange={(e) => setFrom(e.target.value)} />
            </label>
          )}
          {(kind === "dates" || kind === "expected_receipts") && (
            <label className="grid gap-1">
              {kind === "expected_receipts" ? "To (optional)" : "To"}
              <input type="date" className={field} value={to} onChange={(e) => setTo(e.target.value)} />
            </label>
          )}
          {(needsAmount || kind === "allowed_gifts") && (
            <>
              <label className="grid gap-1">
                {kind === "allowed_gifts" ? "Cap (optional)" : "Amount"}
                <input className={field} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
              </label>
              <label className="grid gap-1">
                Currency
                <input className={`${field} w-20`} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} />
              </label>
            </>
          )}
          {kind === "allowed_pay" && (
            <label className="grid gap-1">
              How often
              <select className={field} value={cadence} onChange={(e) => setCadence(e.target.value)}>
                {Object.entries(choices.cadences).map(([key, text]) => (
                  <option key={key} value={key}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kind === "expected_receipts" && (
            <label className="grid gap-1">
              How often
              <select className={field} value={receiptCadence} onChange={(e) => setReceiptCadence(e.target.value)}>
                {["monthly", "quarterly", "yearly"].map((key) => (
                  <option key={key} value={key}>
                    {choices.cadences[key] ?? key}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kind === "allowed_gifts" && (
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={habit} onChange={(e) => setHabit(e.target.checked)} />
              Gifts of the kind the owner made before the date
            </label>
          )}
        </div>
        {amount.trim() && minor == null && <p className="text-xs text-destructive">Type the amount as digits, for example 400.00.</p>}
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1">
            Find the document
            <input className={field} placeholder="part of the file name" value={search} onChange={(e) => setSearch(e.target.value)} disabled={missing} />
          </label>
          <label className="grid gap-1">
            Document
            <select className={`${field} max-w-xs`} value={fileId} onChange={(e) => setFileId(e.target.value)} disabled={missing}>
              <option value="">Choose a file</option>
              {files.data?.files.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1">
            Page
            <input className={`${field} w-20`} inputMode="numeric" value={page} onChange={(e) => setPage(e.target.value.replace(/\D/g, ""))} disabled={missing} />
          </label>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={missing} onChange={(e) => setMissing(e.target.checked)} />
            Not in the production
          </label>
        </div>
        {files.data && files.data.total > files.data.shown && !missing && (
          <p className="text-xs text-muted-foreground">
            Showing {files.data.shown} of {files.data.total} files. Type part of the name to find the one you need.
          </p>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1">
            Note (optional)
            <input className={field} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <label className="grid gap-1">
            Why
            <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <Button
            size="sm"
            disabled={!ready}
            onClick={() =>
              onSave(body, reason.trim())
                .then(() => {
                  setReason("")
                  setNote("")
                  setAmount("")
                })
                .catch(() => undefined)
            }
          >
            Add
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          Every item names the page it comes from, or says the document is not in the production.
        </p>
      </div>
    </Disclosure>
  )
}

function Suggestions({
  caseId,
  data,
  loading,
  failed,
  matter,
  canEdit,
  post,
}: {
  caseId: string
  data: ReturnType<typeof suggestionsResponse.parse> | undefined
  loading: boolean
  failed: string
  matter: Matter | undefined
  canEdit: boolean
  post: Post
}) {
  const [rebuilding, setRebuilding] = useState(false)
  const open = data?.suggestions.filter((s) => s.status === "open") ?? []
  const decided = data?.suggestions.filter((s) => s.status !== "open") ?? []
  return (
    <div className="space-y-2 border-t pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Loupe&apos;s suggestions (not counted until you confirm)</h3>
        {canEdit && (
          <Button
            size="sm"
            variant="outline"
            disabled={rebuilding}
            onClick={() => {
              setRebuilding(true)
              post("/suggestions/rebuild", {})
                .catch(() => undefined)
                .finally(() => setRebuilding(false))
            }}
          >
            {rebuilding ? "Reading the statements…" : "Read the statements again"}
          </Button>
        )}
      </div>
      {loading && <p className="text-sm text-muted-foreground">Reading the statements for suggestions…</p>}
      {failed && <p className="text-sm text-destructive">The suggestions could not be read. {failed}</p>}
      {data && (
        <p className="text-xs text-muted-foreground">
          Read from {data.build.payments.toLocaleString("en-US")} payments
          {data.build.built_at ? ` on ${dayText(data.build.built_at)}` : ""}. {data.limitation}
          {data.build.note ? ` ${data.build.note}` : ""}
        </p>
      )}
      {data && open.length === 0 && <p className="text-sm text-muted-foreground">No open suggestions.</p>}
      <ul className="space-y-3">
        {open.map((s) => (
          <SuggestionCard key={s.id} caseId={caseId} suggestion={s} matter={matter} canEdit={canEdit} post={post} />
        ))}
      </ul>
      {decided.length > 0 && (
        <Disclosure label={`Confirmed, rejected or no longer found (${decided.length})`}>
          <ul className="space-y-3 pt-2">
            {decided.map((s) => (
              <SuggestionCard key={s.id} caseId={caseId} suggestion={s} matter={matter} canEdit={canEdit} post={post} />
            ))}
          </ul>
        </Disclosure>
      )}
    </div>
  )
}

const STATUS_TEXT: Record<string, string> = {
  confirmed: "Confirmed",
  rejected: "Rejected",
  gone: "No longer found in the statements",
}

function SuggestionCard({
  caseId,
  suggestion: s,
  matter,
  canEdit,
  post,
}: {
  caseId: string
  suggestion: Suggestion
  matter: Matter | undefined
  canEdit: boolean
  post: Post
}) {
  const [line, setLine] = useState<string | null>(null)
  const [choice, setChoice] = useState(s.evidence.proposal.role ?? "trusted")
  const [busy, setBusy] = useState(false)
  const act = (path: string, body: Record<string, unknown>) => {
    setBusy(true)
    return post(`/suggestions/${s.id}/${path}`, body)
      .catch(() => undefined)
      .finally(() => setBusy(false))
  }
  const totals = Object.entries(s.evidence.totals)
  return (
    <li className="space-y-2 rounded border p-3 text-sm">
      <div className="text-xs text-muted-foreground">Loupe&apos;s suggestion · {s.rule}</div>
      <div className="font-medium">{s.summary}</div>
      {s.status !== "open" && (
        <div className="text-xs">
          {STATUS_TEXT[s.status]}
          {s.resolved_by ? ` by ${s.resolved_by}` : ""}
          {s.resolved_at ? `, ${dayText(s.resolved_at)}` : ""}
          {s.resolution_reason ? `: ${s.resolution_reason}` : ""}
        </div>
      )}
      <ul className="list-disc space-y-0.5 pl-5">
        {s.evidence.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {s.evidence.pages.length > 0 && (
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {s.evidence.pages.map((p, i) => (
            <span key={`${p.source_document_id}-${i}`}>
              {fileLink(caseId, p.evidence_file_id, p.page, `Open the statement: ${p.account_label}${p.period ? `, ${p.period}` : ""}, page ${p.page}`)}
            </span>
          ))}
        </div>
      )}
      {s.evidence.line_count > 0 && (
        <Disclosure
          label={`Show the ${s.evidence.line_count} lines${totals.length ? ` (${totals.map(([c, v]) => minorText(v, c)).join(", ")})` : ""}`}
        >
          <div className="max-h-80 overflow-auto pt-2">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="pr-2">Date</th>
                  <th className="pr-2">Description</th>
                  <th className="pr-2 text-right">Amount</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {s.evidence.lines.map((l) => (
                  <tr key={l.id} className="border-t">
                    <td className="whitespace-nowrap pr-2">{dayText(l.date)}</td>
                    <td className="break-words pr-2">
                      {l.description}
                      <div className="text-muted-foreground">{l.account_label}</div>
                    </td>
                    <td className="whitespace-nowrap pr-2 text-right">{minorText(l.direction === "debit" ? -l.amount_minor : l.amount_minor, l.currency)}</td>
                    <td>
                      <Button size="sm" variant="ghost" onClick={() => setLine(l.id)}>
                        Open
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {(s.evidence.lines_shown ?? s.evidence.lines.length) < s.evidence.line_count && (
              <p className="pt-1 text-xs text-muted-foreground">
                Showing the first {s.evidence.lines_shown ?? s.evidence.lines.length} of {s.evidence.line_count} lines.
              </p>
            )}
          </div>
        </Disclosure>
      )}
      {canEdit && s.status === "open" && (
        <div className="flex flex-wrap items-center gap-2">
          {s.evidence.proposal.kind === "role" && (
            <select aria-label="Confirm as" className={field} value={choice} onChange={(e) => setChoice(e.target.value)}>
              <option value="trusted">Trusted with the money</option>
              <option value="beneficiary">Someone else who benefited</option>
            </select>
          )}
          <Button
            size="sm"
            disabled={busy || !matter}
            title={matter ? undefined : "Start a matter first"}
            onClick={() => act("confirm", { matter_id: matter?.id, ...(s.evidence.proposal.kind === "role" ? { choice } : {}) })}
          >
            Confirm
          </Button>
          <WithReason label="Reject" placeholder="Why? (optional words help)" onSave={(reason) => act("reject", { reason })} />
          {!matter && <span className="text-xs text-muted-foreground">Start a matter to confirm suggestions.</span>}
        </div>
      )}
      {canEdit && s.status === "rejected" && (
        <WithReason label="Reopen" onSave={(reason) => act("reopen", { reason })} />
      )}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </li>
  )
}
