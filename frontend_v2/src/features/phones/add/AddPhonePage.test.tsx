import { render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import { addTermsWords, appliedWords, choicesBody, mentionsWaitingWords } from "./add-words"

const data = vi.hoisted(() => ({ reports: [] as unknown[], phones: [] as unknown[], jobs: [] as unknown[], later: null as unknown[] | null, asked: 0 }))
vi.mock("@/lib/api-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/api-client")>()),
  fetchAPI: vi.fn(async (url: string) => {
    if (url.startsWith("/api/phone-extractions/add-terms")) return { per_thousand: { usd: 0.0525, seconds: 74, basis: "Measured" }, auto_usd: 1, auto_seconds: 600 }
    if (url.startsWith("/api/phone-extractions")) return data.reports
    throw new Error(`unexpected ${url}`)
  }),
}))
vi.mock("@/features/evidence/hooks/use-jobs", () => ({ useJobs: () => ({ data: data.jobs }) }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: "owner" }, isLoading: false }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true, canUploadEvidence: true }) }))
vi.mock("../common/PhonePageHeader", () => ({ PhonePageHeader: () => <div>Evidence / Phones / Add a phone report</div> }))
vi.mock("../phones-query", () => ({ phonesQuery: (c: string) => ({ queryKey: ["phones", c], queryFn: async () => ({ phones: data.asked++ > 0 && data.later ? data.later : data.phones }) }) }))

import AddPhonePage from "./AddPhonePage"

function show(at: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider><MemoryRouter initialEntries={[at]}><Routes><Route path="/cases/:id/phones/add" element={<AddPhonePage />} /></Routes></MemoryRouter></TooltipProvider>
    </QueryClientProvider>,
  )
}

describe("Add a phone report words (pd-list B)", () => {
  it("says the time and cost of reading the messages before anything starts, and when it waits", () => {
    const w = addTermsWords({ per_thousand: { usd: 0.0525, seconds: 74, basis: "" }, auto_usd: 1, auto_seconds: 600 })
    expect(w).toContain("about 1 minute and about 5 cents per 1,000 messages (measured)")
    expect(w).toContain("over 10 minutes or cost over $1, it waits for you to start it")
    expect(w).toContain("Read by Loupe")
    expect(mentionsWaitingWords({ usd: 0.53, seconds: 737 })).toBe("Reading people, places and money in its messages would take about 12 minutes and cost about 53 cents, so it waits for you to start it.")
  })
  it("says what was given and what became of it", () => {
    const c = { label: "Galaxy A14", owner_name: "Priya Halloran", read_mentions: true, user_name: "Neil Byrne", at: null, applied: { at: "x", label: "applied", owner_name: "not applied: That phone is not in this case.", mentions: "started" } }
    expect(choicesBody(c)).toBe("Name: Galaxy A14. Whose phone: Priya Halloran, given by Neil Byrne. People, places and money in its messages: to be read once the report is read.")
    expect(appliedWords(c.applied)).toBe("Name set. Owner not applied: That phone is not in this case. Reading the messages started.")
  })
})

describe("Add a phone report (pd-list B)", () => {
  it("shows three steps, the name and owner up front, and the explicit choice to read messages with its cost", async () => {
    show("/cases/c1/phones/add")
    expect(screen.getByRole("heading", { name: "Choose the report" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "Say what it is" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "Reading the report" })).toBeInTheDocument()
    expect(screen.getByLabelText("Name it")).toBeInTheDocument()
    expect(screen.getByLabelText("Whose phone")).toBeInTheDocument()
    const box = screen.getByRole("checkbox", { name: /Then read people, places and money/ })
    expect(box).not.toBeChecked()
    await waitFor(() => expect(screen.getByText(/per 1,000 messages \(measured\)/)).toBeInTheDocument())
    expect(screen.getByRole("button", { name: "Add it and start reading" })).toBeDisabled()
  })
  it("can be left and come back: with the upload's file it follows the reading in words with counts so far", async () => {
    data.reports = [{ id: "ext7", case_id: "c1", label: "PH7.zip", standing: "active", capture_state: "capturing", record_count: null, engine_job_id: "j7", possible_same_device: [],
      evidence_files: [{ evidence_file_id: "f7", name: "PH7.zip", first: true, same_file_in_case: null, added_choices: { label: "Galaxy A14", owner_name: null, read_mentions: false, user_name: "Neil Byrne", at: null, applied: null } }] }]
    data.phones = [{ extraction_id: "ext7", tag: "PH7", label: "Galaxy A14", owner: { name: null }, state: "capturing", standing: "active", capture_state: "capturing" }]
    data.jobs = [{ id: "j7", stage: "capturing", counts: { bytes_read: 356 * 1048576, bytes_total: 869 * 1048576, records: 21400, files: 120 } }]
    show("/cases/c1/phones/add?file=f7")
    await waitFor(() => expect(screen.getByText("356 of 869 MB read")).toBeInTheDocument())
    expect(screen.getByText("21,400 records so far")).toBeInTheDocument()
    expect(screen.getByTestId("choices-given")).toHaveTextContent("Name: Galaxy A14.")
    expect(screen.getByRole("link", { name: "Back to Phones while it reads" })).toHaveAttribute("href", "/cases/c1/phones")
    expect(screen.getByRole("button", { name: "Stop reading" })).toBeInTheDocument()
    expect(screen.queryByText(/(^|[^\d,])0 records/)).toBeNull()
  })
  it("keeps asking after the report's first pass, until the phone itself says it is read (it never stays on Reading)", async () => {
    data.asked = 0
    data.reports = [{ id: "ext8", case_id: "c1", label: "C6.zip", standing: "active", capture_state: "captured", record_count: 869, engine_job_id: "j8", possible_same_device: [],
      evidence_files: [{ evidence_file_id: "f8", name: "C6.zip", first: true, same_file_in_case: null, added_choices: null }] }]
    data.phones = [{ extraction_id: "ext8", tag: "PH2", label: "C6", owner: { name: null }, state: "interpreting", standing: "active", capture_state: "captured" }]
    data.later = [{ extraction_id: "ext8", tag: "PH2", label: "C6", owner: { name: null }, state: "ingested", standing: "active", capture_state: "captured", reconciliation: "exact" }]
    data.jobs = []
    show("/cases/c1/phones/add?file=f8")
    await waitFor(() => expect(screen.getByRole("heading", { name: "Reading the report" })).toBeInTheDocument())
    await waitFor(() => expect(screen.getByRole("heading", { name: "Ready" })).toBeInTheDocument(), { timeout: 12000 })
    expect(screen.getByTestId("add-progress")).toHaveAttribute("data-state", "ready")
  }, 20000)
})
