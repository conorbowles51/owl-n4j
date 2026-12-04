import { readStatusOf } from "@/features/phones/common/read-status"
import { phoneTagText } from "@/features/phones/common/phone-tag"
import { addHref, completeHref, phoneHref, phonesHref } from "@/features/phones/home/phone-hrefs"
import { reportProgress } from "@/features/phones/home/report-progress"
import type { PhoneSummary } from "@/features/phones/schemas"
import type { EvidenceJob } from "@/types/evidence.types"
import type { PhoneReport } from "./phone-reports"

/**
 * A phone report's row in Evidence (pd-list C; design AddPhone, right side). The row says what is happening in words
 * (Reading, Ready, Partly read, Copy, Could not be read) and opening it goes to the phone in Phones, never to a
 * download. The words come from the report's reading and its live job, never from the file's own status or entity
 * count: the file says "processed" with 0 records while the report is still being read.
 */
export type PhoneRowState = "reading" | "ready" | "partly" | "copy" | "failed" | "waiting"

export const PHONE_ROW_WORDS: Record<PhoneRowState, string> = {
  reading: "Reading",
  ready: "Ready",
  partly: "Partly read",
  copy: "Copy",
  failed: "Could not be read",
  waiting: "Waiting to be read",
}

export interface PhoneReportRow {
  state: PhoneRowState
  /** "356 of 869 MB · about 6 min left", "48,600 records · counts match the report" */
  detail: string
  /** Where opening the row goes, and the words of that action. */
  open: { label: string; href: string }
  /** The same file is also in another case: said in words, with the case named when the person can view it. */
  elsewhere: string | null
  /** The phone's tag, "PH7". */
  tag: string | null
  extractionId: string
}

const n = (x: number) => x.toLocaleString("en-US")

export function phoneReportRow(fileId: string, caseId: string, reports: PhoneReport[] | undefined, phones: PhoneSummary[] | undefined,
  jobs: EvidenceJob[] | undefined, now = Date.now()): PhoneReportRow | null {
  const report = reports?.find((r) => r.evidence_files?.some((f) => f.evidence_file_id === fileId))
  if (!report) return null
  const entry = report.evidence_files!.find((f) => f.evidence_file_id === fileId)!
  const phone = phones?.find((p) => p.extraction_id === report.id)
  const tag = phone?.tag ?? null
  const name = tag ? phoneTagText(tag, phone?.owner?.name ?? phone?.person_label ?? null, !phone?.owner?.name || phone?.owner?.owner_basis === "manual") : "this phone"
  const elsewhere = entry.same_file_in_case
    ? `The same file is also in ${entry.same_file_in_case.title ? `the case “${entry.same_file_in_case.title}”` : "another case you cannot open"}.`
    : null
  const toPhone = { label: tag ? `Open ${tag} in Phones` : "Open in Phones", href: phoneHref(caseId, report.id) }
  const base = { elsewhere, tag, extractionId: report.id }
  if (!entry.first) {
    const first = report.evidence_files!.find((f) => f.first)
    return {
      ...base, state: "copy",
      detail: `Same report as ${name}${first ? ` (${first.name})` : ""}, already in this case. Not read twice.`,
      open: { label: tag ? `Open ${tag}` : "Open the phone", href: phoneHref(caseId, report.id) },
    }
  }
  if (report.capture_state === "failed") {
    return { ...base, state: "failed", detail: report.failure?.message ?? "Loupe stopped reading this report. Nothing from it is in Loupe.", open: { label: "See why", href: addHref(caseId, report.id) } }
  }
  const status = phone ? readStatusOf(phone) : readStatusOf({ state: report.capture_state === "captured" ? "ingested" : report.capture_state === "captured_incomplete" ? "partial" : "capturing", standing: report.standing, capture_state: report.capture_state })
  if (status === "reading") {
    const job = report.engine_job_id ? jobs?.find((j) => j.id === report.engine_job_id) : undefined
    const progress = reportProgress(job, now)
    const records = progress?.records != null ? ` · ${n(progress.records)} records so far` : ""
    return { ...base, state: "reading", detail: `${progress?.words ?? "Starting"}${records}`, open: { label: tag ? `Open ${tag} in Phones` : "Open Phones", href: phonesHref(caseId) } }
  }
  if (status === "not_read") return { ...base, state: "waiting", detail: "Nothing from this report is in Loupe yet.", open: toPhone }
  const records = report.record_count != null ? `${n(report.record_count)} ${report.record_count === 1 ? "record" : "records"}` : null
  if (status === "partly") {
    const why = report.capture_state === "reconciliation_failed" || phone?.reconciliation === "failed"
      ? "read to the end, but some counts differ from the report"
      : "reading stopped part way; what follows that point is not in Loupe"
    return { ...base, state: "partly", detail: [records, why].filter(Boolean).join(" · "), open: { label: "See what is missing", href: completeHref(caseId, report.id) } }
  }
  const check = status === "full" ? "counts match the report" : "counts not compared with the report yet"
  return { ...base, state: "ready", detail: [records, check].filter(Boolean).join(" · "), open: toPhone }
}

/** True when a phone report needs someone: the Evidence list then never says "Nothing for you to do". */
export function phoneRowNeedsSomeone(row: PhoneReportRow | null): boolean {
  return !!row && (row.state === "failed" || row.state === "partly")
}

const REPORT_DONE = ["captured", "captured_incomplete", "failed", "reconciliation_failed"]

/**
 * True while a screen must keep asking for the case's phones: a report is still being captured, a phone in the list
 * still says it is being read (the report's capture ends before its records are sorted into messages, calls and
 * places), or the phone being watched is not in the list yet. Deciding from the reports alone left the phone's last
 * answer, "Reading", on screen for good.
 */
export function followReading(reports: Pick<PhoneReport, "capture_state">[] | undefined, phones: PhoneSummary[] | undefined, watching?: string): boolean {
  if (reports?.some((r) => !REPORT_DONE.includes(r.capture_state))) return true
  if (phones?.some((p) => readStatusOf(p) === "reading")) return true
  return !!watching && !!phones && !phones.some((p) => p.extraction_id === watching)
}
