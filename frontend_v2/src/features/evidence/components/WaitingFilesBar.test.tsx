import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import { fetchAPI } from "@/lib/api-client"
import type { ProcessGate } from "../hooks/use-guarded-process"
import { dollars, waitingSentence } from "../waiting-words"
import { WaitingFilesBar } from "./WaitingFilesBar"
import panelSource from "./FileListPanel.tsx?raw"

vi.mock("@/lib/api-client", () => ({ fetchAPI: vi.fn() }))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const WAITING = {
  count: 3,
  file_ids: ["a", "b", "c"],
  stopped_for_credit: 1,
  never_processed: 2,
  kinds: [{ kind: "pdf", count: 2 }, { kind: "jpg", count: 1 }],
  estimated_cost_usd: 12.4,
  estimate_basis: { files_measured: 1020, days: 60 },
  credit: [
    {
      provider: "DeepSeek",
      since: "2026-11-30T22:59:53+00:00",
      message:
        "DeepSeek has run out of credit, so reading documents and writing summaries has stopped. Nothing is lost: " +
        "files wait and start again by themselves once credit is added to the DeepSeek account.",
    },
  ],
}

function renderBar(start = vi.fn(async () => "started" as const), canEdit = true) {
  vi.mocked(fetchAPI).mockResolvedValue(WAITING)
  const gate = { start, isChecking: false, isProcessing: false } as unknown as ProcessGate
  render(
    <QueryClientProvider client={new QueryClient()}>
      <WaitingFilesBar caseId="c1" canEdit={canEdit} gate={gate} />
    </QueryClientProvider>,
  )
  return start
}

describe("WaitingFilesBar", () => {
  it("is on the Evidence page's file list", () => {
    expect(panelSource).toContain("<WaitingFilesBar caseId={caseId} canEdit={canEdit} gate={gate} />")
  })

  it("says how many files wait and which stopped for lack of credit, in plain words", () => {
    expect(waitingSentence(1740, 47)).toBe(
      "1,740 files wait to be processed, 47 of them stopped when an AI service ran out of credit. Those files are fine.",
    )
    expect(waitingSentence(1, 0)).toBe("1 file waits to be processed.")
    expect(dollars(0.4)).toBe("under $1")
    expect(dollars(137.49)).toBe("about $137")
  })

  it("says which service ran out and shows the estimated cost before processing every waiting file", async () => {
    const start = renderBar()
    expect(await screen.findByRole("status")).toHaveTextContent("DeepSeek has run out of credit")
    expect(fetchAPI).toHaveBeenCalledWith("/api/evidence/waiting?case_id=c1")
    fireEvent.click(screen.getByRole("button", { name: "Process the waiting files" }))
    expect(await screen.findByText(/Estimated cost: about \$12\./)).toBeTruthy()
    expect(screen.getByText(/not a price/)).toBeTruthy()
    expect(start).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "Process 3 files" }))
    await waitFor(() => expect(start).toHaveBeenCalledWith({ fileIds: ["a", "b", "c"] }))
  })

  it("offers no processing to someone who cannot change the case", async () => {
    renderBar(vi.fn(), false)
    expect(await screen.findByText(/3 files wait to be processed/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Process the waiting files" })).toBeNull()
  })
})
