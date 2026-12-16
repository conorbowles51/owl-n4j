/** The ways in besides a brief (backend services/financial/ways_in.py, fraud plan U1B F to I). */
import type { ReachLine, ReachPerson, Totals } from "./reaching"
import type { Suggestion } from "./matters"

export type WayPair = { out: ReachLine; into: ReachLine; days: number; why: string; paid_in: ReachLine | null }
export type PairFigure = Totals & { pairs: WayPair[]; pairs_shown: number }
export type SuggestedKind = { kind: string; reason: string; suggestion_id: string; status: string }
export type WayAccount = {
  id: string
  label: string
  account_type: string | null
  holders: string[]
  also_printed: string[]
  holder_key: string
  payments: number
  first: string | null
  last: string | null
  suggested: SuggestedKind[]
}
export type Counterparty = Totals & {
  key: string
  name: string
  kind: "holder" | "named_holder" | "name" | "no_name"
  holder_key: string | null
  accounts: { id: string; label: string }[]
  relation: "same" | "shared" | "unknown" | "between" | null
  how: string | null
  lines: ReachLine[]
  lines_shown: number
}
export type Sides = { in: Counterparty[]; out: Counterparty[] }
export type Flow = PairFigure & { from_key: string; to_key: string; from_name: string; to_name: string; passed_on: Totals }
export type Holder = {
  key: string
  name: string
  holders: string[]
  printed: boolean
  accounts: {
    id: string
    label: string
    account_type: string | null
    also_printed: string[]
    payments: number
    first: string | null
    last: string | null
  }[]
}
export type Production = {
  holders: Holder[]
  accounts: number
  accounts_as_recorded: number
  payments: number
  flows: Flow[]
  flow_count: number
  own_moves: PairFigure
  shared_moves: PairFigure
  unknown_moves: PairFigure
  not_counted: PairFigure
  rules: { transfer_window_days: number; check_window_days: number }
  limitation: string
}
export type Reached = {
  from_name: string
  from_key: string
  accounts: { id: string; label: string }[]
  joint_accounts: { id: string; label: string }[]
  person: ReachPerson
}
type End = { id: string; label: string; holders: string[] }
export type Behind = PairFigure & { account: End; into: End; from_key: string; to_key: string }
export type PersonView = Sides & {
  name: string
  party_id: string | null
  holder_key: string
  accounts: WayAccount[]
  shared_accounts: WayAccount[]
  reached: Reached[]
  behind: Behind[]
  suggestions: Suggestion[]
  rules: { transfer_window_days: number; check_window_days: number }
  limitation: string
}
export type AccountView = Sides & { account: WayAccount; limitation: string }
export type WayPerson = { party_id: string | null; name: string; accounts: number }

export function waysInUrl(caseId: string, path: string, params: Record<string, string | number | null | undefined> = {}) {
  const query = new URLSearchParams({ case_id: caseId })
  for (const [key, value] of Object.entries(params)) if (value != null && value !== "") query.set(key, String(value))
  return `/api/financial/ways-in/${path}?${query}`
}

/** The person of a holder group: their id when someone linked the account, else the printed name. */
export function partyOf(key: string | null | undefined, name: string) {
  return key?.startsWith("party:") && !key.includes(" + ") ? { party_id: key.slice(6) } : { name }
}

export type TypedLine = { text: string; amount: string }

/** Lines copied from a schedule ("a. Transfers to Dale  28,200.00"): the last amount on a line is its figure and the
 * rest is what it is for, both kept as written. A short whole number is not read as an amount, because a line often
 * ends with a year ("Payments, March to December 2025"). A line with no amount comes back on its own, so nothing is
 * dropped. */
export function readSchedule(text: string): { lines: TypedLine[]; without: string[] } {
  const lines: TypedLine[] = []
  const without: string[] = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/\t/g, " ").trim()
    if (!line) continue
    const found = /^(.*?)(?:^|[\s:|])(\$\s*)?(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{1,2}|\d+)$/.exec(line)
    const what = found?.[1].replace(/[\s:|]+$/, "").trim()
    const isAmount = found && (found[2] || /[.,]/.test(found[3]) || found[3].length >= 5)
    if (isAmount && what) lines.push({ text: what, amount: found[3] })
    else without.push(line)
  }
  return { lines, without }
}
