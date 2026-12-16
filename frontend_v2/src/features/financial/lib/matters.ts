import { z } from "zod"
import { lazySchema } from "@/lib/lazy-schema"

/** Whose money a case is about: matters a person builds and Loupe's suggestions (backend services/financial/matters.py). */

const stamp = () => ({
  set_by: z.string().optional(),
  set_by_email: z.string().optional(),
  set_at: z.string().optional(),
  suggestion_id: z.string().nullable().optional(),
})
const source = lazySchema(() =>
  z.object({
  evidence_file_id: z.string(),
  page: z.number(),
  file: z.string(),
  note: z.string().nullable().optional(),
})
)
export type MatterSource = z.infer<typeof source>
const role = lazySchema(() =>
  z.object({
  id: z.string(),
  role: z.enum(["owner", "trusted", "beneficiary"]),
  party: z.object({ id: z.string().nullable().optional(), name: z.string() }),
  label: z.string().nullable().optional(),
  effective_from: z.string().nullable().optional(),
  effective_to: z.string().nullable().optional(),
  sources: z.array(source).default([]),
  basis: z.string(),
  brief_version: z.number().nullable().optional(),
  from_earlier_brief: z.boolean().default(false),
  ...stamp(),
})
)
export type MatterRole = z.infer<typeof role>
const accountKind = lazySchema(() =>
  z.object({
  account_id: z.string(),
  kind: z.enum(["owner", "trusted_own", "trusted_control", "joint", "pooled"]),
  ...stamp(),
})
)
const authority = lazySchema(() =>
  z.object({
  id: z.string(),
  kind: z.enum(["dates", "allowed_pay", "allowed_gifts", "approval_limit", "life_event", "expected_receipts"]),
  source: source.nullable().optional(),
  not_in_production: z.boolean().default(false),
  note: z.string().nullable().optional(),
  date_from: z.string().nullable().optional(),
  date_to: z.string().nullable().optional(),
  what: z.string().nullable().optional(),
  amount_minor: z.number().nullable().optional(),
  currency: z.string().nullable().optional(),
  cadence: z.string().nullable().optional(),
  habit_before_date: z.boolean().optional(),
  event: z.string().nullable().optional(),
  ...stamp(),
})
)
export type MatterAuthority = z.infer<typeof authority>
const briefPoint = lazySchema(() =>
  z.object({
    id: z.string(),
    reading_id: z.string(),
    item_id: z.string(),
    kind: z.string(),
    decision: z.enum(["confirmed", "changed", "dropped"]),
    as_written: z.record(z.string(), z.unknown()),
    value: z.record(z.string(), z.unknown()).nullable(),
    role_id: z.string().nullable().optional(),
    ...stamp(),
  })
)
export type BriefPoint = z.infer<typeof briefPoint>
const statedLine = lazySchema(() =>
  z.object({
    id: z.string(),
    line: z.string(),
    text: z.string(),
    amount_minor: z.number(),
    currency: z.string(),
    date_from: z.string().nullable().optional(),
    date_to: z.string().nullable().optional(),
    source: source.nullable().optional(),
    not_in_production: z.boolean().default(false),
    ...stamp(),
  })
)
export type StatedLine = z.infer<typeof statedLine>
const test = lazySchema(() =>
  z.object({
  key: z.string(),
  label: z.string(),
  group: z.enum(["every", "fact"]),
  on: z.boolean(),
  needs: z.array(z.string()),
  missing: z.array(z.string()),
  ready: z.boolean(),
  switched_by: z.string().nullable(),
  facts: z.array(
    z.object({
      text: z.string(),
      source: source.nullable().optional(),
      account_id: z.string().optional(),
      authority_id: z.string().optional(),
    })
  ),
})
)
const matter = lazySchema(() =>
  z.object({
  id: z.string(),
  revision: z.number(),
  title: z.string(),
  created_by: z.string().nullable().optional(),
  brief: z.object({ text: z.string(), version: z.number(), ...stamp() }).nullable(),
  brief_versions: z.array(
    z.object({
      version: z.number(),
      text: z.string().nullable(),
      set_by: z.string().nullable(),
      set_at: z.string().nullable(),
    })
  ),
  brief_points: z.array(briefPoint),
  roles: z.array(role),
  accounts: z.array(accountKind),
  authority: z.array(authority),
  // Lines of a loss figure someone else stated, exactly as stated (fraud plan U1B H).
  stated: z.array(statedLine).default([]),
  connections: z.array(z.object({ id: z.string(), rule_id: z.string(), summary: z.string(), ...stamp() })),
  tests: z.object({ tests: z.array(test), note: z.string() }),
  history: z.array(
    z.object({
      id: z.string(),
      part: z.string(),
      reason: z.string(),
      reason_kind: z.string().nullable().optional(),
      actor: z.string().nullable(),
      recorded_at: z.string().nullable(),
    })
  ),
})
)
export type Matter = z.infer<typeof matter>
const caseAccounts = lazySchema(() =>
  z.object({
  accounts: z.array(z.object({ id: z.string(), label: z.string() })),
  total: z.number(),
  shown: z.number(),
})
)
export const mattersResponse = lazySchema(() =>
  z.object({
    case_id: z.string(),
    matters: z.array(matter),
    choices: z.object({
      roles: z.record(z.string(), z.string()),
      account_kinds: z.record(z.string(), z.string()),
      authority_kinds: z.record(z.string(), z.string()),
      life_events: z.record(z.string(), z.string()),
      cadences: z.record(z.string(), z.string()),
    }),
    case_accounts: caseAccounts,
  })
)
export type MattersResponse = {
  case_id: string
  matters: Matter[]
  choices: Record<string, Record<string, string>>
  case_accounts: z.infer<typeof caseAccounts>
}
export const partiesResponse = lazySchema(() =>
  z.object({ case_id: z.string(), parties: z.array(z.object({ id: z.string(), name: z.string() })) })
)
export const matterResponse = lazySchema(() => matter)

const line = lazySchema(() =>
  z.object({
  id: z.string(),
  date: z.string().nullable(),
  amount_minor: z.number(),
  currency: z.string(),
  direction: z.string().nullable().optional(),
  description: z.string(),
  account_label: z.string().nullable().optional(),
  page: z.number().nullable().optional(),
  proof_class: z.string().nullable().optional(),
})
)
export type SuggestionLine = z.infer<typeof line>
const page = lazySchema(() =>
  z.object({
  source_document_id: z.string(),
  evidence_file_id: z.string().nullable().optional(),
  page: z.number(),
  text: z.string(),
  account_label: z.string(),
  period: z.string().optional(),
})
)
export type SuggestionPage = z.infer<typeof page>
const suggestion = lazySchema(() =>
  z.object({
  id: z.string(),
  rule_id: z.string(),
  rule: z.string(),
  status: z.enum(["open", "confirmed", "rejected", "gone"]),
  summary: z.string(),
  evidence: z.object({
    reasons: z.array(z.string()).default([]),
    lines: z.array(line).default([]),
    line_count: z.number().default(0),
    lines_shown: z.number().optional(),
    totals: z.record(z.string(), z.number()).default({}),
    pages: z.array(page).default([]),
    limitation: z.string().optional(),
    proposal: z
      .object({
        kind: z.string(),
        role: z.string().optional(),
        choices: z.array(z.string()).optional(),
      })
      .passthrough()
      .default({ kind: "connection" }),
  }),
  resolved_by: z.string().nullable().optional(),
  resolved_at: z.string().nullable().optional(),
  resolution_reason: z.string().nullable().optional(),
  matter_id: z.string().nullable().optional(),
})
)
export type Suggestion = z.infer<typeof suggestion>
export const suggestionsResponse = lazySchema(() =>
  z.object({
    suggestions: z.array(suggestion),
    counts: z.record(z.string(), z.number()),
    limitation: z.string(),
    build: z.object({ built_at: z.string().nullable(), payments: z.number(), note: z.string().nullable() }),
  })
)
export const filesResponse = lazySchema(() =>
  z.object({ files: z.array(z.object({ id: z.string(), name: z.string() })), total: z.number(), shown: z.number() })
)

export const mattersUrl = (caseId: string, path = "") =>
  `/api/financial/matters${path}?${new URLSearchParams({ case_id: caseId })}`

/** Integer minor units as the statement prints money (1234567 -> "12,345.67"); never a float sum. */
export function minorText(minor: number | null | undefined, currency?: string | null) {
  if (minor == null) return ""
  const negative = minor < 0
  const digits = String(Math.abs(Math.trunc(minor))).padStart(3, "0")
  const whole = digits.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, ",")
  return `${negative ? "-" : ""}${whole}.${digits.slice(-2)}${currency ? ` ${currency}` : ""}`
}

/** "12.34" or "1,200" typed by a person -> integer minor units, or null when it is not an amount. */
export function parseMinor(text: string): number | null {
  const clean = text.replace(/,/g, "").trim()
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null
  const [whole, part = ""] = clean.split(".")
  return Number(whole) * 100 + Number((part + "00").slice(0, 2))
}

export function dayText(iso: string | null | undefined) {
  if (!iso) return ""
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
}

const briefLine = lazySchema(() => line)
const briefMatch = lazySchema(() =>
  z.object({
    name: z.string(),
    party_id: z.string().nullable().optional(),
    accounts: z.array(z.string()),
    line_count: z.number(),
    totals: z.record(z.string(), z.number()),
    lines: z.array(briefLine),
  })
)
export type BriefMatch = z.infer<typeof briefMatch>
const briefItem = lazySchema(() =>
  z.object({
    id: z.string(),
    kind: z.enum(["owner", "trusted", "beneficiary", "date", "figure", "cannot_answer"]),
    quote: z.string(),
    name: z.string().optional(),
    described_as: z.string().nullable().optional(),
    what: z.string().nullable().optional(),
    date_text: z.string().optional(),
    role: z.enum(["access_start", "access_end", "as_of", "period", "event"]).nullable().optional(),
    exact_date: z.string().nullable().optional(),
    amount_minor: z.number().optional(),
    currency: z.string().nullable().optional(),
    question: z.string().optional(),
    why: z.string().nullable().optional(),
    topic: z.string().optional(),
    added_by: z.string().optional(),
    matches: z.array(briefMatch).optional(),
    decision: briefPoint.nullable().optional(),
  })
)
export type BriefItem = z.infer<typeof briefItem>
export const briefResponse = lazySchema(() =>
  z.object({
    matter_id: z.string(),
    revision: z.number(),
    brief: z.object({ text: z.string(), version: z.number(), ...stamp() }).nullable(),
    reading: z
      .object({
        id: z.string(),
        brief_version: z.number(),
        brief_text: z.string(),
        status: z.enum(["read", "failed"]),
        provider: z.string().nullable().optional(),
        model: z.string().nullable().optional(),
        items: z.array(briefItem),
        left_out: z.array(z.object({ item: z.string(), why: z.string() })),
        error: z.string().nullable().optional(),
        requested_by: z.string().nullable().optional(),
        created_at: z.string().nullable(),
        current: z.boolean(),
      })
      .nullable(),
    readings: z.number(),
    kind_labels: z.record(z.string(), z.string()),
    limitation: z.string(),
    cannot_answer_note: z.string(),
    matching_note: z.string().nullable().optional(),
  })
)
export type BriefResponse = z.infer<typeof briefResponse>
