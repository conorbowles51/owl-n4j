import { z } from "zod"
import { lazySchema } from "@/lib/lazy-schema"

/** What changed (step 4 of the Embezzlement review): backend services/financial/before_after.py. */

const line = lazySchema(() => z.object({
  id: z.string(),
  date: z.string(),
  description: z.string(),
  amount_minor: z.string(),
  direction: z.enum(["credit", "debit"]),
  currency: z.string(),
  account_id: z.string(),
  account_label: z.string(),
  proof_class: z.string().nullable().optional(),
}))
export type BeforeAfterLine = z.infer<typeof line>

const figure = lazySchema(() => z.object({
  count: z.number(),
  total_minor: z.string(),
  currency: z.string().nullable(),
  currencies: z.array(z.string()),
  not_counted: z.number(),
  ids: z.array(z.string()),
}))
export type Figure = z.infer<typeof figure>

const anchor = lazySchema(() => z.object({
  key: z.string(),
  kind: z.enum(["start", "end", "event"]),
  date: z.string(),
  label: z.string(),
  source: z.object({ file: z.string().optional(), page: z.number().optional() }).passthrough().nullable().optional(),
  not_in_production: z.boolean().optional(),
  note: z.string().nullable().optional(),
  set_by: z.string().nullable().optional(),
  used: z.boolean(),
  why_not_used: z.string().nullable().optional(),
}))
export type Anchor = z.infer<typeof anchor>

const lead = lazySchema(() => z.object({
  id: z.string(),
  kind: z.string(),
  check: z.string(),
  title: z.string(),
  reason: z.string(),
  limitation: z.string(),
  anchor: z.object({ key: z.string(), date: z.string(), label: z.string() }).nullable().optional(),
  account_id: z.string().nullable().optional(),
  figure,
  transaction_ids: z.array(z.string()),
  lines: z.array(line),
  new_places: z.array(z.string()).optional(),
}))
export type Lead = z.infer<typeof lead>

const kind = lazySchema(() => z.string().nullable().optional())
const pattern = lazySchema(() => z.object({
  count: z.number(),
  per_month: z.number(),
  places: z.array(z.object({ place: z.string(), count: z.number() })),
  range: z.object({ smallest_minor: z.string(), largest_minor: z.string() }).nullable(),
  figure,
}))
const named = lazySchema(() => z.object({ payee: z.string(), figure, lead: z.string().optional(), first: z.string().optional(),
  largest_before_minor: z.string().optional() }))
const section = lazySchema(() => z.object({
  account_id: z.string(),
  account_label: z.string(),
  kind,
  window: z.object({ before_from: z.string().nullable(), before_to: z.string().nullable(), after_from: z.string(),
    after_to: z.string() }),
  cash: z.object({ before: pattern, after: pattern, lead: z.string().optional() }),
  new_payees: z.array(named),
  larger: z.array(named),
  new_kinds: z.array(z.object({ kind: z.string(), figure })),
  own_moves: z.object({ figure, words: z.string() }).nullable(),
  largest_uses: z.array(named),
  after_end_lead: z.string().optional(),
}))
export type ComparisonSection = z.infer<typeof section>

const response = lazySchema(() =>
  z.object({
    case_id: z.string(),
    matter_id: z.string().nullable(),
    matter_title: z.string().nullable().optional(),
    people: z.object({ owner: z.array(z.string()), trusted: z.array(z.string()) }),
    anchors: z.array(anchor),
    accounts: z.array(z.object({ account_id: z.string(), account_label: z.string(), kind, payments: z.number() })),
    comparisons: z.array(z.object({ anchor, accounts: z.array(section) })),
    cash_months: z.array(z.object({
      account_id: z.string(), account_label: z.string(), kind,
      months: z.array(z.object({ month: z.string(), cash_in: figure, cash_out: figure })),
      suggested_change: z.object({ month: z.string(), words: z.string(), fall_percent: z.number() }).nullable(),
    })),
    deposits: z.array(z.object({
      account_id: z.string(), account_label: z.string(), kind,
      classes: z.array(z.object({ key: z.string(), words: z.string(), figure })),
      no_source: figure,
      words: z.string().optional(),
      lead: z.string().optional(),
    })),
    pooled: z.array(z.object({ account_id: z.string(), account_label: z.string(), trusted_money: figure,
      received: figure, lead: z.string().optional() })),
    harm: z.array(z.object({
      account_id: z.string(), account_label: z.string(), kind,
      returned: figure, lead: z.string().optional(),
      stopped_income: z.array(z.object({ payer: z.string(), last: z.string(), figure, lead: z.string() })),
    })),
    addresses: z.array(z.object({ id: z.string(), status: z.string(), summary: z.string(),
      resolved_by: z.string().nullable().optional() })),
    balances: z.array(z.object({
      account_id: z.string(), account_label: z.string(), kind, currency: z.string(), balance_kind: z.string(),
      points: z.array(z.object({ at: z.string(), balance_minor: z.string().nullable(), basis: z.string(),
        anchor: z.string().optional(), line: z.string().nullable().optional() })),
    })),
    leads: z.array(lead),
    lines: z.record(z.string(), line),
    payments: z.number(),
    limitation: z.string(),
  })
)
export type BeforeAfter = z.infer<typeof response>
export const beforeAfterResponse = response

export function beforeAfterUrl(caseId: string, matterId?: string | null) {
  const q = new URLSearchParams({ case_id: caseId })
  if (matterId) q.set("matter_id", matterId)
  return `/api/financial/before-after?${q.toString()}`
}

/** 1234567 -> "12,345.67"; amounts stay exact integers in minor units. */
export function money(minor: string | number | null | undefined) {
  if (minor === null || minor === undefined) return "not printed"
  const value = BigInt(String(minor))
  const negative = value < 0n
  const abs = negative ? -value : value
  const whole = (abs / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",")
  const cents = (abs % 100n).toString().padStart(2, "0")
  return `${negative ? "-" : ""}${whole}.${cents}`
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
/** "2025-03-14" -> "14 Mar 2025"; "2025-06" -> "Jun 2025". */
export function dayWords(value: string) {
  const [y, m, d] = value.split("-")
  const month = MONTHS[Number(m) - 1] ?? m
  return d ? `${Number(d)} ${month} ${y}` : `${month} ${y}`
}

export const KIND_WORDS: Record<string, string> = {
  owner: "the owner's",
  joint: "joint, the owner's money",
  pooled: "holds several people's money",
  trusted_own: "the trusted person's own",
  trusted_control: "under the trusted person's control",
}

/**
 * Deposit classes that are not income for the bank deposits method: money from the trusted person's other produced
 * accounts, and refunds. Money from the owner's accounts, or from an account with no role on Who's who, stays in.
 */
const NOT_INCOME = new Set(["own_account", "refund"])

export type DepositFill = { term: "deposits" | "nonincome"; amount: string; basis: string }

/** The trusted person's deposits from What changed, inside the worksheet's period and currency, by class. */
export function depositTotals(data: BeforeAfter, currency: string, start: string, end: string) {
  const accounts = data.deposits.filter((d) => d.kind === "trusted_own" || d.kind === "trusted_control")
  const classes = new Map<string, { words: string; count: number; minor: bigint }>()
  let outside = 0
  let otherCurrency = 0
  let first = ""
  let last = ""
  for (const account of accounts)
    for (const c of account.classes)
      for (const id of c.figure.ids) {
        const line = data.lines[id]
        if (!line) continue
        if (line.currency !== currency) { otherCurrency += 1; continue }
        if ((start && line.date < start) || (end && line.date > end)) { outside += 1; continue }
        const row = classes.get(c.key) ?? { words: c.words, count: 0, minor: 0n }
        row.count += 1
        row.minor += BigInt(line.amount_minor)
        classes.set(c.key, row)
        if (!first || line.date < first) first = line.date
        if (!last || line.date > last) last = line.date
      }
  const sum = (keys: (k: string) => boolean) => {
    let count = 0
    let minor = 0n
    for (const [k, v] of classes) if (keys(k)) { count += v.count; minor += v.minor }
    return { count, minor: String(minor) }
  }
  return {
    accounts: accounts.map((a) => a.account_label),
    classes: [...classes.entries()].map(([key, v]) => ({ key, words: v.words, count: v.count, minor: String(v.minor) })),
    all: sum(() => true),
    notIncome: sum((k) => NOT_INCOME.has(k)),
    outside, otherCurrency, first, last,
  }
}
