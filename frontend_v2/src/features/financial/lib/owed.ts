/** Accounts holding several owners' money (fraud plan U7): the shape of GET /api/financial/matters/{id}/owed. */
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { mattersUrl, type Matter } from "./matters"

export type OwedLine = {
  id: string
  date: string
  description: string
  amount_minor: string
  direction: "debit" | "credit"
  currency: string
  account_id: string
  proof_class?: string | null
  owner_id?: string
  entry_id?: string
}
export type OwedFigure = { count: number; total_minor: string; not_counted: number; ids: string[] }
export type OwedSource = { evidence_file_id: string; page: number; file: string; note?: string | null } | null
export type OwedOwner = {
  id: string
  name: string
  reference?: string | null
  held_minor: number
  fees_minor: number
  paid_minor: number
  contributed_minor: number
  owed_minor: number
  first_in: string | null
  below_zero: { date: string; owed_minor: number } | null
  lines: string[]
  source?: OwedSource
  set_by?: string
  set_at?: string
}
export type OwedEntry = {
  id: string
  kind: "owner" | "opening" | "entitlement" | "line"
  account_id: string
  owner_id?: string
  amount_minor?: number
  currency?: string
  date?: string
  what?: "fee" | "costs" | "other"
  transaction_id?: string
  source?: OwedSource
  not_in_production?: boolean
  set_by?: string
  set_at?: string
}
export type OwedSuggestion = {
  id: string
  kind: "line" | "link_entitlement"
  line: OwedLine
  reason: string
  owner_id: string
  owner_name: string
  role?: "received" | "paid"
  entitlement_id?: string
}
export type OwedLead = {
  id: string
  kind: "pooled_short" | "owner_below_zero" | "lapping" | "to_trusted_no_entitlement" | "joint_beyond_contribution"
  title: string
  reason: string
  limitation: string
  account_id: string
  figure: OwedFigure
  lines: OwedLine[]
}
export type MonthEnd = { month: string; date: string; owed_minor: number; bank_minor: number; short_minor: number; notes: string[] }
export type TracingRow = { id: string; name: string; owed_minor: number; lowest_balance_minor: number; shares: Record<string, number> }
export type OwedAccount = {
  account_id: string
  label: string
  kind: "pooled" | "joint"
  currency: string | null
  status: "complete" | "incomplete" | "no_owners"
  opening: { minor: number | null; date: string | null; printed: boolean }
  owners: OwedOwner[]
  month_ends: MonthEnd[]
  last: { date: string; bank_minor: number; owed_minor: number; short_minor: number } | null
  first_short: string | null
  worst: { date: string; short_minor: number } | null
  mismatches: { date: string; printed_minor: number; from_lines_minor: number }[]
  not_counted: { entry_id: string; why: string }[]
  stale: { entry_id: string; transaction_id?: string }[]
  changed_since_decision: { entry_id: string; was: string; now: string }[]
  figures: Record<string, OwedFigure>
  lines: Record<"unattributed_in" | "unattributed_out" | "to_trusted" | "to_trusted_entitled" | "trusted_in" | "received" | "paid", OwedLine[]>
  interest: { pairs: { credit: OwedLine; debit: OwedLine }[]; count: number; rule: string }
  contribution: {
    words: string
    trusted: string
    holders: { id: string; name: string; put_in_minor: number; paid_to_minor: number; net_minor: number; share_basis_points?: number }[]
    left_for_trusted: OwedFigure
    left_lines: OwedLine[]
  } | null
  tracing: {
    pool_minor: number
    owed_minor?: number
    date: string
    owners: TracingRow[]
    totals?: Record<string, number>
    words: string | null
  } | null
  suggestions: OwedSuggestion[]
  entries: { openings: OwedEntry[]; entitlements: OwedEntry[] }
}
export type OwedView = {
  accounts: OwedAccount[]
  leads: OwedLead[]
  rules: { key: string; label: string; words: string }[]
  words: string | null
  paid_for_words?: string
}

export const owedUrl = (caseId: string, matterId: string) => mattersUrl(caseId, `/${matterId}/owed`)

export const minorNumber = (value: string | number) => Number(value)

export function useOwed(caseId: string, matter: Matter, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["financial-matters", caseId, "owed", matter.id, matter.revision],
    queryFn: async () => (await fetchAPI(owedUrl(caseId, matter.id))) as OwedView,
  })
}
