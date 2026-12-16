import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { TriageImportDialog } from "./TriageImportDialog"

const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))

const item = { id: "t1", bundle: "run-1", started_at: "2026-12-19T10:00:00Z", finished_at: null, error: null, message: null,
  refused: [], sent: null, processing_problems: [], progress: { total: 40, completed: 12, failed: 0 } }
const answer = (imports: object[]) => ({ available: true, bundles: [{ name: "run-1", made_at: "2026-12-19T09:00:00Z" }], imports })
const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TriageImportDialog caseId="c1" open onOpenChange={() => {}} />
    </QueryClientProvider>,
  )

beforeEach(() => fetchAPI.mockReset())

it("starts an import and shows how far it is, with no second one offered meanwhile", async () => {
  fetchAPI.mockResolvedValueOnce(answer([])).mockResolvedValue(answer([{ ...item, status: "running" }]))
  show()
  fireEvent.click(await screen.findByRole("button", { name: "Import" }))
  await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/triage-import", { method: "POST", body: { case_id: "c1", bundle: "run-1", process: true } }))
  expect(await screen.findByText("12 of 40 files checked")).toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Import" })).toBeDisabled()
})

it("lists every refused file with its reason and lets a stopped import go on", async () => {
  fetchAPI.mockResolvedValue(answer([
    { ...item, status: "completed", message: "Added 39 files. 1 was refused and is listed below.", sent: 39, refused: [{ path: "/a.jpg", reason: "It has changed since triage." }] },
    { ...item, id: "t0", status: "stopped" },
  ]))
  show()
  expect(await screen.findByText("/a.jpg")).toBeInTheDocument()
  expect(screen.getByText("It has changed since triage.")).toBeInTheDocument()
  expect(screen.getByText("39 sent to processing, highest in triage first.")).toBeInTheDocument()
  fireEvent.click(screen.getByRole("button", { name: "Continue" }))
  await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/triage-import", expect.objectContaining({ method: "POST" })))
})
