import { describe, expect, it } from "vitest"
import type { PhoneSummary } from "@/features/phones/schemas"
import type { EvidenceJob } from "@/types/evidence.types"
import type { PhoneReport } from "./phone-reports"
import { followReading, phoneReportRow, phoneRowNeedsSomeone } from "./phone-report-row"

const report = (over: Partial<PhoneReport>): PhoneReport => ({
  id: "ext7", case_id: "c1", label: "PH7.zip", standing: "active", capture_state: "captured", record_count: 869, file_count: 3,
  created_at: null, captured_at: null, extracted_from: null, extracted_to: null, supersedes_id: null, superseded_at: null,
  superseded_reason: null, superseded_by: null, replaced_by_id: null, possible_same_device: [], engine_job_id: "job7",
  evidence_files: [{ evidence_file_id: "f1", name: "PH7.zip", first: true, same_file_in_case: null }], ...over,
})
const phone = (over: Partial<PhoneSummary>): PhoneSummary => ({
  extraction_id: "ext7", tag: "PH7", label: "Galaxy A14", person_label: null,
  owner: { identity_key: null, name: null, name_basis: "none", identifier: null, is_owner: true, owner_basis: null, case_names: [] },
  state: "ingested", standing: "active", capture_state: "captured", reconciliation: "exact", ...over,
} as PhoneSummary)
const job = { id: "job7", stage: "capturing", counts: { bytes_read: 356 * 1048576, bytes_total: 869 * 1048576, records: 412 } } as unknown as EvidenceJob

describe("A phone report's Evidence row (pd-list C)", () => {
  it("while the report is read it says Reading with megabytes and records so far, never '0 records'", () => {
    const row = phoneReportRow("f1", "c1", [report({ capture_state: "capturing", record_count: 0 })], [phone({ state: "capturing", capture_state: "capturing" })], [job], 0)!
    expect(row.state).toBe("reading")
    expect(row.detail).toMatch(/^356 of 869 MB/)
    expect(row.detail).toContain("412 records so far")
    expect(row.detail).not.toContain("0 records")
    expect(phoneRowNeedsSomeone(row)).toBe(false)
  })
  it("once read it is Ready, with its records, and opening it goes to the phone in Phones", () => {
    const row = phoneReportRow("f1", "c1", [report({})], [phone({})], [])!
    expect(row).toMatchObject({ state: "ready", detail: "869 records · counts match the report", open: { label: "Open PH7 in Phones", href: "/cases/c1/phones/ext7" } })
  })
  it("a partly read report says so, without a count of what is missing, and needs someone", () => {
    const row = phoneReportRow("f1", "c1", [report({ capture_state: "captured_incomplete" })], [phone({ state: "partial", capture_state: "captured_incomplete" })], [])!
    expect(row.state).toBe("partly")
    expect(row.open.label).toBe("See what is missing")
    expect(row.detail).toContain("reading stopped part way")
    expect(phoneRowNeedsSomeone(row)).toBe(true)
  })
  it("a report that could not be read says why and needs someone", () => {
    const row = phoneReportRow("f1", "c1", [report({ capture_state: "failed", failure: { message: "The report's main file is not in the upload." } })], [phone({ state: "failed" })], [])!
    expect(row).toMatchObject({ state: "failed", detail: "The report's main file is not in the upload." })
    expect(phoneRowNeedsSomeone(row)).toBe(true)
  })
  it("a second upload of the same report is a Copy naming the first, and a file also in another case names it", () => {
    const files = [
      { evidence_file_id: "f1", name: "PH7.zip", first: true, same_file_in_case: { case_id: "c9", title: "Demo 2" } },
      { evidence_file_id: "f2", name: "PH7 (1).zip", first: false, same_file_in_case: null },
    ]
    const copy = phoneReportRow("f2", "c1", [report({ evidence_files: files })], [phone({})], [])!
    expect(copy.state).toBe("copy")
    expect(copy.detail).toBe("Same report as PH7 · owner not known (PH7.zip), already in this case. Not read twice.")
    expect(copy.open).toEqual({ label: "Open PH7", href: "/cases/c1/phones/ext7" })
    expect(phoneReportRow("f1", "c1", [report({ evidence_files: files })], [phone({})], [])!.elsewhere).toBe("The same file is also in the case “Demo 2”.")
    const hidden = [{ ...files[0], same_file_in_case: { case_id: "c9", title: null } }]
    expect(phoneReportRow("f1", "c1", [report({ evidence_files: hidden })], [phone({})], [])!.elsewhere).toBe("The same file is also in another case you cannot open.")
  })
  it("a file that holds no phone report gets no phone row", () => {
    expect(phoneReportRow("other", "c1", [report({})], [phone({})], [])).toBeNull()
  })
})

describe("followReading (pd-list C)", () => {
  it("keeps asking for the phones after the report's capture ends, until the phone says it is read", () => {
    const sum = (state: string, extraction_id = "ext7") => ({ extraction_id, state, standing: "active", capture_state: "captured" }) as unknown as PhoneSummary
    expect(followReading([{ capture_state: "capturing" }], [])).toBe(true)
    expect(followReading([{ capture_state: "captured" }], [sum("interpreting")])).toBe(true)
    expect(followReading([{ capture_state: "captured" }], [sum("ingested")])).toBe(false)
    expect(followReading([{ capture_state: "captured" }], [sum("ingested", "other")], "ext7")).toBe(true)
    expect(followReading([{ capture_state: "captured" }], [sum("ingested")], "ext7")).toBe(false)
  })
})

describe("a report just starting to read (pd-list C, README check 3)", () => {
  it("never says 0 records while the report is being read", () => {
    const r = phoneReportRow("f1", "c1", [report({ capture_state: "capturing", record_count: null, engine_job_id: "j0" })], [], [{ id: "j0", stage: "capturing", counts: { bytes_read: 0, bytes_total: 869 * 1048576, records: 0, files: 0 } } as unknown as EvidenceJob], 0)
    expect(r?.state).toBe("reading")
    expect(r?.detail).not.toMatch(/(^|[^\d,])0 records/)
  })
})
