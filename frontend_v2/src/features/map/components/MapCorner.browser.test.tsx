import "@/styles/globals.css"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, expect, it } from "vitest"
import { page } from "vitest/browser"
import type { MapLocation } from "../hooks/use-map-data"
import { MapCorner } from "./MapCorner"
import { MapLegend } from "./MapLegend"
import { PhoneLayerPanel } from "./PhoneLayer"

afterEach(() => cleanup())

const overlaps = (a: DOMRect, b: DOMRect) =>
  a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5

const summary = {
  case_id: "c", by_phone: [], positioned: 1, total: 19, by_source: { device_location: 1 }, bbox: [-74, 40, -73, 41] as [number, number, number, number],
  not_positionable: [{ reason: "Cell tower records without a position: the production gives tower identifiers only", model_type: "CellTower", count: 18, phones: 5 }],
}
const point = {
  type: "point" as const, point_uid: "a", record_uid: "r-a", extraction_id: "e", phone_label: "Phone 2", lat: 40, lon: -74,
  accuracy_m: 7, accuracy_words: "Within 7 m", source_words: "Location services", affiliation: null, instant: "2024-01-02T12:30:00Z",
  time: { full: "Tue, Jan 2, 2024, 12:30:00 PM UTC" }, model_type: "Location", flags: [], deleted_state: null,
}
const places = ["Document", "Location", "Organization", "Company", "Person", "Event"].map((type, i) => ({ id: `l${i}`, type, name: type, latitude: 40, longitude: -74 })) as unknown as MapLocation[]

for (const height of [640, 412]) it(`with phones on the legend and the phone positions card do not cover each other or squeeze each other shut in a ${height}px map (showcase, 23 Dec)`, async () => {
  await page.viewport(1440, 810)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        {/* The map pane between the side menu and the right rail of a 1440x810 window. */}
        <div style={{ position: "relative", width: 1000, height }} data-testid="map">
          <MapCorner>
            <PhoneLayerPanel caseId="c" summary={summary} points={{ case_id: "c", total: 1, clustered: false, limits: [], items: [point] }} />
            <MapLegend locations={places} kinds={{ recorded: 1, placedByPerson: 2, lookedUp: 0 }} />
          </MapCorner>
        </div>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  const panel = (await screen.findByRole("region", { name: "Phone positions" })).getBoundingClientRect()
  const legend = screen.getByTestId("map-legend").getBoundingClientRect()
  const map = screen.getByTestId("map").getBoundingClientRect()
  expect(overlaps(panel, legend)).toBe(false)
  expect(panel.top).toBeGreaterThanOrEqual(map.top)
  expect(legend.bottom).toBeLessThanOrEqual(map.bottom)
  // The 412px map is the showcase case's at 1440x810 with every phone listed above it: the card's first lines stay readable.
  expect(panel.height).toBeGreaterThanOrEqual(110)
  expect(legend.height).toBeGreaterThanOrEqual(78)
})
