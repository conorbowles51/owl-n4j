import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { Disclosure } from "../Disclosure"
import { LedgerSourceDialog } from "../LedgerSourceDialog"
import { dayText, mattersUrl, minorText } from "../../lib/matters"
import {
  PART_KINDS,
  matterIdsResponse,
  paidForResponse,
  paidForUrl,
  type PaidForLead,
  type PaidForLine,
  type PaidForResponse,
} from "../../lib/paid-for"

/**
 * Paid for the trusted person (fraud plan U4), shown in two steps of the Embezzlement review: bills, cards and
 * shared payees in Follow the money ("money"); places and one-off purchases first seen after the date in What
 * changed ("changed"). Every lead is red (a question to ask) and opens its printed statement lines; the trusted
 * person's own payments behind a lead are grey (shown, never added).
 */
export function PaidForSection({
  caseId,
  part,
  matterId,
}: {
  caseId: string
  part: "money" | "changed"
  matterId?: string
}) {
  // Only the matter ids are read here, under their own key, so this section never depends on the rest of the
  // matter's shape; a change to the matter (prefix ["financial-matters", caseId]) still refreshes it.
  const matters = useQuery({
    queryKey: ["financial-matters", caseId, "ids"],
    queryFn: async () => matterIdsResponse.parse(await fetchAPI(mattersUrl(caseId))),
  })
  const list = matters.data?.matters ?? []
  const matter = list.find((m) => m.id === matterId) ?? list[0]
  const result = useQuery({
    queryKey: ["financial-matters", caseId, "paid-for", matter?.id],
    enabled: Boolean(matter),
    queryFn: async () => paidForResponse.parse(await fetchAPI(paidForUrl(caseId, matter!.id))) as PaidForResponse,
  })
  const [line, setLine] = useState<string | null>(null)
  const data = result.data
  const kinds = PART_KINDS[part]
  const heading = data
    ? part === "money"
      ? `Paid for ${data.him} from ${data.owner_money}`
      : `New places and purchases tied to ${data.him}`
    : "Paid for the trusted person"

  return (
    <section
      data-guide="embezzlement-paid-for"
      aria-labelledby={`paid-for-${part}`}
      className="min-w-0 space-y-3 rounded-md border p-3 text-sm"
    >
      <h3 id={`paid-for-${part}`} className="font-semibold">
        {heading}
        {data?.reference_date && data.reference_basis?.startsWith("the date of authority") && (
          <span className="font-normal text-muted-foreground"> · after {dayText(data.reference_date)}</span>
        )}
      </h3>
      {matters.isLoading || result.isLoading ? (
        <p className="text-muted-foreground">Reading the statements…</p>
      ) : matters.isError || result.isError ? (
        <p className="text-status-error">
          These payments could not be read. {String((result.error ?? matters.error) as Error | undefined)}
        </p>
      ) : !matter ? (
        <p className="text-muted-foreground">Start a matter in Who&apos;s who to run this check.</p>
      ) : data ? (
        <Body data={data} kinds={kinds} part={part} onOpen={setLine} />
      ) : null}
      {line && <LedgerSourceDialog caseId={caseId} transactionId={line} onClose={() => setLine(null)} />}
    </section>
  )
}

function Body({
  data,
  kinds,
  part,
  onOpen,
}: {
  data: PaidForResponse
  kinds: readonly string[]
  part: "money" | "changed"
  onOpen: (id: string) => void
}) {
  if (data.missing.length) {
    return (
      <p className="text-muted-foreground">
        This check needs {data.missing.join(" and ")}. Mark them in Who&apos;s who.
      </p>
    )
  }
  const leads = data.leads.filter((l) => kinds.includes(l.kind))
  const checks = data.checks.filter((c) => kinds.includes(c.key))
  const totals: Record<string, number> = {}
  for (const l of leads) for (const [c, v] of Object.entries(l.totals)) totals[c] = (totals[c] ?? 0) + v
  const total = Object.entries(totals)
    .map(([c, v]) => minorText(v, c))
    .join(" and ")
  return (
    <div className="space-y-3">
      <p className="text-muted-foreground">
        From {data.owner_accounts.map((a) => a.label).join(", ")}, against {data.him}&apos;s own{" "}
        {data.trusted_accounts.map((a) => a.label).join(", ")}.
        {data.reference_basis && !data.reference_basis.startsWith("the date of authority") && part === "changed" && (
          <> The time before: {data.reference_basis}.</>
        )}
      </p>
      {leads.length === 0 ? (
        <p>No payment of this kind was found.</p>
      ) : (
        <ul className="space-y-2">
          {leads.map((l) => (
            <Lead key={l.id} lead={l} him={data.him} onOpen={onOpen} />
          ))}
        </ul>
      )}
      {leads.length > 0 && (
        <p className="font-medium">
          {leads.reduce((n, l) => n + l.line_count, 0)} payments, {total}. Each payment is counted once.
        </p>
      )}
      {part === "changed" && data.places_before.length > 0 && (
        <p className="border-l-4 border-muted-foreground/40 pl-2 text-muted-foreground">
          Not counted: {data.places_before.map((p) => `${p.name} (first paid ${dayText(p.first_date)})`).join(", ")}.
          Each was paid from {data.owner_money} before the date too.
        </p>
      )}
      <ul className="space-y-0.5 text-xs">
        {checks.map((c) => (
          <li key={c.key} className={c.ran ? "" : "text-muted-foreground"}>
            {c.label}: {c.ran ? countText(leads, c.key) : c.why}
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">{data.limitation}</p>
    </div>
  )
}

function Lead({ lead, him, onOpen }: { lead: PaidForLead; him: string; onOpen: (id: string) => void }) {
  return (
    <li className="min-w-0 space-y-1 border-l-4 border-status-error pl-2" data-lead-kind={lead.kind}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="text-xs font-semibold uppercase tracking-wide text-status-error">{lead.label}</span>
        <span className="whitespace-nowrap font-medium">{lead.total_text}</span>
      </div>
      <p className="break-words font-medium">{lead.title}</p>
      <p className="break-words text-muted-foreground">{lead.detail}</p>
      {lead.merchants && lead.merchants.length > 0 && (
        <ul className="list-disc pl-5 text-muted-foreground">
          {lead.merchants.map((m) => (
            <li key={m.name}>
              {m.name}: {m.lines} {m.lines === 1 ? "payment" : "payments"}, first {dayText(m.first_date)}
              {m.his_account_pays ? `; ${him}'s own account pays it too` : ""}
            </li>
          ))}
        </ul>
      )}
      {lead.also.length > 0 && (
        <p className="text-xs text-muted-foreground">Also found by: {lead.also.map(alsoWords).join(", ")}.</p>
      )}
      {lead.not_counted_why && <p className="text-xs text-muted-foreground">{lead.not_counted_why}</p>}
      <Disclosure label={`Open the ${lead.line_count} ${lead.line_count === 1 ? "line" : "lines"}`}>
        <Lines lines={lead.lines} onOpen={onOpen} />
        {lead.his_lines.length > 0 && (
          <div className="pt-2 text-muted-foreground">
            <p className="text-xs">
              {him}&apos;s own payments to the same payee (shown, not added):
            </p>
            <Lines lines={lead.his_lines} onOpen={onOpen} muted />
          </div>
        )}
      </Disclosure>
    </li>
  )
}

/** The leads on this screen a check found, as their own reason or a further one, so the count matches what is shown
 * above it. The server's count also covers leads shown on the other step. */
function countText(leads: PaidForLead[], key: PaidForLead["kind"]) {
  const n = leads.filter((l) => l.kind === key || l.also.includes(key)).length
  return `${n} ${n === 1 ? "lead" : "leads"}`
}

function alsoWords(kind: string) {
  return (
    {
      bill_moved: "a bill that moved",
      card_bill: "a card or loan",
      place: "a place",
      one_off: "a one-off purchase",
      same_payee: "a shared payee",
    } as Record<string, string>
  )[kind] ?? kind
}

function Lines({ lines, onOpen, muted = false }: { lines: PaidForLine[]; onOpen: (id: string) => void; muted?: boolean }) {
  return (
    <div className="max-h-80 overflow-auto pt-1">
      <table className={`w-full text-xs ${muted ? "text-muted-foreground" : ""}`}>
        <thead>
          <tr className="text-left text-muted-foreground">
            <th className="pr-2">Date</th>
            <th className="pr-2">Printed line</th>
            <th className="pr-2 text-right">Amount</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.id} className="border-t">
              <td className="whitespace-nowrap pr-2">{dayText(l.date)}</td>
              <td className="break-all pr-2">
                {l.description}
                <div className="text-muted-foreground">
                  {l.account_label}
                  {l.page ? `, page ${l.page}` : ""}
                </div>
              </td>
              <td className="whitespace-nowrap pr-2 text-right">
                {minorText(l.direction === "debit" ? -l.amount_minor : l.amount_minor, l.currency)}
              </td>
              <td>
                <Button size="sm" variant="ghost" onClick={() => onOpen(l.id)}>
                  Open
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
