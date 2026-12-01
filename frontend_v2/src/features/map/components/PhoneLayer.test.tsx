import { act, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { MemoryRouter as Router, type MemoryRouterProps } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import { dispatchKey, resetKeymapForTest } from "@/lib/keymap"
import { useMapStore } from "../stores/map.store"
import { PhoneLayerPanel } from "./PhoneLayer"

/** Each position offers an address dossier, which reads the dossier list when opened. */
const MemoryRouter = ({ children, ...rest }: MemoryRouterProps & { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>
    <Router {...rest}>{children}</Router>
  </QueryClientProvider>
)

const summary = {
  case_id: "c", by_phone: [], positioned: 2, total: 6, by_source: { device_location: 2 }, bbox: [-74, 40, -73, 41],
  not_positionable: [{ reason: "Cell tower records without a position: the production gives tower identifiers only", model_type: "CellTower", count: 4, phones: 1 }],
}
const point = (uid: string, accuracy: number | null) => ({
  type: "point" as const, point_uid: uid, record_uid: `r-${uid}`, extraction_id: "e", phone_label: "C1", lat: 40, lon: -74,
  accuracy_m: accuracy, accuracy_words: accuracy === null ? "Accuracy not recorded" : `Within ${accuracy} m`, source_words: "Location services",
  affiliation: null, instant: "2023-03-14T12:00:00Z", time: { full: "Tuesday, March 14, 2023 8:00:00 AM" }, model_type: "Location", flags: [], deleted_state: null,
})

describe("Map phone layer (03 13.3, G-2)", () => {
  it("states what is shown and what cannot be placed, and each point's accuracy", () => {
    render(
      <MemoryRouter>
        <PhoneLayerPanel caseId="c" summary={summary} points={{ case_id: "c", total: 2, clustered: false, limits: [], items: [point("a", null), point("b", 25)] }} />
      </MemoryRouter>,
    )
    expect(screen.getByText(/Showing 2 of 6 positioned records\./)).toBeInTheDocument()
    expect(screen.getByText(/4 cannot be placed/)).toBeInTheDocument()
    expect(screen.getByText("Accuracy not recorded")).toBeInTheDocument()
    expect(screen.getByText("Within 25 m")).toBeInTheDocument()
    expect(screen.getAllByRole("link", { name: "Open the record behind this" })[0]).toHaveAttribute("href", "/cases/c/records/r-a")
    fireEvent.click(screen.getByRole("button", { name: "why" }))
    expect(screen.getByText(/never sent to a lookup service/)).toBeInTheDocument()
  })

  it("offers Show on Timeline for a dated point only, opening that phone's day at the record", () => {
    const undated = { ...point("b", 25), instant: null, time: null }
    render(
      <MemoryRouter>
        <PhoneLayerPanel caseId="c" summary={summary} points={{ case_id: "c", total: 2, clustered: false, limits: [], items: [point("a", null), undated] }} />
      </MemoryRouter>,
    )
    const links = screen.getAllByRole("link", { name: "Show on Timeline" })
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute("href", "/cases/c/phones/e/day?record=r-a")
  })

  it("steps through the list with the arrow keys and the buttons, and moves the map", async () => {
    const flyTo = vi.fn()
    useMapStore.setState({ flyTo })
    resetKeymapForTest()
    const panel = (items: ReturnType<typeof point>[]) => (
      <MemoryRouter>
        <PhoneLayerPanel caseId="c" summary={summary} points={{ case_id: "c", total: items.length, clustered: false, limits: [], items }} />
      </MemoryRouter>
    )
    const { rerender } = render(panel([point("a", null), point("b", 25)]))
    act(() => void dispatchKey(new KeyboardEvent("keydown", { key: "ArrowDown" })))
    expect(flyTo).toHaveBeenCalledTimes(1)
    await screen.findByText("Position 1 of 2")
    // the map moved, so the points in view changed: the list holds, and the next step is the next position
    rerender(panel([point("z", 25)]))
    act(() => void dispatchKey(new KeyboardEvent("keydown", { key: "ArrowDown" })))
    await screen.findByText("Position 2 of 2")
    fireEvent.click(screen.getByRole("button", { name: "Previous position" }))
    await screen.findByText("Position 1 of 2")
    expect(document.querySelector('[aria-current="true"]')).toHaveAttribute("data-point", "a")
    fireEvent.click(screen.getByRole("button", { name: "Back to what is in view" }))
    await screen.findByText("1 in the list. Arrow keys step through them.")
  })

  it("shows the clustering limit when the view holds too many points (G-1)", () => {
    render(
      <MemoryRouter>
        <PhoneLayerPanel caseId="c" summary={summary} points={{ case_id: "c", total: 12431, clustered: true, items: [], limits: [{ message: "12,431 positions in this view are grouped into 40 clusters; zoom in to see each one." }] }} />
      </MemoryRouter>,
    )
    expect(screen.getByRole("alert")).toHaveTextContent("12,431 positions in this view are grouped into 40 clusters")
  })
})
