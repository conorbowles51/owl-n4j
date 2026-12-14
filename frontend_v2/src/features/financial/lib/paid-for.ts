import { z } from "zod"
import { lazySchema } from "@/lib/lazy-schema"

/** Paid for the trusted person (backend services/financial/paid_for.py, fraud plan U4). */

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
export type PaidForLine = z.infer<typeof line>

export const PAID_FOR_KINDS = ["bill_moved", "card_bill", "place", "one_off", "same_payee"] as const
export type PaidForKind = (typeof PAID_FOR_KINDS)[number]

const lead = lazySchema(() =>
  z.object({
    id: z.string(),
    group_key: z.string(),
    kind: z.enum(PAID_FOR_KINDS),
    label: z.string(),
    title: z.string(),
    detail: z.string(),
    lines: z.array(line),
    line_count: z.number(),
    totals: z.record(z.string(), z.number()),
    total_text: z.string(),
    not_counted_lines: z.number().default(0),
    not_counted_why: z.string().nullable().optional(),
    his_lines: z.array(line).default([]),
    first_date: z.string().nullable().optional(),
    also: z.array(z.enum(PAID_FOR_KINDS)).default([]),
    limitation: z.string(),
    merchants: z
      .array(
        z.object({
          name: z.string(),
          town: z.string(),
          lines: z.number(),
          first_date: z.string().nullable().optional(),
          his_account_pays: z.boolean(),
        })
      )
      .optional(),
  })
)
export type PaidForLead = z.infer<typeof lead>

export const paidForResponse = lazySchema(() =>
  z.object({
    him: z.string(),
    owner_money: z.string(),
    owner_accounts: z.array(z.object({ id: z.string(), label: z.string(), shared: z.boolean() })),
    trusted_accounts: z.array(z.object({ id: z.string(), label: z.string() })),
    leads: z.array(lead),
    checks: z.array(
      z.object({
        key: z.enum(PAID_FOR_KINDS),
        label: z.string(),
        ran: z.boolean(),
        why: z.string().nullable(),
        leads: z.number(),
      })
    ),
    missing: z.array(z.string()),
    limitation: z.string(),
    reference_date: z.string().nullable(),
    reference_basis: z.string().nullable(),
    places_before: z
      .array(z.object({ name: z.string(), first_date: z.string().nullable().optional(), lines: z.number() }))
      .default([]),
    totals: z.record(z.string(), z.number()).default({}),
    total_text: z.string().default(""),
    line_count: z.number().default(0),
  })
)
export type PaidForResponse = z.infer<typeof paidForResponse>

/** Which checks each step shows: money paid for him in Follow the money; what is new after the date in What changed. */
export const PART_KINDS: Record<"money" | "changed", readonly PaidForKind[]> = {
  money: ["bill_moved", "card_bill", "same_payee"],
  changed: ["place", "one_off"],
}

export const matterIdsResponse = lazySchema(() =>
  z.object({ matters: z.array(z.object({ id: z.string(), title: z.string().nullable().optional() })) })
)

export const paidForUrl = (caseId: string, matterId: string) =>
  `/api/financial/matters/${encodeURIComponent(matterId)}/paid-for?${new URLSearchParams({ case_id: caseId })}`
