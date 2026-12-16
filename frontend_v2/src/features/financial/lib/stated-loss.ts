/** A stated loss tested line by line (fraud plan U9): the shape of GET /api/financial/matters/{id}/stated-loss. */
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { mattersUrl, minorText, type Matter } from "./matters"

export type StatedTone = "ask" | "explained" | "suggests" | "grey"
export type StatedPayment = {
  id: string
  date: string | null
  description: string
  amount_minor: number
  currency: string
  direction: "debit" | "credit"
  account_label: string | null
  page?: number | null
  proof_class?: string | null
}
export type Totals = Record<string, number>
export type StatedPart = {
  verdict: string
  label: string
  tone: StatedTone
  reason: string
  amount_minor: number
  currency: string
  count: number
  lines: StatedPayment[]
  lines_shown: number
  also_lines: StatedPayment[]
  source: { evidence_file_id: string; page: number; file: string } | null
  settled_by: string | null
  suggested: boolean
}
export type TestedLine = {
  stated_id: string
  line: string
  text: string
  amount_minor: number
  currency: string
  looked_for: string
  notes: string[]
  parts: StatedPart[]
}
export type StatedFigure = { count: number; totals: Totals; not_counted: number; in_part: number; lines: StatedPayment[]; lines_shown: number }
export type StatedLossView = {
  lines: TestedLine[]
  stated: Totals
  verdicts: { verdict: string; label: string; tone: StatedTone; totals: Totals }[]
  omitted: {
    unexplained: StatedFigure
    unexplained_groups: (StatedFigure & { title: string })[]
    open_leads: (StatedFigure & { lead_id: string; title: string })[]
    words: string
  } | null
  shortfalls: {
    account_id: string
    label: string
    date: string
    short_minor: number
    currency: string
    supported: StatedFigure
    put_back: StatedFigure
    agrees: boolean
    incomplete: boolean
    trusted: string
    words: string
  }[]
  trusted: string | null
  whose: string | null
  note: string
}

/** Each currency on its own; money in two currencies is never added. */
export function totalsText(totals: Totals) {
  const entries = Object.entries(totals).sort(([a], [b]) => a.localeCompare(b))
  if (!entries.length) return "0.00"
  return entries.map(([currency, minor]) => minorText(minor, entries.length > 1 ? currency : null)).join(" and ")
}

export function useStatedLoss(caseId: string, matter: Matter) {
  return useQuery({
    queryKey: ["financial-matters", caseId, "stated-loss", matter.id, matter.revision],
    queryFn: async () => (await fetchAPI(mattersUrl(caseId, `/${matter.id}/stated-loss`))) as StatedLossView,
  })
}
