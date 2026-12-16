import { fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { beforeEach, expect, it, vi } from "vitest"
import PicturesPage from "./PicturesPage"

const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))
vi.mock("@/components/ui/document-viewer", () => ({
  DocumentViewer: ({ open, documentName, initialTime }: { open: boolean; documentName?: string; initialTime?: number }) => (open ? <p>Viewer {documentName} at {initialTime ?? "start"}</p> : null),
}))

let status = { pictures: 9, files: 3, by_words: true }
const HITS = {
  results: [
    { evidence_id: "f1", name: "clip.mp4", ms: 65_000, closeness: 0.31, moments: [5_000, 65_000] },
    { evidence_id: "f2", name: "car.jpg", ms: null, closeness: 0.3, moments: [] }],
  total: 2, compared: 8, not_compared: 1,
}
const COPIES = {
  groups: [{ files: [{ evidence_id: "a", name: "a.jpg" }, { evidence_id: "b", name: "b.jpg" }], same_bytes: false,
    differ: [{ name: "DateTimeOriginal", values: [{ evidence_id: "a", printed: "2025:06:14 23:41:07" }, { evidence_id: "b", printed: null }] }] }],
  compared: 4, clipped: false,
}

beforeEach(() => {
  status = { pictures: 9, files: 3, by_words: true }
  fetchAPI.mockReset()
  fetchAPI.mockImplementation(async (url: string) => (url.includes("/status") ? status : url.includes("/copies") ? COPIES : HITS))
})

const show = (path = "/cases/c1/evidence/pictures") => render(
  <QueryClientProvider client={new QueryClient()}>
    <MemoryRouter initialEntries={[path]}><Routes><Route path="/cases/:id/evidence/pictures" element={<PicturesPage />} /></Routes></MemoryRouter>
  </QueryClientProvider>)

it("finds by words, opens a video at the still found, and says what was not compared", async () => {
  show()
  await screen.findByText("9 pictures and video stills from 3 files can be searched.")
  fireEvent.change(screen.getByLabelText("What the picture shows"), { target: { value: "a red car" } })
  fireEvent.click(screen.getByRole("button", { name: "Find" }))
  fireEvent.click(await screen.findByRole("button", { name: "Open clip.mp4 at 01:05" }))
  expect(screen.getByText("Viewer clip.mp4 at 65")).toBeVisible()
  expect(screen.getByText(/1 picture was read by another model and not compared/)).toBeVisible()
  expect(fetchAPI.mock.calls.some(([url]) => url.includes("q=a+red+car"))).toBe(true)
})

it("finds pictures like one, also where words cannot be used", async () => {
  status.by_words = false
  show("/cases/c1/evidence/pictures?like=f9&ms=5000")
  expect(await screen.findByText(/not set up on this installation/)).toBeVisible()
  await screen.findByRole("button", { name: "Open car.jpg" })
  expect(fetchAPI.mock.calls.some(([url]) => url.includes("like=f9") && url.includes("ms=5000"))).toBe(true)
  expect(screen.getByLabelText("What the picture shows")).toBeDisabled()
})

it("shows copies whose own data does not agree", async () => {
  show("/cases/c1/evidence/pictures?show=copies")
  expect(await screen.findByText(/a.jpg states 2025:06:14 23:41:07; b.jpg states nothing/)).toBeVisible()
})

it("says when nothing has been read", async () => {
  status = { pictures: 0, files: 0, by_words: true }
  show()
  expect(await screen.findByText(/No pictures or videos in this case have been read/)).toBeVisible()
})
