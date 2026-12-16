import { z } from "zod"
import { lazySchema } from "@/lib/lazy-schema"

/** Leads of the Review step (backend services/financial/leads.py). Amounts are integer minor units as strings. */

const source = lazySchema(() => z.object({ evidence_file_id: z.string(), page: z.number(), file: z.string() }).nullable().optional())

const decision = lazySchema(() => z
  .object({
    id: z.string(),
    decision: z.enum(["explained", "unexplained", "needs_record", "reopened"]),
    label: z.string(),
    reason: z.string(),
    reason_kind: z.string(),
    basis: z.record(z.string(), z.unknown()).nullable().optional(),
    set_by: z.string(),
    set_at: z.string().nullable().optional(),
    lines_changed: z.boolean().optional(),
    transaction_ids: z.array(z.string()).optional(),
  })
  .nullable())

const proposal = lazySchema(() => z.object({
  kind: z.string(),
  label: z.string(),
  words: z.string(),
  authority_id: z.string().nullable().optional(),
  source,
}))

const line = lazySchema(() => z.object({
  id: z.string(),
  date: z.string().nullable(),
  amount_minor: z.string(),
  currency: z.string(),
  direction: z.string().nullable(),
  description: z.string(),
  account_label: z.string().nullable().optional(),
  proof_class: z.string().nullable().optional(),
  decision,
  proposals: z.array(proposal),
  marks: z.array(z.string()),
  arrival: z
    .object({ id: z.string(), date: z.string().nullable(), account_label: z.string().nullable().optional(), description: z.string() })
    .nullable(),
}))
export type LeadLine = z.infer<typeof line>

const totals = lazySchema(() => z.record(z.string(), z.number()))
const counts = lazySchema(() => z.object({ open: z.number(), explained: z.number(), unexplained: z.number(), needs_record: z.number() }))

const lead = lazySchema(() => z.object({
  id: z.string(),
  check: z.string(),
  check_label: z.string(),
  title: z.string(),
  explanation: z.string(),
  limitation: z.string(),
  line_count: z.number(),
  /** Lines that are payments: the line where a payment arrived is the same money, listed and not counted. */
  payment_count: z.number().optional(),
  lines_shown: z.number(),
  totals,
  proof_totals: z.object({ counted: totals, weak_count: z.number(), weak: totals }),
  status: z.enum(["open", "explained", "unexplained", "needs_record"]),
  group: z.enum(["from", "outside", "against"]).nullable(),
  group_why: z.string().nullable(),
  lines_changed: z.boolean(),
  counts,
  proposals: z.array(
    proposal.extend({
      line_ids: z.array(z.string()),
      totals,
      sources: z.array(z.object({ authority_id: z.string().nullable().optional(), source, words: z.string() })).optional(),
    }),
  ),
  marks: z.object({
    before_start: z.object({ line_ids: z.array(z.string()), date: z.string().nullable(), source }),
  }),
  lines: z.array(line),
}))
export type Lead = z.infer<typeof lead>

const check = lazySchema(() => z.object({
  key: z.string(),
  label: z.string(),
  group: z.enum(["every", "fact"]),
  on: z.boolean(),
  facts: z.array(z.object({ text: z.string(), source }).passthrough()),
  switched_by: z.string().nullable(),
  missing: z.array(z.string()),
  words: z.string().nullable(),
  lead_ids: z.array(z.string()),
  ran: z.boolean(),
  counts,
}))
export type LeadCheck = z.infer<typeof check>

export const leadsResponse = lazySchema(() =>
  z.object({
    case_id: z.string(),
    matter_id: z.string(),
    matter_title: z.string().nullable().optional(),
    payments_checked: z.number(),
    checks: z.array(check),
    leads: z.array(lead),
    groups: z.object({ from: z.array(z.string()), outside: z.array(z.string()), against: z.array(z.string()) }).nullable(),
    coverage: z.record(z.string(), z.unknown()).nullable(),
    start: z.string().nullable(),
    history_count: z.number(),
    note: z.string(),
  }),
)
export type LeadsResponse = z.infer<typeof leadsResponse>

export const linesResponse = lazySchema(() =>
  z.object({ lead_id: z.string(), total: z.number(), offset: z.number(), lines: z.array(line) }),
)

export const leadsUrl = (caseId: string, matterId: string, path = "") =>
  `/api/financial/matters/${matterId}/leads${path}?${new URLSearchParams({ case_id: caseId })}`

export const GROUPS = [
  { key: "from", label: "From your brief" },
  { key: "outside", label: "Found outside your brief" },
  { key: "against", label: "Against your brief" },
] as const

/** "12,345.67 USD" per currency, joined; never a float sum. */
export function totalsText(totals: Record<string, number>, minorText: (m: number, c?: string) => string) {
  const parts = Object.entries(totals).map(([currency, minor]) => minorText(minor, currency))
  return parts.length ? parts.join(" and ") : "0.00"
}
