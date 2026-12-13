import { afterEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { ClientReportBuilder } from "./ClientReportBuilder"
import { clientReportsAPI, move, sourcePath, type ClientReport } from "./api"

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
afterEach(() => vi.restoreAllMocks())

const FILE = "7a5751af-5176-44d4-bac5-de3528f77db7"
const PAY = "a0c6c34a-92a0-4ee4-beba-255f66696bb8"

const sections = (kinds: string[]) => kinds.map((kind) => ({ kind, items: [] as ClientReport["sections"][number]["items"] }))

function report(): ClientReport {
  const s = sections(["timeline", "entities", "dossiers", "findings", "theories", "notes", "evidence"])
  s[0].items = [{ type: "timeline_event", id: "TX-1", label: "KELL T BAY 4 RENT", added_by: "Ann" }]
  s[6].items = [{ type: "evidence", id: FILE, label: "bay4-lease.pdf", added_by: "Ann" }]
  return {
    id: "r1", case_id: "c1", title: "Bay 4", client_name: "Public defender", privilege_marking: "unmarked",
    sections: s as ClientReport["sections"], item_count: 2, version: 3, created_by: "Ann", updated_by: "Ann", updated_at: null,
    resolved: [
      { kind: "timeline", title: "Timeline entries", items: [{ type: "timeline_event", id: "TX-1", label: "KELL T BAY 4 RENT",
        heading: "KELL T BAY 4 RENT", meta: "Apr 1, 2024 · Financial transaction", model_written: false, missing: null,
        sources: [{ href: `txn://${PAY}`, words: "Bank statement shop-2024-04.pdf, page 1" }] }] },
      { kind: "evidence", title: "Evidence summaries", items: [{ type: "evidence", id: FILE, label: "bay4-lease.pdf",
        heading: "bay4-lease.pdf", meta: "File", model_written: true, missing: null,
        sources: [{ href: `doc://${FILE}`, words: "bay4-lease.pdf, whole file · Production numbers: DEMO-000100" }] }] },
    ],
  }
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}><ClientReportBuilder caseId="c1" /></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("client report (cf-casereport: the person's chosen case work, each item with its source)", () => {
  it("opens each source at its place in Loupe", () => {
    expect(sourcePath("c1", `doc://${FILE}/3`)).toBe(`/cases/c1/evidence?file=${FILE}&page=3`)
    expect(sourcePath("c1", `doc://${FILE}`)).toBe(`/cases/c1/evidence?file=${FILE}`)
    expect(sourcePath("c1", `txn://${PAY}`)).toBe(`/cases/c1/financial?view=transactions&payment=${PAY}`)
    expect(sourcePath("c1", `rec://${PAY}`)).toBe(`/cases/c1/records/${PAY}`)
    expect(sourcePath("c1", null)).toBeNull()
    expect(move([1, 2, 3], 0, 1)).toEqual([2, 1, 3])
    expect(move([1, 2, 3], 2, 1)).toEqual([1, 2, 3])
  })

  it("shows each item with its sources as links, marks model text, and saves a new section order", async () => {
    vi.spyOn(clientReportsAPI, "list").mockResolvedValue({ reports: [report()] })
    vi.spyOn(clientReportsAPI, "get").mockResolvedValue(report())
    const update = vi.spyOn(clientReportsAPI, "update").mockResolvedValue(report())
    renderAt("/cases/c1/reports?report=r1")
    const link = await screen.findByRole("link", { name: "Bank statement shop-2024-04.pdf, page 1" })
    expect(link.getAttribute("href")).toBe(`/cases/c1/financial?view=transactions&payment=${PAY}`)
    expect(screen.getByRole("link", { name: /whole file · Production numbers: DEMO-000100/ }).getAttribute("href"))
      .toBe(`/cases/c1/evidence?file=${FILE}`)
    expect(screen.getAllByText("Includes text written by Loupe's model")).toHaveLength(1)
    fireEvent.click(screen.getByRole("button", { name: "Move Evidence summaries up" }))
    await waitFor(() => expect(update).toHaveBeenCalled())
    const body = update.mock.calls[0][2]
    expect(body.expected_version).toBe(3)
    expect(body.sections?.map((s) => s.kind)).toEqual(["timeline", "entities", "dossiers", "findings", "theories", "evidence", "notes"])
  })
})
