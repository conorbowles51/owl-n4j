import { useMemo, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText, filesResponse, mattersUrl, minorText, parseMinor, type Matter } from "../../lib/matters"
import { useOwed, type OwedAccount, type OwedLead, type OwedLine, type OwedSuggestion } from "../../lib/owed"

// One meaning per colour: red, ask about it; green, explained with its document; grey, not counted, with the reason;
// dashed violet, Loupe suggests.
const ASK = "border-l-4 border-l-red-600"
const EXPLAINED = "border-l-4 border-l-emerald-600"
const NOT_COUNTED = "border-l-4 border-l-zinc-400 bg-zinc-50 dark:bg-zinc-900/40"
const SUGGESTS = "border border-dashed border-violet-600"
const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"

const money = (v: number | string | null | undefined) => minorText(v == null ? null : Number(v))

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

function LineButton({ line, onOpen }: { line: OwedLine; onOpen: (id: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onOpen(line.id)}
      className="w-full rounded px-1 text-left hover:bg-muted focus-visible:outline focus-visible:outline-2"
      title="Open this line on its statement"
    >
      <span className="tabular-nums">{dayText(line.date)}</span> ·{" "}
      <span className="tabular-nums">{line.direction === "debit" ? "out " : "in "}{money(line.amount_minor)}</span> ·{" "}
      <span className="break-words">{line.description}</span>
      {line.proof_class === "p3" && <span className="text-muted-foreground"> · read with too little support to add</span>}
    </button>
  )
}

function Lines({ lines, onOpen }: { lines: OwedLine[]; onOpen: (id: string) => void }) {
  return (
    <ul className="max-h-80 space-y-0.5 overflow-auto text-xs">
      {lines.map((l) => (
        <li key={l.id}>
          <LineButton line={l} onOpen={onOpen} />
        </li>
      ))}
    </ul>
  )
}

function Openable({ summary, children, tone = "", tour }: { summary: ReactNode; children: ReactNode; tone?: string; tour?: string }) {
  return (
    <details className={`rounded border p-2 text-sm ${tone}`} data-tour={tour}>
      <summary className="cursor-pointer">{summary}</summary>
      <div className="pt-2">{children}</div>
    </details>
  )
}

function LeadCard({ lead, onOpen }: { lead: OwedLead; onOpen: (id: string) => void }) {
  return (
    <Openable
      tone={ASK}
      tour={`owed-lead-${lead.kind}`}
      summary={
        <>
          <span className="font-medium">{lead.title}</span> · <span className="tabular-nums">{money(lead.figure.total_minor)}</span> in{" "}
          {lead.figure.count} {lead.figure.count === 1 ? "line" : "lines"}
        </>
      }
    >
      <p className="text-xs">{lead.reason}</p>
      <Lines lines={lead.lines} onOpen={onOpen} />
      <p className="pt-1 text-xs text-muted-foreground">{lead.limitation}</p>
    </Openable>
  )
}

/** Every line of the account in one month, from the lists the view returns (each line is in exactly one list). */
function monthLines(account: OwedAccount, month: string): OwedLine[] {
  const all = [
    ...Object.values(account.lines).flat(),
    ...account.interest.pairs.flatMap((p) => [p.credit, p.debit]),
    ...(account.contribution?.left_lines ?? []),
  ]
  const seen = new Set<string>()
  return all
    .filter((l) => l.date.startsWith(month) && !seen.has(l.id) && seen.add(l.id))
    .sort((a, b) => (a.date + a.id).localeCompare(b.date + b.id))
}

function MonthTable({ account, onOpen }: { account: OwedAccount; onOpen: (id: string) => void }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <div className="overflow-x-auto" data-tour="owed-month-ends">
      <table className="w-full text-xs">
        <caption className="pb-1 text-left text-muted-foreground">
          Month ends. Choose a month to open every line in it on its statement.
        </caption>
        <thead>
          <tr className="text-left">
            <th className="pr-2 font-medium">Month end</th>
            <th className="pr-2 text-right font-medium">Owed to owners</th>
            <th className="pr-2 text-right font-medium">Bank balance</th>
            <th className="pr-2 text-right font-medium">Short</th>
          </tr>
        </thead>
        <tbody>
          {account.month_ends.map((m) => (
            <tr key={m.month} className="border-t align-top">
              <td className="pr-2">
                <button type="button" className="underline" onClick={() => setOpen(open === m.month ? null : m.month)}>
                  {dayText(m.date)}
                </button>
                {open === m.month && <Lines lines={monthLines(account, m.month)} onOpen={onOpen} />}
              </td>
              <td className="pr-2 text-right tabular-nums">{money(m.owed_minor)}</td>
              <td className="pr-2 text-right tabular-nums">{money(m.bank_minor)}</td>
              <td className={`pr-2 text-right tabular-nums ${m.short_minor > 0 ? "font-medium text-red-700 dark:text-red-300" : ""}`}>
                {money(m.short_minor)}
                {m.notes.map((n) => (
                  <div key={n} className="font-normal text-muted-foreground">
                    {n}
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

type Post = (body: Record<string, unknown>, reason: string) => Promise<void>

export function SourcePicker({
  caseId,
  value,
  onChange,
  missingText = "Not in the production (listed, not counted)",
  example = "settlement statement",
}: {
  caseId: string
  missingText?: string
  example?: string
  value: { fileId: string; page: string; missing: boolean }
  onChange: (v: { fileId: string; page: string; missing: boolean }) => void
}) {
  const [search, setSearch] = useState("")
  const files = useQuery({
    queryKey: ["financial-matters", caseId, "files", search],
    queryFn: async () => filesResponse.parse(await fetchAPI(`/api/financial/matters/files?${new URLSearchParams({ case_id: caseId, q: search })}`)),
  })
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="grid gap-1">
        Find the document
        <input className={field} value={search} onChange={(e) => setSearch(e.target.value)} placeholder={example} />
      </label>
      <label className="grid gap-1">
        Document
        <select className={field} value={value.fileId} disabled={value.missing} onChange={(e) => onChange({ ...value, fileId: e.target.value })}>
          <option value="">Choose…</option>
          {(files.data?.files ?? []).map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1">
        Page
        <input className={`${field} w-16`} inputMode="numeric" value={value.page} onChange={(e) => onChange({ ...value, page: e.target.value })} />
      </label>
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.checked })} />
        {missingText}
      </label>
      {files.data && files.data.total > files.data.shown && (
        <span className="text-xs text-muted-foreground">
          {files.data.shown} of {files.data.total} files shown; type more of the name.
        </span>
      )}
    </div>
  )
}

function sourceBody(v: { fileId: string; page: string; missing: boolean }) {
  if (v.missing) return { not_in_production: true }
  return v.fileId ? { source: { evidence_file_id: v.fileId, page: Math.max(1, Number(v.page) || 1) } } : {}
}

function AddOwner({ account, post }: { account: OwedAccount; post: Post }) {
  const [name, setName] = useState("")
  const [reference, setReference] = useState("")
  const [reason, setReason] = useState("")
  return (
    <form
      className="flex flex-wrap items-end gap-2 text-sm"
      data-tour="owed-add-owner"
      onSubmit={async (e) => {
        e.preventDefault()
        await post({ add_owed: { kind: "owner", account_id: account.account_id, name, ...(reference.trim() ? { reference } : {}) } }, reason)
        setName("")
        setReference("")
      }}
    >
      <label className="grid gap-1">
        {account.kind === "joint" ? "Holder" : "Owner (client, matter, member)"}
        <input className={field} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="grid gap-1">
        Words printed on their lines (optional)
        <input className={field} value={reference} onChange={(e) => setReference(e.target.value)} placeholder="CLM 22-8841" />
      </label>
      <label className="grid gap-1">
        Why
        <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Client ledger, page 1" />
      </label>
      <button type="submit" className="rounded border px-2 py-1" disabled={!name.trim() || !reason.trim()}>
        Add
      </button>
    </form>
  )
}

function AddAmount({ caseId, account, post }: { caseId: string; account: OwedAccount; post: Post }) {
  const [owner, setOwner] = useState("")
  const [kind, setKind] = useState<"opening" | "fee" | "costs" | "other">("fee")
  const [amount, setAmount] = useState("")
  const [day, setDay] = useState("")
  const [line, setLine] = useState("")
  const [src, setSrc] = useState({ fileId: "", page: "1", missing: false })
  const [reason, setReason] = useState("")
  const minor = amount.trim() ? parseMinor(amount) : null
  const outLines = [...account.lines.to_trusted, ...account.lines.unattributed_out]
  const ready = owner && minor != null && minor > 0 && day && (src.missing || src.fileId) && reason.trim()
  return (
    <form
      className="grid gap-2 text-sm"
      data-tour="owed-add-amount"
      onSubmit={async (e) => {
        e.preventDefault()
        const base = { account_id: account.account_id, owner_id: owner, amount_minor: minor, currency: account.currency ?? "USD", date: day, ...sourceBody(src) }
        const body = kind === "opening" ? { kind: "opening", ...base } : { kind: "entitlement", what: kind, ...base, ...(line ? { transaction_id: line } : {}) }
        await post({ add_owed: body }, reason)
        setAmount("")
        setLine("")
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1">
          Owner
          <select className={field} value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">Choose…</option>
            {account.owners.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          What
          <select className={field} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="opening">Already held for them on a date</option>
            <option value="fee">Fee earned</option>
            <option value="costs">Costs repaid</option>
            <option value="other">Other amount due to the trusted person</option>
          </select>
        </label>
        <label className="grid gap-1">
          Amount
          <input className={`${field} w-28`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label className="grid gap-1">
          Date
          <input type="date" className={field} value={day} onChange={(e) => setDay(e.target.value)} />
        </label>
        {kind !== "opening" && (
          <label className="grid gap-1">
            The payment that took it (optional)
            <select className={field} value={line} onChange={(e) => setLine(e.target.value)}>
              <option value="">None</option>
              {outLines.map((l) => (
                <option key={l.id} value={l.id}>
                  {dayText(l.date)} · {money(l.amount_minor)} · {l.description.slice(0, 40)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <SourcePicker caseId={caseId} value={src} onChange={setSrc} />
      <div className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1">
          Why
          <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <button type="submit" className="rounded border px-2 py-1" disabled={!ready}>
          Add
        </button>
      </div>
    </form>
  )
}

function AttributeLine({ account, post }: { account: OwedAccount; post: Post }) {
  const lines = [...account.lines.unattributed_in, ...account.lines.unattributed_out, ...account.lines.to_trusted]
  const [line, setLine] = useState("")
  const [owner, setOwner] = useState("")
  const [reason, setReason] = useState("")
  const chosen = lines.find((l) => l.id === line)
  return (
    <form
      className="flex flex-wrap items-end gap-2 text-sm"
      data-tour="owed-attribute-line"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!chosen) return
        await post({ add_owed: { kind: "line", account_id: account.account_id, owner_id: owner, transaction_id: line, role: chosen.direction === "credit" ? "received" : "paid" } }, reason)
        setLine("")
      }}
    >
      <label className="grid gap-1">
        Statement line
        <select className={field} value={line} onChange={(e) => setLine(e.target.value)}>
          <option value="">Choose…</option>
          {lines.map((l) => (
            <option key={l.id} value={l.id}>
              {dayText(l.date)} · {l.direction === "credit" ? "in" : "out"} {money(l.amount_minor)} · {l.description.slice(0, 40)}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1">
        {chosen?.direction === "debit" ? "Paid to or for" : "Received for"}
        <select className={field} value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">Choose…</option>
          {account.owners.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1">
        Why
        <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Settlement statement, page 3" />
      </label>
      <button type="submit" className="rounded border px-2 py-1" disabled={!chosen || !owner || !reason.trim()}>
        Attribute
      </button>
    </form>
  )
}

function suggestionBody(account: OwedAccount, s: OwedSuggestion) {
  return s.kind === "link_entitlement"
    ? { link_owed: [s.entitlement_id, s.line.id] }
    : { add_owed: { kind: "line", account_id: account.account_id, owner_id: s.owner_id, transaction_id: s.line.id, role: s.role, suggestion_id: s.id } }
}

function Suggestions({ account, post, canEdit, onOpen }: { account: OwedAccount; post: Post; canEdit: boolean; onOpen: (id: string) => void }) {
  const lineOnes = account.suggestions.filter((s) => s.kind === "line")
  if (!account.suggestions.length) return null
  return (
    <div className={`space-y-1 rounded p-2 text-sm ${SUGGESTS}`} data-tour="owed-suggestions">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium">
          Loupe suggests whose {account.suggestions.length === 1 ? "line this is" : `these ${account.suggestions.length} lines are`}. Nothing counts until you confirm it.
        </p>
        {canEdit && lineOnes.length > 1 && (
          <button
            type="button"
            className="rounded border px-2 py-1 text-xs"
            data-tour="owed-confirm-all"
            onClick={() =>
              post(
                { add_owed_many: lineOnes.map((s) => (suggestionBody(account, s) as { add_owed: unknown }).add_owed) },
                `Confirmed ${lineOnes.length} of Loupe's suggestions: each line prints its owner's name or reference`
              )
            }
          >
            Confirm all {lineOnes.length} line suggestions
          </button>
        )}
      </div>
      <ul className="space-y-1 text-xs">
        {account.suggestions.map((s) => (
          <li key={s.id} className="rounded border p-1">
            <LineButton line={s.line} onOpen={onOpen} />
            <div className="flex flex-wrap items-center gap-2 pl-1">
              <span>
                {s.kind === "link_entitlement" ? `The fee or cost you entered for ${s.owner_name}` : `${s.role === "received" ? "Received for" : "Paid to or for"} ${s.owner_name}`}:{" "}
                {s.reason}.
              </span>
              {canEdit && (
                <button type="button" className="rounded border px-1.5" onClick={() => post(suggestionBody(account, s), `Confirmed Loupe's suggestion: ${s.reason}`)}>
                  Confirm
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function OwnersTable({ account, post, canEdit }: { account: OwedAccount; post: Post; canEdit: boolean }) {
  const remove = (id: string, what: string) => post({ remove_owed: id }, `Removed ${what}`)
  const entries = [...account.entries.openings, ...account.entries.entitlements]
  return (
    <div className="overflow-x-auto" data-tour="owed-owners">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left">
            <th className="pr-2 font-medium">{account.kind === "joint" ? "Holder" : "Owner"}</th>
            <th className="pr-2 text-right font-medium">{account.kind === "joint" ? "Put in" : "Held or received"}</th>
            <th className="pr-2 text-right font-medium">Fees and costs</th>
            <th className="pr-2 text-right font-medium">Paid to them</th>
            <th className="pr-2 text-right font-medium">
              {account.kind === "joint" ? "Net contribution" : "Owed"} on {dayText(account.last?.date)}
            </th>
          </tr>
        </thead>
        <tbody>
          {account.owners.map((o) => (
            <tr key={o.id} className="border-t align-top">
              <td className="pr-2">
                {o.name}
                {o.reference && <span className="text-muted-foreground"> · {o.reference}</span>}
                {o.below_zero && <div className="text-red-700 dark:text-red-300">below zero from {dayText(o.below_zero.date)}</div>}
                {canEdit && (
                  <details className="text-muted-foreground">
                    <summary className="cursor-pointer">Entries</summary>
                    <ul>
                      {entries
                        .filter((e) => e.owner_id === o.id)
                        .map((e) => (
                          <li key={e.id}>
                            {e.kind === "opening" ? "Held" : e.what === "costs" ? "Costs" : e.what === "fee" ? "Fee" : "Other"} {money(e.amount_minor)} on {dayText(e.date)}
                            {e.source ? ` · ${e.source.file}, page ${e.source.page}` : " · not in the production, not counted"}{" "}
                            <button type="button" className="underline" onClick={() => remove(e.id, `an amount of ${o.name}`)}>
                              Remove
                            </button>
                          </li>
                        ))}
                      {[...account.lines.received, ...account.lines.paid]
                        .filter((l) => l.owner_id === o.id)
                        .map((l) => (
                          <li key={l.id}>
                            {l.direction === "credit" ? "Received" : "Paid"} {money(l.amount_minor)} on {dayText(l.date)}{" "}
                            <button type="button" className="underline" onClick={() => remove(l.entry_id ?? "", `a line of ${o.name}`)}>
                              Remove
                            </button>
                          </li>
                        ))}
                      {!o.lines.length && !entries.some((e) => e.owner_id === o.id) && (
                        <li>
                          <button type="button" className="underline" onClick={() => remove(o.id, o.name)}>
                            Remove {o.name}
                          </button>
                        </li>
                      )}
                    </ul>
                  </details>
                )}
              </td>
              <td className="pr-2 text-right tabular-nums">{money(o.held_minor)}</td>
              <td className="pr-2 text-right tabular-nums">{money(o.fees_minor)}</td>
              <td className="pr-2 text-right tabular-nums">{money(o.paid_minor)}</td>
              <td className={`pr-2 text-right tabular-nums ${o.owed_minor < 0 ? "text-red-700 dark:text-red-300" : ""}`}>{money(o.owed_minor)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Contribution({ account, onOpen, hasLead }: { account: OwedAccount; onOpen: (id: string) => void; hasLead: boolean }) {
  const c = account.contribution
  if (!c) return null
  return (
    <div className="space-y-2" data-tour="owed-contribution">
      <h5 className="text-sm font-medium">What each holder put in</h5>
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left">
            <th className="pr-2 font-medium">Holder</th>
            <th className="pr-2 text-right font-medium">Put in</th>
            <th className="pr-2 text-right font-medium">Paid out to them</th>
            <th className="pr-2 text-right font-medium">Share of what was put in</th>
          </tr>
        </thead>
        <tbody>
          {c.holders.map((h) => (
            <tr key={h.id} className="border-t">
              <td className="pr-2">{h.name}</td>
              <td className="pr-2 text-right tabular-nums">{money(h.put_in_minor)}</td>
              <td className="pr-2 text-right tabular-nums">{money(h.paid_to_minor)}</td>
              <td className="pr-2 text-right tabular-nums">{h.share_basis_points == null ? "none attributed yet" : `${(h.share_basis_points / 100).toFixed(2)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-muted-foreground">{c.words}</p>
      {c.left_for_trusted.count > 0 && !hasLead && (
        <Openable tone={ASK} tour="owed-left-for-trusted" summary={<>Left this account for {c.trusted}: <span className="tabular-nums">{money(c.left_for_trusted.total_minor)}</span> in {c.left_for_trusted.count} lines</>}>
          <Lines lines={c.left_lines} onOpen={onOpen} />
        </Openable>
      )}
    </div>
  )
}

function AccountCard({ caseId, account, leads, canEdit, post, onOpen }: { caseId: string; account: OwedAccount; leads: OwedLead[]; canEdit: boolean; post: Post; onOpen: (id: string) => void }) {
  const f = account.figures
  return (
    <section className="space-y-3 rounded border bg-card p-3" data-tour="owed-account" aria-label={account.label}>
      <h4 className="text-sm font-semibold">
        {account.label} ·{" "}
        {account.kind === "pooled"
          ? "what is owed to its owners (from the amounts you entered) against the bank balance"
          : "held in several names: what each holder put in, and what left it"}
      </h4>
      {account.status === "no_owners" && (
        <p className={`rounded p-2 text-sm ${NOT_COUNTED}`}>
          No {account.kind === "joint" ? "holder" : "owner"} is entered yet. Add each {account.kind === "joint" ? "holder" : "client, matter or member"} whose money the
          account holds, from a settlement statement, client ledger or other document. Until then the account&apos;s lines are listed, and nothing is owed to anyone.
        </p>
      )}
      {account.status === "incomplete" && (
        <p className={`rounded p-2 text-sm ${NOT_COUNTED}`}>
          The figures are incomplete: {f.unattributed_in.count} {f.unattributed_in.count === 1 ? "deposit" : "deposits"} of {money(f.unattributed_in.total_minor)} are
          attributed to no one{account.stale.length ? `, and ${account.stale.length} attributed lines are no longer in the ledger` : ""}. Attribute each to see the full
          picture.
        </p>
      )}
      {account.opening.minor == null && (
        <p className={`rounded p-2 text-xs ${NOT_COUNTED}`}>No printed opening balance was read, so the bank balance starts from 0.00.</p>
      )}
      {account.kind === "pooled" && account.last && (
        <p className="text-sm">
          On {dayText(account.last.date)}: owed to owners <span className="tabular-nums">{money(account.last.owed_minor)}</span>, bank balance{" "}
          <span className="tabular-nums">{money(account.last.bank_minor)}</span>,{" "}
          <span className={account.last.short_minor > 0 ? "font-medium text-red-700 dark:text-red-300" : ""}>
            short <span className="tabular-nums">{money(account.last.short_minor)}</span>
          </span>
          {account.worst && account.worst.short_minor > account.last.short_minor && (
            <span className="text-muted-foreground"> (largest {money(account.worst.short_minor)} on {dayText(account.worst.date)})</span>
          )}
          .
        </p>
      )}
      {account.kind === "pooled" && account.month_ends.length > 0 && account.status !== "no_owners" && <MonthTable account={account} onOpen={onOpen} />}
      {leads.map((l) => (
        <LeadCard key={l.id} lead={l} onOpen={onOpen} />
      ))}
      {account.changed_since_decision.length > 0 && (
        <p className={`rounded p-2 text-xs ${ASK}`}>
          {account.changed_since_decision.length} attributed {account.changed_since_decision.length === 1 ? "line was" : "lines were"} corrected since your decision; the
          corrected value is used.
        </p>
      )}
      {account.owners.length > 0 && <OwnersTable account={account} post={post} canEdit={canEdit} />}
      <Contribution account={account} onOpen={onOpen} hasLead={leads.some((l) => l.kind === "joint_beyond_contribution")} />
      {f.to_trusted_entitled.count > 0 && (
        <Openable tone={EXPLAINED} tour="owed-fees" summary={<>Fees and costs taken, each with its document: <span className="tabular-nums">{money(f.to_trusted_entitled.total_minor)}</span> in {f.to_trusted_entitled.count} lines</>}>
          <Lines lines={account.lines.to_trusted_entitled} onOpen={onOpen} />
        </Openable>
      )}
      {account.interest.count > 0 && (
        <Openable tone={NOT_COUNTED} tour="owed-interest" summary={<>Not counted: {account.interest.count} interest {account.interest.count === 1 ? "pair" : "pairs"} credited and paid on</>}>
          <p className="pb-1 text-xs">{account.interest.rule}</p>
          <Lines lines={account.interest.pairs.flatMap((p) => [p.credit, p.debit])} onOpen={onOpen} />
        </Openable>
      )}
      {f.trusted_in.count > 0 && (
        <Openable tone={NOT_COUNTED} tour="owed-trusted-money" summary={<>Not counted for any owner: the trusted person&apos;s own money paid in, <span className="tabular-nums">{money(f.trusted_in.total_minor)}</span></>}>
          <p className="pb-1 text-xs">It raises the bank balance, so it reduces the shortfall, and it is money of the trusted person in an account that holds other people&apos;s money.</p>
          <Lines lines={account.lines.trusted_in} onOpen={onOpen} />
        </Openable>
      )}
      {f.unattributed_in.count > 0 && (
        <Openable tone={NOT_COUNTED} summary={<>Not counted until attributed: {f.unattributed_in.count} deposits, <span className="tabular-nums">{money(f.unattributed_in.total_minor)}</span></>}>
          <Lines lines={account.lines.unattributed_in} onOpen={onOpen} />
        </Openable>
      )}
      {account.not_counted.length > 0 && (
        <p className={`rounded p-2 text-xs ${NOT_COUNTED}`}>
          {account.not_counted.length} {account.not_counted.length === 1 ? "amount is" : "amounts are"} listed and not counted: no document is cited.
        </p>
      )}
      {account.mismatches.map((m) => (
        <p key={m.date} className={`rounded p-2 text-xs ${ASK}`}>
          On {dayText(m.date)} the statement prints a closing balance of {money(m.printed_minor)}, and its lines add up to {money(m.from_lines_minor)}. The figures above are
          off by the difference until the lines are corrected.
        </p>
      ))}
      <Suggestions account={account} post={post} canEdit={canEdit} onOpen={onOpen} />
      {canEdit && (
        <details className="rounded border p-2 text-sm" data-tour="owed-enter">
          <summary className="cursor-pointer font-medium">Enter what is owed, from the documents</summary>
          <div className="space-y-3 pt-2">
            <AddOwner account={account} post={post} />
            {account.owners.length > 0 && <AddAmount caseId={caseId} account={account} post={post} />}
            {account.owners.length > 0 && <AttributeLine account={account} post={post} />}
          </div>
        </details>
      )}
    </section>
  )
}

/** Owed against held, one card per account a person marked as holding several people's money or held in several
 * names. Every check reads the whole account whatever the brief says. */
export function OwedSection({ caseId, matter, canEdit }: { caseId: string; matter: Matter; canEdit: boolean }) {
  const marked = (matter.accounts ?? []).some((a) => a.kind === "pooled" || a.kind === "joint")
  const owed = useOwed(caseId, matter, marked)
  const client = useQueryClient()
  const [line, setLine] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const byAccount = useMemo(() => {
    const out: Record<string, OwedLead[]> = {}
    for (const l of owed.data?.leads ?? []) (out[l.account_id] ??= []).push(l)
    return out
  }, [owed.data])
  if (!marked) return null
  const post: Post = async (body, reason) => {
    setError(null)
    try {
      await fetchAPI(mattersUrl(caseId, `/${matter.id}/changes`), { method: "POST", body: { expected_revision: matter.revision, reason, ...body } })
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
    } catch (e) {
      setError(errorText(e))
    }
  }
  return (
    <div className="space-y-3" data-guide="embezzlement-owed" data-tour="owed-section">
      <h4 className="text-base font-semibold">Accounts holding several people&apos;s money</h4>
      {owed.isLoading && <p className="text-sm text-muted-foreground">Working out what is owed to each owner…</p>}
      {owed.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {errorText(owed.error)}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      {owed.data?.paid_for_words && <p className="text-xs text-muted-foreground">{owed.data.paid_for_words}</p>}
      {owed.data?.accounts.map((a) => (
        <AccountCard key={a.account_id} caseId={caseId} account={a} leads={byAccount[a.account_id] ?? []} canEdit={canEdit} post={post} onOpen={setLine} />
      ))}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}
