import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { TriageSourcePanel } from "./TriageSourcePanel"

const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TriageSourcePanel fileId="f1" />
    </QueryClientProvider>,
  )

beforeEach(() => fetchAPI.mockReset())

it("shows every place and time, and marks each reading as not confirmed", async () => {
  fetchAPI.mockResolvedValue({
    sha256: "c".repeat(64),
    own: {},
    places: [
      { image_name: "laptop.E01", image_sha256: "a".repeat(64), partition: "p1@2048", fs_address: "812-128-1", path: "/Users/Sam/till.jpg", deleted: false,
        times: [{ source: "NTFS", field: "created", utc: "2025-06-15T00:07:00Z" }, { source: "EXIF", field: "taken", utc: null, printed: "2025:06:14 23:07:00" }] },
      { image_name: "usb.raw", image_sha256: "b".repeat(64), path: "/DCIM/old.jpg", deleted: true },
    ],
    judged: [{ rank: 3, group: "against", reason: "It names the premises.", quote: "that place", model: "qwen3:4b", model_digest: "d1" }],
    readings: [
      { kind: "transcript", made_by: "model", text: "word ".repeat(200), model: "whisper small", model_digest: "d2" },
      { kind: "ocr", made_by: "program", text: "TOTAL", extractor: "tesseract" },
    ],
  })
  show()
  expect(await screen.findByText("/Users/Sam/till.jpg")).toBeInTheDocument()
  expect(screen.getByText("usb.raw · deleted on the drive")).toBeInTheDocument()
  expect(screen.getByText("2025-06-15 00:07:00 UTC")).toBeInTheDocument()
  expect(screen.getByText("2025:06:14 23:07:00 (time zone not recorded)")).toBeInTheDocument()
  const cards = screen.getAllByTestId("triage-reading")
  expect(cards).toHaveLength(3)
  for (const card of cards) {
    expect(card.className).toContain("border-dashed")
    expect(card.textContent).toContain("not confirmed")
  }
  expect(cards[0].textContent).toContain("Against the brief · number 3 in triage")
  expect(cards[1].textContent).toContain("…")
  fireEvent.click(screen.getByText("Show all"))
  expect(cards[1].textContent).not.toContain("…")
  expect(cards[2].textContent).toContain("Read by tesseract")
})

it("shows nothing for a file that did not come from triage", async () => {
  fetchAPI.mockResolvedValue({ sha256: "c".repeat(64), places: [], judged: [], readings: [], own: {} })
  const { container } = show()
  await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/evidence/f1/triage"))
  expect(container).toBeEmptyDOMElement()
})
