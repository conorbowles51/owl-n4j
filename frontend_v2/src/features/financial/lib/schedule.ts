import { useQuery } from "@tanstack/react-query"
import { z } from "zod"
import { fetchAPI } from "@/lib/api-client"
import { lazySchema } from "@/lib/lazy-schema"
import { mattersUrl } from "./matters"

/** The schedule of The total (backend services/financial/schedule.py): payments marked unexplained, each sum counted
 * once where it left the owner's money. Amounts are integer minor units. */
const totals = lazySchema(() => z.record(z.string(), z.number()))
const decision = lazySchema(() =>
  z
    .object({ reason: z.string(), set_by: z.string(), label: z.string().optional(), lines_changed: z.boolean().optional() })
    .nullable()
    .optional()
)
const statementLine = lazySchema(() =>
  z.object({
    id: z.string(),
    date: z.string().nullable(),
    amount_minor: z.number(),
    currency: z.string(),
    direction: z.string().nullable(),
    description: z.string(),
    account_label: z.string().nullable().optional(),
    proof_class: z.string().nullable().optional(),
    counted_minor: z.number().optional(),
    why: z.string().nullable().optional(),
    in_line: z.number().nullable().optional(),
    decision,
  })
)
const scheduleLine = lazySchema(() =>
  z.object({
    number: z.number(),
    section: z.string(),
    title: z.string(),
    note: z.string().nullable().optional(),
    doubt: z.string().optional(),
    count: z.number(),
    counted: totals,
    p3: z.object({ count: z.number(), totals }),
    reasons: z.array(z.object({ reason: z.string(), set_by: z.string(), payments: z.number() })),
    first_date: z.string().nullable(),
    last_date: z.string().nullable(),
    changed: z.number(),
    ids: z.array(z.string()),
    shown: z.number(),
    payments: z.array(statementLine),
  })
)
const marked = lazySchema(() => z.object({ payments: z.number(), marked: z.number(), totals }))

export const scheduleResponse = lazySchema(() =>
  z.object({
    title: z.string(),
    authorised: z.string(),
    rule: z.string(),
    coverage: z.string(),
    ready: z.boolean(),
    sections: z.array(z.object({ key: z.string(), label: z.string() })),
    lines: z.array(scheduleLine),
    total: totals,
    p3: z.object({ count: z.number(), totals }),
    corrected_hold: z.object({ count: z.number(), totals, words: z.string() }).nullable().optional(),
    payments: z.number(),
    marked: z.number(),
    left_owner: totals,
    arrived: totals,
    not_added: z.array(statementLine),
    not_added_count: z.number(),
    put_back: z.object({ count: z.number(), totals, lines: z.array(statementLine) }),
    explained: marked,
    needs_record: marked,
    pooled: z.array(
      z.object({
        account_id: z.string(),
        label: z.string(),
        currency: z.string().nullable(),
        owners: z.array(z.string()),
        payments_minor: z.number(),
        put_back_minor: z.number(),
        short_minor: z.number(),
        date: z.string(),
        agrees: z.boolean(),
        words: z.string(),
      })
    ),
    pooled_words: z.string().nullable().optional(),
  })
)
export const foundResponse = lazySchema(() => z.object({ total: z.number(), offset: z.number(), payments: z.array(statementLine) }))

export type Schedule = z.infer<typeof scheduleResponse>
export type ScheduleLine = Schedule["lines"][number]
export type StatementLine = z.infer<typeof statementLine>

export const scheduleUrl = (caseId: string, matterId: string, rest = "") => mattersUrl(caseId, `/${matterId}/schedule${rest}`)

/** Under the leads' key, so a decision made in Review refreshes the schedule too. */
export const scheduleKey = (caseId: string, matterId: string) => ["financial-leads", caseId, matterId, "schedule"]

export function useSchedule(caseId: string, matterId: string, revision?: number) {
  return useQuery({
    queryKey: [...scheduleKey(caseId, matterId), revision ?? 0],
    queryFn: async () => scheduleResponse.parse(await fetchAPI(scheduleUrl(caseId, matterId), { timeout: 240000 })) as Schedule,
  })
}
