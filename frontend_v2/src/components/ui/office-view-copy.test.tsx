import { render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { expect, it, vi } from "vitest"

/** A Word file opens in the viewer as the server's PDF copy (lx-access D). On the old code the viewer put the
 * original's bytes in a frame, and the browser downloaded the .docx instead of showing it. */
const api = vi.hoisted(() => ({ fetchAPI: vi.fn() }))
vi.mock("@/lib/api-client", async (orig) => ({ ...(await orig<object>()), ...api }))
const blob = vi.hoisted(() => ({ asked: [] as boolean[] }))
vi.mock("@/lib/protected-file", () => ({
  openProtectedFile: vi.fn(),
  useProtectedObjectUrl: (_url: string, enabled: boolean) => {
    blob.asked.push(enabled)
    return { objectUrl: enabled ? "blob:original" : null, loading: false, error: null }
  },
}))
vi.mock("./evidence-pdf-document", () => ({
  EvidencePdfDocument: ({ evidenceId, page }: { evidenceId: string; page: number }) => (
    <p>Page images of {evidenceId} from page {page}</p>
  ),
}))

import { DocumentViewer } from "./document-viewer"
import { OFFICE_COPY_NOTICE } from "./office-exts"

function show(name: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <DocumentViewer open onOpenChange={vi.fn()} evidenceId="ev-1"
        documentUrl="/api/evidence/ev-1/file" documentName={name} />
    </QueryClientProvider>,
  )
}

it("shows a Word file's PDF copy with its pages, says it is a copy, and never frames the original", async () => {
  api.fetchAPI.mockReset()
  blob.asked = []
  api.fetchAPI.mockResolvedValue({ state: "ready", detail: null })
  show("Statement of facts.docx")
  expect(await screen.findByText("Page images of ev-1 from page 1")).toBeTruthy()
  expect(api.fetchAPI).toHaveBeenCalledWith("/api/evidence/ev-1/view-copy")
  expect(screen.getByText(OFFICE_COPY_NOTICE)).toBeTruthy()
  expect(document.querySelector("iframe")).toBeNull()
  expect(blob.asked.every((enabled) => !enabled)).toBe(true)
  expect(screen.getByRole("button", { name: "Next PDF page" })).toBeTruthy()
})

it("says the copy is being made, then that it failed, in plain words", async () => {
  api.fetchAPI.mockReset()
  api.fetchAPI.mockResolvedValue({ state: "preparing", detail: null })
  show("Budget.xlsx")
  expect(await screen.findByText(/Making a copy of this file to read here\./)).toBeTruthy()
  api.fetchAPI.mockReset()
  api.fetchAPI.mockResolvedValue({ state: "failed", detail: "This file could not be turned into a copy for viewing." })
  show("Slides.pptx")
  expect(await screen.findByText(
    "This file could not be turned into a copy for viewing. Download the original to read it.",
  )).toBeTruthy()
})
