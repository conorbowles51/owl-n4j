/** Money reaching the trusted circle (backend services/financial/money_reaching.py, fraud plan U3). */

export type ReachLine = {
  id: string
  date: string | null
  amount_minor: number
  currency: string
  direction?: string | null
  description: string
  account_id?: string | null
  account_label?: string | null
  page?: number | null
  proof_class?: string | null
}
export type ReachPair = { out: ReachLine; into: ReachLine | null; days: number | null; account?: string; paid_in?: ReachLine; to?: string }
export type Totals = { count: number; counted: Record<string, number>; p3: { count: number; totals: Record<string, number> } }
export type TraceRule = { rule: string; label: string; reached_minor: number; currency: string; notes: string[] }
export type Through = {
  account_id: string
  account: string
  names_a_bill: number
  same_amount_onward: number
  differs_onward: number
  tracing: { stopped: string | null; rules?: TraceRule[] }
}
export type Route = Totals & {
  key: string
  label: string
  pairs: ReachPair[]
  pairs_shown?: number
  not_seen_arriving?: number
  through?: Through[]
}
export type Shown = Totals & { pairs: ReachPair[] }
export type ReachPerson = {
  role_id: string | null
  role: "trusted" | "beneficiary"
  name: string
  label?: string | null
  brief_point_id?: string | null
  accounts: { account_id: string; label: string; kind: string; basis: string | null }[]
  routes: Route[]
  total: Totals
  next_step: Shown
  other_from_control: Shown
  returned: Shown
}
export type Balance = {
  account_id: string
  account: string
  currency: string | null
  start: string
  end: string
  opening_minor: number | null
  closing_minor: number | null
  fell_by_minor: number | null
}
export type PayeeGroup = Totals & { payee: string; lines: ReachLine[] }
export type GroupItem = Totals & {
  kind: "person" | "into_joint" | "cash" | "paid_for" | "paid_for_missing" | "rest" | "before_date" | "date_not_tested" | "figure" | "own_moves"
  name?: string
  role?: string
  routes?: Route[]
  pairs?: ReachPair[]
  lines?: ReachLine[]
  accounts?: string[]
  date?: string
  words?: string | null
  as_written?: Record<string, unknown>
  value?: Record<string, unknown>
  balances?: Balance[]
  reached_named?: Totals
  payees?: PayeeGroup[]
  places?: (Totals & { place: string; lines: ReachLine[] })[]
  more_payees?: number
  more?: Totals & { lines: ReachLine[] }
}
export type Reaching = {
  case_id: string
  matter_id: string
  rules: { transfer_window_days: number; check_window_days: number; amount: string }
  period: { start: string | null; end: string | null }
  owners: string[]
  people: ReachPerson[]
  accounts: { account_id: string; kind: string; person: number | null; basis: string | null; label: string }[]
  unmarked_accounts: { account_id: string; label: string | null }[]
  moves_own: Shown
  into_joint: Shown
  joint_back: Shown
  unassigned: Shown
  left: Totals
  limitation: string
  brief: null | {
    coverage: {
      named: Record<string, number>
      left: Record<string, number>
      left_count: number
      left_p3: { count: number; totals: Record<string, number> }
      period: { start: string | null; end: string | null }
      named_people: string[]
    }
    from_brief: GroupItem[]
    outside: GroupItem[]
    against: GroupItem[]
  }
}

export const reachingUrl = (caseId: string, matterId: string) =>
  `/api/financial/reaching/${matterId}?${new URLSearchParams({ case_id: caseId })}`

/** "Dale Prentiss (synthetic)" -> "Dale"; a business keeps its name without the bracket. */
export function firstName(name: string) {
  const clean = name.replace(/\s*\([^)]*\)\s*/g, " ").trim()
  const words = clean.split(/\s+/)
  const business = /\b(LLC|INC|PLLC|LTD|LLP|LP|CORP|CO|COMPANY|BANK|TRUST|LAW|CONSULTING|SUPPLY|FUND|CLUB|CHURCH|UNION)\b/i
  if (words.length >= 2 && words.length <= 4 && !business.test(clean)) return words[0]
  return clean
}

/** A name as a statement line prints it, all in capitals ("FOODWAY HADLEY"), does not say whether it is a person or a
 * business, so it is kept whole. Any other name shortens as firstName does. */
export function shortName(name: string) {
  const clean = name.replace(/\s*\([^)]*\)\s*/g, " ").trim()
  return clean === clean.toUpperCase() ? clean : firstName(name)
}

/** "Edith's", "Harrow Lane Dental Supply LLC's", or with no owner named "the owners'" where the money is held for
 * several owners (a pooled account) and "the owner's" otherwise. The backend's whose_money uses the same rule. */
export function whoseMoney(data: Pick<Reaching, "owners" | "accounts"> | undefined) {
  const owner = data?.owners.find((o) => o)
  if (owner) {
    // A description typed for the owner ("her clients"), not a name: kept whole, "her clients'".
    const clean = owner.replace(/\s*\([^)]*\)\s*/g, " ").trim()
    if (/^[a-z]/.test(clean)) return clean.endsWith("s") ? `${clean}'` : `${clean}'s`
    return `${firstName(owner)}'s`
  }
  return data?.accounts.some((a) => a.kind === "pooled") ? "the owners'" : "the owner's"
}
