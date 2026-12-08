import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { Table, TableBody } from "@/components/ui/table"
import { TooltipProvider } from "@/components/ui/tooltip"
import type { EvidenceFileRecord } from "@/types/evidence.types"
import { FileRow } from "./FileRow"

const mocks = vi.hoisted(() => ({
  openDetail: vi.fn(),
  toggle: vi.fn(),
  process: vi.fn(),
}))

vi.mock("../evidence.store", () => ({
  useEvidenceStore: () => ({
    selectedFileIds: new Set<string>(),
    toggleFileSelection: mocks.toggle,
    openDetail: mocks.openDetail,
  }),
}))

vi.mock("../hooks/use-guarded-process", () => ({
  useGuardedProcess: () => ({ start: mocks.process, isChecking: false, isProcessing: false, held: null }),
}))
vi.mock("./ProcessHoldDialog", () => ({ ProcessHoldDialog: () => null }))
const phoneRow = vi.hoisted(() => ({ value: null as unknown }))
vi.mock("../hooks/use-phone-report-row", () => ({ usePhoneReportRow: () => phoneRow.value }))

const file = {
  id: "evidence-1",
  case_id: "case-1",
  folder_id: null,
  original_filename: "bank-statement.pdf",
  stored_path: "/fixtures/bank-statement.pdf",
  size: 2048,
  sha256: "a".repeat(64),
  status: "processed",
  processing_stale: false,
  is_duplicate: false,
  duplicate_of: null,
  is_relevant: true,
  owner: null,
  entity_count: 4,
  relationship_count: 2,
  created_at: "2026-09-01T12:00:00Z",
  processed_at: "2026-09-01T12:05:00Z",
  last_error: null,
  legacy_id: null,
  summary: null,
  transcription: null,
  transcription_segments: [],
  transcription_speakers: {},
  transcription_speaker_merges: {},
  last_processed_folder_id: null,
} satisfies EvidenceFileRecord

function Where() { const l = useLocation(); return <p data-testid="at">{l.pathname}</p> }

function renderRow(props: Partial<React.ComponentProps<typeof FileRow>> = {}) {
  return render(
    <MemoryRouter initialEntries={["/cases/case-1/evidence"]}>
      <TooltipProvider>
        <Routes>
          <Route path="*" element={<><Table>
            <TableBody>
              <FileRow file={file} caseId="case-1" {...props} />
            </TableBody>
          </Table><Where /></>} />
        </Routes>
      </TooltipProvider>
    </MemoryRouter>,
  )
}

describe("FileRow search state", () => {
  it("marks a processed file with no readable text, so 0 names is not read as nothing in it (task walk 8 Dec)", () => {
    renderRow({ file: { ...file, status: "processed", no_text: true } })
    expect(screen.getByText("No readable text").getAttribute("title")).toMatch(/a scan it could not read, or a blank file/)
    cleanup()
    renderRow({ file: { ...file, status: "processed", no_text: false } })
    expect(screen.queryByText("No readable text")).toBeNull()
  })

  it("says a file is not yet fully searchable while its passages wait for the search service", () => {
    renderRow({ file: { ...file, search_pending_chunks: 3 } })
    const badge = screen.getByText("Search pending")
    expect(badge.getAttribute("title")).toContain("3 passages are waiting")
  })

  it("a coloured edge says on hover what it means and that it asks nothing (lx-guidequiet E)", () => {
    const { container } = renderRow({ file: { ...file, original_filename: "interview notes.pdf" } })
    const edge = container.querySelector('[data-kind="Document"]')
    expect(edge?.getAttribute("title")).toBe("Document: the edge colour shows what this holds (from the file type). Nothing for you to do.")
  })

  it("says nothing when nothing waits", () => {
    renderRow()
    expect(screen.queryByText("Search pending")).toBeNull()
  })
})

describe("FileRow workspace pin actions", () => {
  beforeEach(() => {
    mocks.openDetail.mockReset()
    mocks.toggle.mockReset()
    mocks.process.mockReset()
  })

  it("offers an individual pin action for unpinned evidence", async () => {
    const onPin = vi.fn()
    renderRow({ isPinned: false, onPin })
    fireEvent.pointerDown(
      screen.getByRole("button", { name: "Actions for bank-statement.pdf" }),
      { button: 0, ctrlKey: false },
    )
    fireEvent.click(await screen.findByText("Pin to workspace"))

    expect(onPin).toHaveBeenCalledWith("evidence-1")
  })

  it("shows the already-pinned state and unpins by shared pin identity", async () => {
    const onUnpin = vi.fn()
    renderRow({ isPinned: true, pinId: "pin-1", onUnpin })
    fireEvent.pointerDown(
      screen.getByRole("button", { name: "Actions for bank-statement.pdf" }),
      { button: 0, ctrlKey: false },
    )
    fireEvent.click(await screen.findByText("Unpin from workspace"))

    expect(onUnpin).toHaveBeenCalledWith("pin-1")
    expect(screen.queryByText("Pin to workspace")).not.toBeInTheDocument()
  })

  it("says a file is gone and offers no processing for it", async () => {
    renderRow({ file: { ...file, file_missing_since: "2026-11-05T20:00:00Z" } })
    expect(screen.getByText("File missing")).toHaveAttribute("title", expect.stringContaining("upload it again to restore"))
    fireEvent.pointerDown(
      screen.getByRole("button", { name: "Actions for bank-statement.pdf" }),
      { button: 0, ctrlKey: false },
    )
    expect((await screen.findByText("Process")).closest('[role="menuitem"]')).toHaveAttribute("data-disabled")
  })

  it("shows no missing badge while the file is there", () => {
    renderRow()
    expect(screen.queryByText("File missing")).not.toBeInTheDocument()
  })

  it("renders no pin mutation when the caller is read-only", async () => {
    renderRow({ isPinned: false })
    fireEvent.pointerDown(
      screen.getByRole("button", { name: "Actions for bank-statement.pdf" }),
      { button: 0, ctrlKey: false },
    )

    expect(screen.queryByText("Pin to workspace")).not.toBeInTheDocument()
    expect(screen.queryByText("Unpin from workspace")).not.toBeInTheDocument()
  })
})

describe("a phone report on the Evidence page", () => {
  it("counts records, not entities, and says why it has no entities (lx-phonecheck G)", () => {
    // A phone report's job stores its record count in the entity count; the row read "73711 / 0" as entities.
    renderRow({ file: { ...file, original_filename: "Report.zip", source_type: "phone_extraction", entity_count: 73711, relationship_count: 0 } })
    const cell = screen.getByTestId("phone-report-records")
    expect(cell).toHaveTextContent("73,711 records")
    expect(cell.getAttribute("title")).toContain("Entities are not read from phone reports into the graph")
    expect(screen.queryByText("73711 / 0")).not.toBeInTheDocument()
  })
})

describe("A phone report's row (pd-list C)", () => {
  afterEach(() => { phoneRow.value = null })
  it("is typed Phone report, says Reading with its progress instead of 0 records, and opening it goes to Phones", () => {
    phoneRow.value = { state: "reading", detail: "356 of 869 MB · 412 records so far", open: { label: "Open PH7 in Phones", href: "/cases/case-1/phones" }, elsewhere: null, tag: "PH7", extractionId: "ext7" }
    renderRow({ file: { ...file, original_filename: "PH7.zip", source_type: "phone_extraction", status: "processed", entity_count: 0 } })
    expect(screen.getByText("Phone report")).toBeInTheDocument()
    expect(screen.queryByText("Other")).toBeNull()
    expect(screen.getByTestId("phone-report-state")).toHaveTextContent("Reading")
    expect(screen.getByTestId("phone-report-records")).toHaveTextContent("356 of 869 MB · 412 records so far")
    expect(screen.queryByText(/^0 records$/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "PH7.zip" }))
    expect(screen.getByTestId("at")).toHaveTextContent("/cases/case-1/phones")
  })
  it("a ready report opens the phone itself; a copy names the other copy and where it is", () => {
    phoneRow.value = { state: "copy", detail: "Same report as PH3 · Dorian Pell (PH3.zip), already in this case. Not read twice.", open: { label: "Open PH3", href: "/cases/case-1/phones/ext3" }, elsewhere: "The same file is also in the case “Demo 2”.", tag: "PH3", extractionId: "ext3" }
    renderRow({ file: { ...file, original_filename: "PH3 (1).zip", source_type: "phone_extraction" } })
    expect(screen.getByTestId("phone-report-state")).toHaveTextContent("Copy")
    expect(screen.getByTestId("phone-report-records")).toHaveTextContent("Same report as PH3 · Dorian Pell (PH3.zip), already in this case.")
    expect(screen.getByTestId("phone-report-records")).toHaveTextContent("The same file is also in the case “Demo 2”.")
    fireEvent.click(screen.getByRole("button", { name: "PH3 (1).zip" }))
    expect(screen.getByTestId("at")).toHaveTextContent("/cases/case-1/phones/ext3")
  })
})
