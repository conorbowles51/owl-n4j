import { z } from "zod"
import { fetchAPI } from "@/lib/api-client"
import { lazySchema } from "@/lib/lazy-schema"

const CountsSchema = () => z.array(z.object({
  key: z.string(), words: z.string(), count: z.number(), link: z.string(),
  group: z.string().optional(), part: z.boolean().optional(), apart: z.boolean().optional(), note: z.string().optional(),
}))
const CountsReply = lazySchema(() => z.object({ counts: CountsSchema() }))

/** A phone's overview (lx-phoneopen): its name, whose it is with the clues, the device and extraction, and counts. */
export const OverviewSchema = lazySchema(() => z.object({
  extraction_id: z.string(),
  standing: z.string(),
  state: z.string(),
  reconciliation: z.string().nullable(),
  reading_progress: z.number().nullable(),
  times_without_zone: z.number().optional(),
  name: z.object({ label: z.string().nullable(), set_by_person: z.boolean(), by: z.string().nullable(), at: z.string().nullable(), report_label: z.string().nullable().optional() }),
  owner: z.object({
    set_by_person: z.object({ name: z.string().nullable(), number: z.string().nullable(), by: z.string().nullable(), at: z.string().nullable(), reason: z.string().nullable() }).nullable(),
    suggested: z.object({ name: z.string(), words: z.string() }).nullable(),
    suggested_number: z.object({ identity_key: z.string(), text: z.string(), words: z.string() }).nullable(),
  }),
  clues: z.object({
    accounts: z.array(z.object({ what: z.string(), value: z.string(), where: z.string() })),
    accounts_total: z.number(),
    /** Entries the phone's apps saved in its keychain (keys, tokens, saved Wi-Fi and device names), folded apart. */
    app_entries: z.array(z.string()).optional(),
    app_entries_total: z.number().optional(),
    device_names: z.array(z.object({ what: z.string(), value: z.string() })),
    numbers: z.array(z.string()),
    imei: z.array(z.string()),
    file_name: z.string().nullable(),
  }),
  device: z.object({
    make: z.string().nullable(), model: z.string().nullable(), os: z.string().nullable(),
    extraction_types: z.array(z.string()), extraction_start: z.string().nullable(), extraction_month: z.string().nullable(),
    tool: z.array(z.string()), report_file: z.string().nullable(), received_as: z.string().nullable(),
  }),
  folder: z.string().nullable(),
  uploaded_from: z.string().nullable().optional(),
  counts: CountsSchema().nullable(),
}))
export type Overview = z.infer<typeof OverviewSchema>
export type Counts = z.infer<ReturnType<typeof CountsSchema>>

/** The overview without its counts: answers at once; the counts come from getOverviewCounts. */
export async function getOverview(caseId: string, extraction: string) {
  return OverviewSchema.parse(await fetchAPI(`/api/phones/${encodeURIComponent(extraction)}/overview?case_id=${encodeURIComponent(caseId)}&counts=false`, { read: true }))
}

/** Counts by kind: seconds on a large phone the first time it is opened, so read apart from the overview. */
export async function getOverviewCounts(caseId: string, extraction: string) {
  return CountsReply.parse(await fetchAPI(`/api/phones/${encodeURIComponent(extraction)}/overview/counts?case_id=${encodeURIComponent(caseId)}`, { read: true })).counts
}

/** Name a phone in one step; the reason is optional (the record says when none was given). */
export async function renamePhone(caseId: string, extraction: string, label: string, reason = "") {
  return fetchAPI<{ decision_id: string; label: string; before: string | null }>(`/api/phones/${encodeURIComponent(extraction)}/label`, {
    method: "POST",
    body: { case_id: caseId, label, reason },
  })
}

/** Set whose phone this is: a name, a number the phone shows, or both, with the person's reason. */
export async function setPhoneOwner(caseId: string, extraction: string, owner: { name?: string; identityKey?: string }, reason: string) {
  return fetchAPI<{ decision_id: string; owner_identity_keys: string[]; owner_name: string | null }>(`/api/phones/${encodeURIComponent(extraction)}/owner`, {
    method: "POST",
    body: { case_id: caseId, ...(owner.name ? { owner_name: owner.name } : {}), ...(owner.identityKey ? { identity_key: owner.identityKey } : {}), reason },
  })
}

/** Where the report sits: its folder in Evidence, else the folders it was uploaded from, else the top level. */
export function folderWords(o: Pick<Overview, "folder" | "uploaded_from">): string {
  if (o.folder) return o.folder
  if (o.uploaded_from) return `Uploaded from ${o.uploaded_from}; not in a folder in Evidence`
  return "Not in a folder in Evidence"
}

/** The plain completeness sentence until lx-phonecheck's line is in this build: what the read report says of itself. */
export function readWords(o: Pick<Overview, "state" | "reconciliation" | "reading_progress">): string {
  if (o.state === "partial") return "Only part of this report could be read. Some records may be missing: compare the counts with Cellebrite Reader before relying on them."
  if (o.state !== "ingested") return o.reading_progress != null ? `Still being read: ${Math.round(o.reading_progress * 100)}% done. Counts will grow.` : "Still being read. Counts will grow."
  if (o.reconciliation === "exact") return "Read in full, and every part matches the report's own counts."
  if (o.reconciliation === "failed") return "Read in full, but part of the report does not match its own counts. The full summary lists the differences."
  return "Read in full. The report's own counts have not been compared yet."
}

/** Times written with no offset wait for an investigator to choose a zone on Set up (null when none). */
export function zoneWaitWords(count: number | undefined): string | null {
  if (!count) return null
  const n = count.toLocaleString("en-US")
  return count === 1
    ? "1 time on this phone was written with no time zone, so it has no place in time until you choose the zone the phone was in."
    : `${n} times on this phone were written with no time zone, so they have no place in time until you choose the zone the phone was in.`
}
