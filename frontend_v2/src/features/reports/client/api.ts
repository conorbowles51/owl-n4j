import { fetchAPI } from "@/lib/api-client"
import { parseRecordHref, recordPath } from "@/lib/record-links"
import type { PrivilegeMarking } from "@/features/cases/snapshots-api"

export type SectionKind = "timeline" | "entities" | "dossiers" | "findings" | "theories" | "notes" | "evidence"
export type ItemType = "timeline_event" | "graph_entity" | "dossier" | "entry" | "evidence"

export const SECTION_TITLES: Record<SectionKind, string> = {
  timeline: "Timeline entries",
  entities: "People and other entities",
  dossiers: "Dossiers",
  findings: "Findings",
  theories: "Theories",
  notes: "Notes",
  evidence: "Evidence summaries",
}

export interface ReportItem { type: ItemType; id: string; label: string; added_by?: string; added_at?: string }
export interface ReportSection { kind: SectionKind; items: ReportItem[] }
export interface ItemSource { href: string | null; words: string; ok?: boolean }
export interface ResolvedItem extends ReportItem {
  heading: string
  meta: string
  sources: ItemSource[]
  model_written: boolean
  missing: string | null
}
export interface ClientReport {
  id: string
  case_id: string
  title: string
  client_name: string
  privilege_marking: PrivilegeMarking
  sections: ReportSection[]
  item_count: number
  version: number
  created_by: string
  updated_by: string
  updated_at: string | null
  resolved?: { kind: SectionKind; title: string; items: ResolvedItem[] }[]
}
export interface ReportOption { type: ItemType; id: string; label: string; detail: string }

const base = (caseId: string) => `/api/cases/${encodeURIComponent(caseId)}/client-reports`

export const clientReportsAPI = {
  list: (caseId: string) => fetchAPI<{ reports: ClientReport[] }>(base(caseId)),
  create: (caseId: string, title?: string) =>
    fetchAPI<ClientReport>(base(caseId), { method: "POST", body: { title: title ?? null } }),
  get: (caseId: string, id: string) => fetchAPI<ClientReport>(`${base(caseId)}/${encodeURIComponent(id)}?resolved=true`),
  update: (caseId: string, id: string, body: Partial<Pick<ClientReport, "title" | "client_name" | "privilege_marking" | "sections">> & { expected_version: number }) =>
    fetchAPI<ClientReport>(`${base(caseId)}/${encodeURIComponent(id)}`, { method: "PATCH", body }),
  remove: (caseId: string, id: string) => fetchAPI<void>(`${base(caseId)}/${encodeURIComponent(id)}`, { method: "DELETE" }),
  addItem: (caseId: string, type: ItemType, id: string, reportId?: string) =>
    fetchAPI<{ report: ClientReport; added: boolean; section: SectionKind; label: string }>(`${base(caseId)}/items`, {
      method: "POST", body: { type, id, report_id: reportId ?? null },
    }),
  options: (caseId: string, kind: SectionKind, q: string) =>
    fetchAPI<{ options: ReportOption[] }>(`${base(caseId)}/options?${new URLSearchParams({ kind, q })}`),
}

/** Downloads the report as a PDF or Word file; returns the file name. */
export async function downloadClientReport(caseId: string, id: string, format: "pdf" | "docx") {
  const response = await fetch(`${base(caseId)}/${encodeURIComponent(id)}/export?format=${format}`, {
    method: "POST", credentials: "include",
  })
  if (!response.ok) {
    const detail = await response.json().then((b) => b?.detail).catch(() => null)
    throw new Error(typeof detail === "string" ? detail : `The report was not made (${response.status}). Try again.`)
  }
  const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")
  const filename = match?.[1] ?? `client-report.${format}`
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  return filename
}

/** Moves one entry of a list up or down; the list is returned unchanged at either end. */
export function move<T>(list: T[], index: number, delta: -1 | 1): T[] {
  const target = index + delta
  if (target < 0 || target >= list.length) return list
  const next = [...list]
  ;[next[index], next[target]] = [next[target], next[index]]
  return next
}

/** Where a source opens in Loupe: a file at its page, a payment in the ledger, a phone record in its conversation. */
export function sourcePath(caseId: string, href: string | null): string | null {
  if (!href) return null
  const c = `/cases/${encodeURIComponent(caseId)}`
  const doc = /^doc:\/\/([0-9a-f-]{36})(?:\/(\d+))?$/i.exec(href)
  if (doc) return `${c}/evidence?${new URLSearchParams({ file: doc[1], ...(doc[2] ? { page: doc[2] } : {}) })}`
  const txn = /^txn:\/\/([0-9a-f-]{36})$/i.exec(href)
  if (txn) return `${c}/financial?${new URLSearchParams({ view: "transactions", payment: txn[1] })}`
  const rec = parseRecordHref(href)
  if (rec) return recordPath(caseId, rec.recordUid, rec.fieldPath)
  return null
}
