import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { resetRequestsForTest } from "@/lib/request-progress"
import { TooltipProvider } from "@/components/ui/tooltip"

// cf-map, 13 Dec 2026: the map opens with recorded points only; places Loupe looked up from words sit on their own
// layer, off by default, counted while off, and a person can turn them on. Nothing is removed.
const canvas = vi.fn()
vi.mock("./MapCanvas", () => ({ MapCanvas: (p: { locations: { key: string }[] }) => { canvas(p); return <div data-testid="map-canvas" /> } }))
const api = vi.hoisted(() => ({
  getPhones: vi.fn(),
  getPhoneMapSummary: vi.fn(),
  getPhoneMapPoints: vi.fn(),
}))
vi.mock("@/features/phones/api", async (orig) => ({ ...(await orig<object>()), ...api }))
import { MapPage } from "./MapPage"
import { useMapStore } from "../stores/map.store"

const CASE = "c0ffee00-0000-4000-8000-000000000002"
const pin = (key: string, extra: object) => ({ key, name: key, type: "Person", latitude: 23.2, longitude: 79.9, ...extra })
const GRAPH = [
  pin("far-village", { point_kind: "looked_up", location_raw: "NICKNAME", looked_up_from: { words: "NICKNAME", files: [{ name: "p.pdf" }], files_total: 1 } }),
  pin("confirmed", { point_kind: "placed_by_person", manual_fields: ["latitude", "longitude"] }),
  pin("older-server", {}),
]
const PHOTOS = [{ key: "photo-1", name: "IMG_1.jpg", type: "document", latitude: 1, longitude: 2, evidence_file_id: "f1", point_kind: "recorded", manual_correction_history: [] }]
const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }))

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[`/cases/${CASE}/map`]}>
          <Routes><Route path="/cases/:id/map" element={<MapPage />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

const drawnKeys = () => (canvas.mock.lastCall?.[0].locations ?? []).map((l: { key: string }) => l.key).sort()

beforeEach(() => {
  resetRequestsForTest(); localStorage.clear(); canvas.mockClear(); useMapStore.getState().reset()
  api.getPhones.mockResolvedValue({ case_id: CASE, total: 0, phones: [], case_zone: { name: "UTC", basis: "default", note: null } })
  api.getPhoneMapSummary.mockResolvedValue({ case_id: CASE, positioned: 5, total: 5, by_source: {}, not_positionable: [], bbox: [-74, 40, -73, 41], by_phone: [] })
  api.getPhoneMapPoints.mockResolvedValue({ case_id: CASE, total: 0, clustered: false, items: [], limits: [] })
  vi.stubGlobal("fetch", vi.fn((url: string) =>
    url.startsWith("/api/graph/locations?") ? json(GRAPH) : url.startsWith("/api/photos/places") ? json(PHOTOS) : json([])))
})
afterEach(() => vi.unstubAllGlobals())

it("opens with recorded and person-placed points only, and counts the looked-up places it does not show", async () => {
  mount()
  await screen.findByTestId("map-canvas")
  await waitFor(() => expect(drawnKeys()).toEqual(["confirmed", "photo-1"]))
  // a graph pin from an older server carries no kind: it is never recorded, so it waits with the looked-up ones
  expect(screen.getByTestId("looked-up-hidden").textContent).toBe(" · 2 looked up by Loupe, not shown")
  const kinds = screen.getByTestId("map-kinds")
  expect(kinds.textContent).toContain("Recorded in the evidence6") // 1 photo and 5 phone positions
  expect(kinds.textContent).toContain("Placed by a person1")
  expect(kinds.textContent).toContain("Not shown until you turn them on.")
  expect(screen.getByTestId("looked-up-switch")).not.toBeChecked()
  // the phones' recorded positions are on at first use, even in a case with other places
  expect(screen.getByRole("button", { name: "Phones" })).toHaveAttribute("aria-pressed", "true")
})

it("turning the looked-up layer on draws every place, and the count of hidden ones goes", async () => {
  mount()
  fireEvent.click(await screen.findByTestId("looked-up-switch"))
  await waitFor(() => expect(drawnKeys()).toEqual(["confirmed", "far-village", "older-server", "photo-1"]))
  expect(screen.queryByTestId("looked-up-hidden")).toBeNull()
  expect(screen.getByTestId("map-kinds").textContent).toContain("Shown now.")
})

it("a case whose only places were looked up still opens the map, with the switch, not 'No location data'", async () => {
  api.getPhoneMapSummary.mockResolvedValue({ case_id: CASE, positioned: 0, total: 0, by_source: {}, not_positionable: [], bbox: null, by_phone: [] })
  vi.stubGlobal("fetch", vi.fn((url: string) =>
    url.startsWith("/api/graph/locations?") ? json([GRAPH[0]]) : url.startsWith("/api/photos/places") ? json([]) : json([])))
  mount()
  expect(await screen.findByTestId("looked-up-switch")).not.toBeChecked()
  expect(screen.queryByText("No location data")).toBeNull()
  expect(drawnKeys()).toEqual([])
})
