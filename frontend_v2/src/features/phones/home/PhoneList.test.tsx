import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import type { PhoneSummary } from "../schemas"
import { tagPhone } from "../common/phone-tag"
import type { PhoneFactsCompleteness, PhoneFactsCounts, PhoneFactsOwner, PhoneFactsShape } from "../common/facts"
import { coversWords, holdsWords, needsYou, ownerCell, readNote, type PhoneRowInput } from "./phones-table-words"
import { reportProgress } from "./report-progress"

const data = vi.hoisted(() => ({ facts: {} as Record<string, unknown>, reports: [] as unknown[], jobs: [] as unknown[], role: "viewer", posted: [] as unknown[] }))
vi.mock("@/lib/api-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/api-client")>()),
  fetchAPI: vi.fn(async (url: string, init?: { body?: unknown }) => {
    if (url.endsWith("/label")) { data.posted.push([url, init?.body]); return { decision_id: "d", label: "x", before: null } }
    const m = url.match(/\/api\/phones\/([^/]+)\/facts\/(\w+)/)
    if (m) return data.facts[`${m[1]}:${m[2]}`]
    if (url.startsWith("/api/phone-extractions")) return data.reports
    throw new Error(`unexpected ${url}`)
  }),
}))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: data.role } }) }))
vi.mock("@/features/evidence/hooks/use-jobs", () => ({ useJobs: () => ({ data: data.jobs }) }))
vi.mock("../common/PhonePageHeader", () => ({ PhonePageHeader: () => <div data-testid="header">Evidence / Phones · Times in</div> }))
vi.mock("../common/use-view-zone", () => ({ useViewZone: () => ({ zone: "UTC", caseZone: "UTC", own: null }) }))
vi.mock("../phones-query", () => ({ phonesQuery: (c: string) => ({ queryKey: ["phones", c], queryFn: async () => ({ phones: [] }) }) }))

import { PhoneList } from "./PhoneList"

const personOwner = (name: string | null, basis: string | null) => ({ identity_key: null, name, name_basis: "name_in_record" as const, identifier: null, is_owner: true, owner_basis: basis, case_names: [] })
const phone = (n: number, over: Partial<PhoneSummary> = {}): PhoneSummary => ({
  extraction_id: `p${n}`, label: `Phone ${n} · May 2024 extraction`, tag: `PH${n}`, tag_number: n, person_label: null,
  owner: personOwner(null, null), device: { manufacturer: "Samsung", model: "Galaxy A14", os: "Android", extraction_start: "05/21/2024 09:30:00 AM +00:00" },
  state: "ingested", standing: "active", ingest_progress: null, device_zone: null, device_zone_basis: null, report_version: null, form: null,
  report_filename: null, ingested_at: null, counts: { messages: 1, calls: 1, emails: 0, locations: 0, files: 0, timeline_entries: 0 },
  capture_state: "captured", reconciliation: "exact", ...over,
} as PhoneSummary)
const tile = (key: string, count: number) => ({ key, label: key, count, link: null, list: null, parts: [], overlap: 0 })
const counts = (m: number, c: number, p: number, pl: number): PhoneFactsCounts => ({ extraction_id: "x", state: "ingested", tiles: [tile("messages", m), tile("calls", c), tile("pictures_video", p), tile("places", pl)] })
const owner = (over: Partial<PhoneFactsOwner>): PhoneFactsOwner => ({ extraction_id: "x", confirmed: null, suggested: null, suggested_number: null, suggested_words: null, clues: [], clues_total: 0, set_link: "", state: "ingested", ...over })
const shape = (a: string | null, b: string | null) => ({ extraction_id: "x", zone: { name: "UTC", label: "UTC", basis: "case_setting", note: null }, total: 1, no_time: 0, first_day: a, last_day: b }) as PhoneFactsShape
const stopped: PhoneFactsCompleteness = { extraction_id: "x", whole: false, line: "Not complete", records_report: 2441, records_kept: 2441, differences: 0, state: "partial",
  stop: { line: 632, words: "Reading stopped at line 632.", records_read: 2441, last_read_instant: "2024-06-15T05:55:19Z", last_read_day: "Saturday, June 15, 2024", extracted: "Saturday, June 15, 2024", missing_words: "Everything after that point is not in Loupe.", means: "Until it is read again, finding nothing on this phone after Saturday, June 15, 2024 does not mean nothing happened." } }

describe("Phones list words (pd-list A)", () => {
  it("says who confirmed an owner, marks Loupe's suggestion as one, and says when nobody is known", () => {
    expect(ownerCell(owner({ confirmed: { name: "Priya Halloran", number: null, by: "Neil Byrne", on: "Tuesday, December 1, 2026", reason: null } }), "full"))
      .toEqual({ name: "Priya Halloran", state: "Confirmed by Neil Byrne, Dec 1, 2026", tone: "confirmed" })
    expect(ownerCell(owner({ suggested: { name: "Rafa Quintero", words: "" }, clues_total: 3 }), "full"))
      .toEqual({ name: "Rafa Quintero?", state: "Suggested by Loupe from 3 clues · not confirmed", tone: "suggested" })
    expect(ownerCell(owner({ clues_total: 1 }), "full")?.state).toBe("1 clue, not enough to suggest anyone")
    expect(ownerCell(undefined, "reading")).toEqual({ name: "Not known yet", state: "Loupe looks for clues once it has read the report", tone: "none" })
  })
  it("reads what a phone holds and covers from its facts, and says 'so far' for a partly read one", () => {
    expect(holdsWords(counts(1284, 212, 3940, 2980), "full")).toBe("1,284 messages · 212 calls · 3,940 pictures and videos · 2,980 places")
    expect(holdsWords(counts(212, 1, 1, 0), "partly")).toBe("212 messages · 1 call · 1 picture or video · no places in the report, so far")
    expect(coversWords(shape("2024-01-01", "2024-05-20"), "full")).toBe("Jan 1 to May 20, 2024")
    expect(coversWords(undefined, "reading")).toBe("Known when read")
    expect(coversWords(shape(null, null), "full")).toBe("No dated records")
  })
  it("never gives a count of what a partly read report is missing", () => {
    expect(readNote("partly", stopped, null)).toBe("Stopped part way, after 2,441 records")
    expect(readNote("full", undefined, null)).toBe("Counts match the report")
  })
  it("Needs you names each phone with its action: partly read, owners not confirmed, still reading", () => {
    const row = (n: number, over: Partial<PhoneRowInput>): PhoneRowInput => ({ phone: tagPhone(phone(n), n - 1), summary: phone(n), progress: null, ...over })
    const items = needsYou([
      row(1, { owner: owner({ confirmed: { name: "A", number: null, by: "N", on: null, reason: null } }) }),
      row(2, { summary: phone(2, { state: "partial", capture_state: "captured_incomplete" }), completeness: stopped, owner: owner({ confirmed: { name: "B", number: null, by: "N", on: null, reason: null } }) }),
      row(4, { owner: owner({ suggested: { name: "R", words: "" } }) }),
      row(5, { owner: owner({}) }),
      row(7, { summary: phone(7, { state: "capturing", capture_state: "capturing" }), progress: { words: "356 of 869 MB · about 6 min left", done: 356, total: 869, unit: "MB", left: "about 6 min left", records: null, files: null, stage: "capturing" } }),
    ], { complete: (e) => `/complete/${e}`, setUp: (e) => `/set-up${e ? `?phone=${e}` : ""}`, watch: (e) => `/add?report=${e}` })
    expect(items.map((i) => [i.head, i.action, i.href])).toEqual([
      ["PH2 was only partly read.", "See what is missing", "/complete/p2"],
      ["2 phones have no confirmed owner:", "Decide whose they are", "/set-up"],
      ["PH7 is being read:", "Watch it", "/add?report=p7"],
    ])
    expect(items[0].body).toContain("does not mean nothing happened")
    expect(items[0].body).not.toMatch(/\d+ records? (are )?missing/)
    expect(items[1].body).toBe("PH4 and PH5. Loupe has a suggestion for 1 of them.")
    expect(items[2].body).toBe("356 of 869 MB · about 6 min left so far. Its counts fill in as it reads.")
  })
  it("reads progress in megabytes from the reading's own job", () => {
    const p = reportProgress({ id: "j", stage: "capturing", counts: { bytes_read: 356 * 1048576, bytes_total: 869 * 1048576, records: 21400 } } as never, 0)
    expect(p).toMatchObject({ done: 356, total: 869, unit: "MB", records: 21400 })
    expect(p?.words.startsWith("356 of 869 MB")).toBe(true)
  })
})

function Where() { const l = useLocation(); return <p data-testid="at">{l.pathname}{l.search}</p> }

describe("Phones list (pd-list A)", () => {
  it("a row never names its phone by another phone's tag: a report that calls its device 'Phone PH2' reads without it under PH9", async () => {
    const ph9 = phone(9, { label: "Phone PH2 · June 2024 extraction (report 1 of 2)", device: { manufacturer: null, model: "Phone PH2", os: null, extraction_start: null } } as Partial<PhoneSummary>)
    const ph2 = phone(2, { label: "Phone PH2 · May 2024 extraction", device: { manufacturer: null, model: "Phone PH2", os: null, extraction_start: null } } as Partial<PhoneSummary>)
    data.reports = []
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider><MemoryRouter initialEntries={["/cases/c1/phones"]}><Routes><Route path="*" element={<PhoneList caseId="c1" phones={[ph2, ph9]} />} /></Routes></MemoryRouter></TooltipProvider>
      </QueryClientProvider>,
    )
    const row9 = screen.getByTestId("phones-table").querySelector('[data-phone-row="p9"]')!
    expect(within(row9 as HTMLElement).getByRole("link", { name: "June 2024 extraction (report 1 of 2)" })).toBeInTheDocument()
    expect(row9.textContent).toContain("device named “Phone PH2” in the report")
    const row2 = screen.getByTestId("phones-table").querySelector('[data-phone-row="p2"]')!
    expect(within(row2 as HTMLElement).getByRole("link", { name: "Phone PH2 · May 2024 extraction" })).toBeInTheDocument()
    expect(row2.textContent).not.toContain("device named")
  })
  it("one table row per phone, ten fit; search goes to Search every phone; two chosen phones read together or between their owners", async () => {
    const phones = Array.from({ length: 10 }, (_, i) => phone(i + 1, { owner: personOwner(`Owner ${i + 1}`, "manual") }))
    for (const p of phones) {
      data.facts[`${p.extraction_id}:owner`] = owner({ confirmed: { name: p.owner.name, number: null, by: "Neil Byrne", on: "Tuesday, December 1, 2026", reason: null } })
      data.facts[`${p.extraction_id}:counts`] = counts(10, 2, 3, 4)
      data.facts[`${p.extraction_id}:shape`] = shape("2024-01-03", "2024-05-19")
    }
    data.reports = phones.map((p) => ({ id: p.extraction_id, extraction_type: "FileSystem", evidence_files: [] }))
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider><MemoryRouter initialEntries={["/cases/c1/phones"]}><Routes><Route path="*" element={<><PhoneList caseId="c1" phones={phones} /><Where /></>} /></Routes></MemoryRouter></TooltipProvider>
      </QueryClientProvider>,
    )
    const table = screen.getByTestId("phones-table")
    expect(within(table).getAllByRole("row")).toHaveLength(11)
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Choose", "Phone", "Whose phone", "What it holds", "Covers", "Read"])
    await waitFor(() => expect(within(table).getAllByText("Confirmed by Neil Byrne, Dec 1, 2026")).toHaveLength(10))
    const first = table.querySelector('[data-phone-row="p1"]')!
    expect(first.textContent).toContain("Owner 1’s Galaxy A14")
    expect(first.textContent).toContain("Samsung Galaxy A14 · full file system · extracted May 21, 2024")
    expect(first.textContent).toContain("10 messages · 2 calls · 3 pictures and videos · 4 places")
    expect(first.textContent).toContain("Jan 3 to May 19, 2024")
    expect(first.textContent).toContain("Read in full")
    expect(screen.getByTestId("needs-you").textContent).toBe("Every phone was read in full and has a confirmed owner.")
    expect(screen.queryByText(/nothing to do/i)).toBeNull()

    fireEvent.click(screen.getByLabelText("Choose PH1 · Owner 1"))
    fireEvent.click(screen.getByLabelText("Choose PH6 · Owner 6"))
    expect(screen.getByTestId("choose-bar").textContent).toContain("2 chosen: PH1 Owner 1 and PH6 Owner 6")
    fireEvent.click(screen.getByRole("button", { name: "Every conversation between Owner 1 and Owner 6" }))
    expect(screen.getByTestId("at").textContent).toMatch(/^\/cases\/c1\/phones(\/between)?\?(phones|compare)=p1,p6$/)
    fireEvent.click(screen.getByRole("button", { name: "Timeline of these phones" }))
    expect(screen.getByTestId("at").textContent).toBe("/cases/c1/phones?all=1&phones=p1,p6")
    // cf-phonetime: one phone ticked opens that phone's own timeline, and every phone is one click from the top
    fireEvent.click(screen.getByLabelText("Choose PH6 · Owner 6"))
    fireEvent.click(screen.getByRole("button", { name: "Timeline of this phone" }))
    expect(screen.getByTestId("at").textContent).toBe("/cases/c1/phones?all=1&phones=p1")
    expect(screen.getByRole("link", { name: "Timeline of every phone" })).toHaveAttribute("href", "/cases/c1/phones?all=1")

    fireEvent.change(screen.getByLabelText("Search every phone"), { target: { value: "dentist" } })
    fireEvent.click(screen.getByRole("button", { name: "Search" }))
    expect(screen.getByTestId("at").textContent).toBe("/cases/c1/phones/search?q=dentist")
  })
  it("a renamed phone shows its report's name under the new one, and an editor renames a phone from its row (the call notes)", async () => {
    const renamed = phone(3, { label: "Nickname phone", person_label: "Nickname phone", report_label: "C0042" } as Partial<PhoneSummary>)
    const plain = phone(4)
    data.reports = []
    data.role = "editor"
    data.posted = []
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider><MemoryRouter initialEntries={["/cases/c1/phones"]}><Routes><Route path="*" element={<PhoneList caseId="c1" phones={[renamed, plain]} />} /></Routes></MemoryRouter></TooltipProvider>
      </QueryClientProvider>,
    )
    const row3 = screen.getByTestId("phones-table").querySelector('[data-phone-row="p3"]') as HTMLElement
    expect(within(row3).getByRole("link", { name: "Nickname phone" })).toBeInTheDocument()
    expect(within(row3).getByTestId("report-name")).toHaveTextContent("Report name: C0042")
    const row4 = screen.getByTestId("phones-table").querySelector('[data-phone-row="p4"]') as HTMLElement
    expect(within(row4).queryByTestId("report-name")).toBeNull()
    fireEvent.click(within(row4).getByRole("button", { name: /^Rename / }))
    const box = within(row4).getByLabelText("Phone name")
    expect(box).toHaveAttribute("maxLength", "40")
    fireEvent.change(box, { target: { value: "Work phone" } })
    fireEvent.click(within(row4).getByRole("button", { name: "Save name" }))
    await waitFor(() => expect(data.posted).toEqual([["/api/phones/p4/label", { case_id: "c1", label: "Work phone", reason: "" }]]))
    data.role = "viewer"
  })
})
