import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { Disclosure } from "./Disclosure"
import { LedgerSourceDialog } from "./LedgerSourceDialog"
import {
  briefResponse,
  dayText,
  mattersUrl,
  minorText,
  parseMinor,
  type BriefItem,
  type BriefMatch,
  type BriefResponse,
  type Matter,
} from "../lib/matters"

/**
 * "Your brief" on Whose money (fraud plan U1B): the investigator's paragraph, every version kept, and the model's
 * reading of it as suggestions. Nothing the model reads counts until a person confirms or changes it, and the brief
 * never narrows the checks.
 */

type Post = (path: string, body: unknown) => Promise<unknown>
const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
// The reading sits under four plain headings, one per part of the question; no screen explains them.
const PARTS: [string, readonly string[]][] = [
  ["Trusted with it", ["trusted", "date"]],
  ["Belonged to someone else", ["owner"]],
  ["Taken as their own", ["beneficiary", "figure"]],
  ["Without permission and on purpose", ["cannot_answer"]],
]
const ROLE_TEXT: Record<string, string> = {
  owner: "Whose money it was",
  trusted: "Trusted with it",
  beneficiary: "Who else benefited",
}
const DECISION_TEXT: Record<string, string> = { confirmed: "Confirmed", changed: "Changed", dropped: "Dropped" }

export function MatterBrief({
  caseId,
  matter,
  canEdit,
  post,
}: {
  caseId: string
  matter: Matter
  canEdit: boolean
  post: Post
}) {
  const brief = useQuery({
    queryKey: ["financial-matters", caseId, "brief", matter.id, matter.revision],
    queryFn: async () => briefResponse.parse(await fetchAPI(mattersUrl(caseId, `/${matter.id}/brief`))),
    enabled: matter.brief != null,
  })
  const [text, setText] = useState<string | null>(null)
  const [busy, setBusy] = useState("")
  const current = matter.brief?.text ?? ""
  const draft = text ?? current
  const save = () => {
    setBusy("save")
    post(`/${matter.id}/changes`, {
      expected_revision: matter.revision,
      reason: matter.brief ? "Changed the brief" : "Wrote the brief",
      brief: draft.trim(),
    })
      .then(() => setText(null))
      .catch(() => undefined)
      .finally(() => setBusy(""))
  }
  const read = () => {
    setBusy("read")
    post(`/${matter.id}/brief/read`, {})
      .catch(() => undefined)
      .finally(() => setBusy(""))
  }
  const earlier = matter.brief_versions.slice(0, -1).reverse()
  return (
    <div className="space-y-2 rounded border p-3" data-testid="matter-brief" data-guide="embezzlement-brief">
      <h3 className="text-sm font-semibold">Your brief</h3>
      <p className="text-xs text-muted-foreground">
        Say in your own words what this investigation is about: whose money, who had access to it, when, and what is
        said to be missing. Loupe reads it into suggestions you confirm, change or drop. Every check still runs on the
        whole production, so money your brief does not mention is shown too.
      </p>
      {canEdit ? (
        <textarea
          aria-label="Your brief"
          className={`${field} min-h-28 w-full`}
          value={draft}
          maxLength={20000}
          onChange={(e) => setText(e.target.value)}
          placeholder="For example: who trusted whom with which money, since when, and what is missing."
        />
      ) : (
        <p className="whitespace-pre-wrap text-sm">{current || "No brief is written for this matter."}</p>
      )}
      {matter.brief && (
        <p className="text-xs text-muted-foreground">
          Version {matter.brief.version}, written by {matter.brief.set_by ?? "someone"}
          {matter.brief.set_at ? ` on ${dayText(matter.brief.set_at)}` : ""}.
        </p>
      )}
      {canEdit && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={busy !== "" || !draft.trim() || draft.trim() === current} onClick={save}>
            {busy === "save" ? "Saving…" : "Save the brief"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={busy !== "" || !matter.brief || (text !== null && draft.trim() !== current)}
            title={text !== null && draft.trim() !== current ? "Save the brief first" : undefined}
            onClick={read}
          >
            {busy === "read" ? "Reading your brief…" : "Read my brief"}
          </Button>
        </div>
      )}
      {earlier.length > 0 && (
        <Disclosure label={`Earlier versions (${earlier.length})`}>
          <ol className="space-y-2 pt-2 text-sm">
            {earlier.map((v) => (
              <li key={v.version}>
                <div className="text-xs text-muted-foreground">
                  Version {v.version}, {v.set_by ?? "someone"}
                  {v.set_at ? `, ${dayText(v.set_at)}` : ""}
                </div>
                <p className="whitespace-pre-wrap">{v.text}</p>
              </li>
            ))}
          </ol>
        </Disclosure>
      )}
      {busy === "read" && (
        <p className="text-sm text-muted-foreground" role="status">
          The model is reading your brief. This can take a minute.
        </p>
      )}
      {brief.isError && <p className="text-sm text-destructive">The reading could not be shown. {String(brief.error)}</p>}
      {brief.data && <Reading caseId={caseId} matter={matter} data={brief.data} canEdit={canEdit} post={post} />}
    </div>
  )
}

function Reading({
  caseId,
  matter,
  data,
  canEdit,
  post,
}: {
  caseId: string
  matter: Matter
  data: BriefResponse
  canEdit: boolean
  post: Post
}) {
  const reading = data.reading
  if (!reading) return <p className="text-sm text-muted-foreground">Your brief has not been read yet.</p>
  if (reading.status === "failed")
    return (
      <p className="text-sm text-destructive">
        {reading.error ?? "The model could not read the brief."} Your brief is saved; try Read my brief again.
      </p>
    )
  const open = reading.items.filter((i) => !i.decision).length
  return (
    <div className="space-y-3 border-t pt-2">
      <div className="text-xs text-muted-foreground">
        {data.limitation} Version {reading.brief_version}
        {reading.created_at ? `, read on ${dayText(reading.created_at)}` : ""}
        {reading.model ? ` by ${reading.model}` : ""}.
      </div>
      {!reading.current && (
        <p className="text-sm text-status-warning">
          This reading is of an earlier version of your brief. Read my brief again to read the current one.
        </p>
      )}
      <p className="text-sm">
        {reading.items.length} points read, {open} waiting for you.
      </p>
      {PARTS.map(([heading, kinds]) => {
        const items = reading.items.filter((i) => kinds.includes(i.kind))
        return (
          <div key={heading} className="space-y-1" data-part={heading}>
            <h4 className="text-sm font-semibold">{heading}</h4>
            {items.length === 0 && <p className="text-xs text-muted-foreground">Nothing in your brief.</p>}
            <ul className="space-y-2">
              {items.map((item) => (
                <ItemCard
                  key={item.id}
                  caseId={caseId}
                  matter={matter}
                  readingId={reading.id}
                  item={item}
                  label={data.kind_labels[item.kind] ?? item.kind}
                  canEdit={canEdit && reading.current}
                  post={post}
                />
              ))}
            </ul>
            {kinds.includes("cannot_answer") && <p className="text-xs text-muted-foreground">{data.cannot_answer_note}</p>}
          </div>
        )
      })}
      {data.matching_note && <p className="text-xs text-muted-foreground">{data.matching_note}</p>}
      {reading.left_out.length > 0 && (
        <Disclosure label={`Left out of the reading (${reading.left_out.length})`}>
          <ul className="list-disc space-y-1 pl-5 pt-2 text-xs">
            {reading.left_out.map((l, i) => (
              <li key={i}>
                {l.why} <span className="text-muted-foreground">{l.item}</span>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
    </div>
  )
}

/** What a date of the brief marks, as the reading gives it. Only the start of access is tested against payments. */
const DATE_ROLE_TEXT = {
  access_start: "when the access began",
  access_end: "when the access ended",
  as_of: "a date something is measured on",
  period: "a period",
  event: "something that happened",
} as const

function readingText(item: BriefItem) {
  switch (item.kind) {
    case "owner":
    case "trusted":
    case "beneficiary":
      return `${item.name}${item.described_as ? ` (${item.described_as})` : ""}`
    case "date":
      return `${item.what ? `${item.what}: ` : ""}${item.date_text}${item.role ? ` (${DATE_ROLE_TEXT[item.role]})` : ""}`
    case "figure":
      return `${item.what ? `${item.what}: ` : ""}${minorText(item.amount_minor, item.currency)}`
    case "cannot_answer":
      return `${item.question}${item.why ? ` Needs: ${item.why}` : ""}`
  }
}

function valueText(item: BriefItem) {
  const v = item.decision?.value as Record<string, unknown> | null | undefined
  if (!v) return ""
  if (v.party) return `${(v.party as { name: string }).name} as ${ROLE_TEXT[String(v.role)] ?? v.role}`
  if (v.amount_minor != null) return minorText(Number(v.amount_minor), (v.currency as string) ?? null)
  if (v.date || v.date_text) return [v.date ? dayText(String(v.date)) : null, v.date_text].filter(Boolean).join(", ")
  if (v.question) return String(v.question)
  return ""
}

function ItemCard({
  caseId,
  matter,
  readingId,
  item,
  label,
  canEdit,
  post,
}: {
  caseId: string
  matter: Matter
  readingId: string
  item: BriefItem
  label: string
  canEdit: boolean
  post: Post
}) {
  const [changing, setChanging] = useState(false)
  const [busy, setBusy] = useState(false)
  const person = item.kind === "owner" || item.kind === "trusted" || item.kind === "beneficiary"
  const matches = item.matches ?? []
  const decide = (decision: "confirm" | "change" | "drop", extra: Record<string, unknown> = {}) => {
    setBusy(true)
    return post(`/${matter.id}/brief/items`, {
      reading_id: readingId,
      item_id: item.id,
      decision,
      expected_revision: matter.revision,
      ...extra,
    })
      .then(() => setChanging(false))
      .catch(() => undefined)
      .finally(() => setBusy(false))
  }
  const point = item.decision
  return (
    <li className="space-y-1 rounded border p-2 text-sm" data-kind={item.kind}>
      <div className="text-xs text-muted-foreground">
        {item.added_by === "loupe" ? "Loupe asks this of every brief" : label} · your brief: &ldquo;{item.quote}&rdquo;
      </div>
      <div className="font-medium">{readingText(item)}</div>
      {item.kind === "date" && (
        <div className="text-xs text-status-warning">
          {item.exact_date
            ? `A document must fix this date (${dayText(item.exact_date)}) before a check uses it: enter it under Authority with its page.`
            : "The brief gives no exact day. A document must fix this date before a check uses it."}
        </div>
      )}
      {item.kind === "figure" && (
        <div className="text-xs text-muted-foreground">
          Kept as your brief states it, to test against the records.
        </div>
      )}
      {person && <Matches caseId={caseId} matches={matches} />}
      {point ? (
        <div className="text-xs">
          {DECISION_TEXT[point.decision]} by {point.set_by ?? "someone"}
          {point.set_at ? `, ${dayText(point.set_at)}` : ""}
          {point.decision !== "dropped" && valueText(item) ? `: ${valueText(item)}` : ""}
        </div>
      ) : (
        canEdit && (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              disabled={busy || (person && matches.length > 1)}
              title={person && matches.length > 1 ? "Several names match: use Change to choose one" : undefined}
              onClick={() => decide("confirm")}
            >
              Confirm
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setChanging((c) => !c)}>
              Change
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide("drop")}>
              Drop
            </Button>
          </div>
        )
      )}
      {changing && !point && <ChangeForm item={item} matches={matches} busy={busy} onSave={(body) => decide("change", body)} />}
    </li>
  )
}

function Matches({ caseId, matches }: { caseId: string; matches: BriefMatch[] }) {
  const [line, setLine] = useState<string | null>(null)
  if (matches.length === 0)
    return <div className="text-xs text-muted-foreground">No account holder or person in the production has this name.</div>
  return (
    <div className="space-y-1 text-xs">
      <div className="text-muted-foreground">
        {matches.length === 1 ? "In the production:" : `${matches.length} names in the production match:`}
      </div>
      <ul className="space-y-1">
        {matches.map((m) => {
          const totals = Object.entries(m.totals)
          return (
            <li key={m.name}>
              <span className="font-medium">{m.name}</span>
              {m.accounts.length > 0 && <> · holds {m.accounts.join(", ")}</>}
              {" · "}
              {m.line_count} statement {m.line_count === 1 ? "line prints" : "lines print"} this name
              {totals.length ? ` (${totals.map(([c, v]) => minorText(v, c)).join(", ")})` : ""}
              {m.lines.length > 0 && (
                <Disclosure label={`Show ${m.lines.length < m.line_count ? `the first ${m.lines.length} of ` : ""}the lines`}>
                  <table className="mt-1 w-full text-xs">
                    <tbody>
                      {m.lines.map((l) => (
                        <tr key={l.id} className="border-t">
                          <td className="whitespace-nowrap pr-2">{dayText(l.date)}</td>
                          <td className="break-words pr-2">
                            {l.description}
                            <div className="text-muted-foreground">{l.account_label}</div>
                          </td>
                          <td className="whitespace-nowrap pr-2 text-right">
                            {minorText(l.direction === "debit" ? -l.amount_minor : l.amount_minor, l.currency)}
                          </td>
                          <td>
                            <Button size="sm" variant="ghost" onClick={() => setLine(l.id)}>
                              Open
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Disclosure>
              )}
            </li>
          )
        })}
      </ul>
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </div>
  )
}

function ChangeForm({
  item,
  matches,
  busy,
  onSave,
}: {
  item: BriefItem
  matches: BriefMatch[]
  busy: boolean
  onSave: (body: Record<string, unknown>) => Promise<unknown>
}) {
  const person = item.kind === "owner" || item.kind === "trusted" || item.kind === "beneficiary"
  const [role, setRole] = useState<string>(person ? item.kind : "")
  const [name, setName] = useState(matches.length === 1 ? matches[0].name : "")
  const [amount, setAmount] = useState("")
  const [date, setDate] = useState("")
  const [words, setWords] = useState("")
  const [reason, setReason] = useState("")
  const minor = amount.trim() ? parseMinor(amount) : null
  const chosen = matches.find((m) => m.name === name)
  const body: Record<string, unknown> = { reason: reason.trim() }
  let ready = Boolean(reason.trim())
  if (person) {
    Object.assign(body, { role }, chosen?.party_id ? { party_id: chosen.party_id } : name.trim() ? { name: name.trim() } : {})
    ready = ready && Boolean(name.trim())
  } else if (item.kind === "figure") {
    Object.assign(body, { amount_minor: minor, currency: item.currency ?? undefined })
    ready = ready && minor != null
  } else if (item.kind === "date") {
    Object.assign(body, date ? { date } : {}, words.trim() ? { text: words.trim() } : {})
    ready = ready && Boolean(date || words.trim())
  } else {
    Object.assign(body, { text: words.trim() })
    ready = ready && Boolean(words.trim())
  }
  return (
    <div className="flex flex-wrap items-end gap-2 pt-1">
      {person && (
        <>
          <label className="grid gap-1 text-xs">
            Role
            <select className={field} value={role} onChange={(e) => setRole(e.target.value)}>
              {Object.entries(ROLE_TEXT).map(([key, text]) => (
                <option key={key} value={key}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-xs">
            Person or business
            {matches.length > 0 ? (
              <select className={field} value={name} onChange={(e) => setName(e.target.value)}>
                <option value="">Choose</option>
                {matches.map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name}
                  </option>
                ))}
              </select>
            ) : (
              <input className={field} value={name} onChange={(e) => setName(e.target.value)} />
            )}
          </label>
        </>
      )}
      {item.kind === "figure" && (
        <label className="grid gap-1 text-xs">
          Amount
          <input className={field} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
      )}
      {item.kind === "date" && (
        <>
          <label className="grid gap-1 text-xs">
            Date
            <input type="date" className={field} value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label className="grid gap-1 text-xs">
            Or in words
            <input className={field} value={words} onChange={(e) => setWords(e.target.value)} />
          </label>
        </>
      )}
      {item.kind === "cannot_answer" && (
        <label className="grid gap-1 text-xs">
          Question
          <input className={field} value={words} onChange={(e) => setWords(e.target.value)} />
        </label>
      )}
      <label className="grid gap-1 text-xs">
        Why
        <input className={field} value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <Button size="sm" disabled={busy || !ready} onClick={() => onSave(body)}>
        Save
      </Button>
    </div>
  )
}
