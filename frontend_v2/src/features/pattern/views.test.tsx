import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"
import { patternAPI, type PlacesResponse, type RoutineResponse, type SubjectList } from "./api"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { PatternsPage, PlacesView } from "./components/PatternsPage"
import { stillReading } from "./lanes-lib"
import { TogetherView } from "./components/PlacesViews"

// MapLibre needs WebGL; the map's layers are checked in places-geo.test.ts. Here the map is a stand-in that shows
// what it was given.
vi.mock("@/features/map/components/PlacesMap", () => ({
  PlacesMap: ({ layers }: { layers: Record<string, { features: unknown[] } | undefined> }) => (
    <div data-testid="places-map">{Object.entries(layers).map(([k, v]) => `${k}:${v?.features.length ?? 0}`).join(" ")}</div>
  ),
}))

vi.mock("@/features/phones/api", async (orig) => ({
  ...(await orig<object>()),
  getPhones: vi.fn().mockResolvedValue({ case_id: "c", total: 2, phones: [{ extraction_id: "e1", label: "C1" }, { extraction_id: "e2", label: "C2" }], case_zone: { name: "UTC", basis: "default", note: null } }),
}))

// The body GET /api/pattern/{case}/places returns (routers/pattern_of_life.py get_places): the rows are under
// "observations". The screen once read "items" and crashed the page on live.
const body: PlacesResponse = {
  total: 3, returned: 2, next_cursor: 2, page_size: 2, positions_no_time: 9,
  observations: [
    { id: 1, extraction_id: "e1", record_uid: null, kind: "presence", source_kind: "gps", lat: 40, lon: -74, radius_m: 12.4, radius_basis: "reported",
      start_utc: "2023-03-14T10:00:00+00:00", end_utc: "2023-03-14T10:00:00+00:00", source_app: null },
    { id: 2, extraction_id: "e1", record_uid: null, kind: "presence", source_kind: "wifi", lat: 40.001, lon: -74, radius_m: null, radius_basis: "none",
      start_utc: "2023-03-14T11:00:00+00:00", end_utc: "2023-03-14T11:00:00+00:00", source_app: null },
  ],
  towers_not_placed: [], reverse_geocoding: { enabled: false, reason: "No reverse geocoder is configured." },
}
const routine: RoutineResponse = {
  parameters: {}, zone: "UTC", routine_places: [0], presence_days: 30, observations_used: 900, stays_total: 61, label: "Investigative location, not cell-site opinion",
  places: [
    { cluster_id: 0, lat: 40, lon: -74, radius_m: 60, stay_count: 40, day_count: 28, routine: true, label: null, place_id: null, label_by: null,
      first_utc: "2023-02-01T00:00:00Z", last_utc: "2023-03-14T00:00:00Z" },
    { cluster_id: 1, lat: 40.03, lon: -74, radius_m: 80, stay_count: 3, day_count: 2, routine: false, label: "Gym", place_id: "p1", label_by: "Neil",
      first_utc: "2023-02-01T00:00:00Z", last_utc: "2023-03-14T00:00:00Z" },
  ],
}

function wrap(node: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>)
}

describe("Places over time", () => {
  it("moves to the phone's own last days when a phone still being read finishes, and says why it showed today", async () => {
    const reading = { extraction_id: "e1", label: "Phone 8", first: null, last: null, usual_span: null, projection_status: "building" }
    const read = { ...reading, last: "2024-04-26T04:11:15+00:00", projection_status: "ready" }
    const list = (e: unknown) => ({ extractions: [e], dossiers: [], total_extractions: 1, total_dossiers: 0 }) as unknown as SubjectList
    const subjects = vi.spyOn(patternAPI, "subjects").mockResolvedValue(list(reading))
    vi.spyOn(patternAPI, "keyDates").mockResolvedValue({ items: [] } as never)
    const places = vi.spyOn(patternAPI, "places").mockResolvedValue({ ...body, total: 0, returned: 0, next_cursor: null, observations: [], positions_no_time: 0 })
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 0, label: "x", flagged: [] })
    const client = new QueryClient()
    render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/cases/c/phone-patterns?view=places&subject=e:e1"]}><Routes>
      <Route path="/cases/:id/phone-patterns" element={<PatternsPage />} /></Routes></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText(/still being read/)).toBeTruthy()
    // A case with phones and no person linked to one says how to link, not "0 people linked to phones".
    expect(screen.getByText(/no person linked to a phone yet/)).toBeTruthy()
    expect(screen.queryByText(/0 people linked/)).toBeNull()
    subjects.mockResolvedValue(list(read))
    await client.invalidateQueries({ queryKey: ["pattern-subjects"] })
    await waitFor(() => expect(places.mock.lastCall?.slice(2, 4)).toEqual(["2024-04-20T00:00:00Z", "2024-04-27T00:00:00Z"]))
    expect(screen.queryByText(/still being read/)).toBeNull()
    vi.restoreAllMocks()
  })

  it("asks for the list of phones again only while one is still being read", () => {
    const list = (projection_status: string) => ({ extractions: [{ projection_status }] }) as unknown as SubjectList
    expect(["waiting", "not_interpreted", "building"].every((s) => stillReading(list(s)))).toBe(true)
    expect(stillReading(list("ready")) || stillReading(list("failed")) || stillReading(undefined)).toBe(false)
  })

  it("opens on the phone's own last days on a direct link, not on today, once the list of phones is in", async () => {
    let answer: (v: SubjectList) => void = () => undefined
    vi.spyOn(patternAPI, "subjects").mockReturnValue(new Promise<SubjectList>((ok) => { answer = ok }))
    vi.spyOn(patternAPI, "keyDates").mockResolvedValue({ items: [] } as never)
    const places = vi.spyOn(patternAPI, "places").mockResolvedValue({ ...body, total: 0, returned: 0, next_cursor: null, observations: [], positions_no_time: 0 })
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 0, label: "x", flagged: [] })
    wrap(<MemoryRouter initialEntries={["/cases/c/phone-patterns?view=places&subject=e:e1"]}><Routes>
      <Route path="/cases/:id/phone-patterns" element={<PatternsPage />} /></Routes></MemoryRouter>)
    await new Promise((ok) => setTimeout(ok, 20))
    expect(places).not.toHaveBeenCalled()
    answer({ extractions: [{ extraction_id: "e1", label: "Phone 7", first: "2023-12-24", last: "2024-06-18", usual_span: { first: "2023-12-24", last: "2024-06-18", set_apart: 0, set_apart_first: null, set_apart_last: null } }],
      dossiers: [], total_extractions: 1, total_dossiers: 0 } as unknown as SubjectList)
    await waitFor(() => expect(places).toHaveBeenCalled())
    expect(places.mock.calls[0].slice(2, 4)).toEqual(["2024-06-12T00:00:00Z", "2024-06-19T00:00:00Z"])
  })

  it("says which positions Loupe placed from WiFi networks, apart from what the phone recorded (cf-map)", async () => {
    const anchored = { ...body, observations: [
      { ...body.observations[0], point_kind: "recorded" as const },
      { ...body.observations[1], id: 3, source_kind: "wifi_case_anchor", point_kind: "looked_up" as const },
    ] }
    vi.spyOn(patternAPI, "places").mockResolvedValue(anchored)
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 0, label: "x", flagged: [] })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} last="2023-03-14" /></MemoryRouter>)
    expect(await screen.findByText(/1 dot is a WiFi network the phone joined with no position recorded: Loupe placed it where the same phone's GPS put it within 5 minutes, on 2 or more days\. Looked up by Loupe, not recorded in the evidence\./)).toBeTruthy()
    expect(screen.getByText("wifi_case_anchor (looked up by Loupe, not recorded)")).toBeTruthy()
    vi.restoreAllMocks()
  })

  it("draws the positions, routine places and trajectory on the map and states the totals", async () => {
    vi.spyOn(patternAPI, "places").mockResolvedValue(body)
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 30, label: "x",
      flagged: [{ date: "2023-03-07", score_bits: 4, expectation: "Usually at Place 1 on Tuesdays 21:00 to 00:00.", hours: [{ hour: 21, place: "elsewhere" }, { hour: 22, place: "elsewhere" }] }] })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} last="2023-03-14" /></MemoryRouter>)
    expect(await screen.findByText(/Showing 2 of 3 positioned records, 2023-03-08 to 2023-03-14/)).toBeTruthy()
    expect(screen.getByText(/9 more positions have no usable time, so no window can show them\./)).toBeTruthy()
    expect(screen.getByText("12 m")).toBeTruthy()
    expect(screen.getByText("Accuracy not recorded")).toBeTruthy()
    expect(screen.getByText(/the rest are on later pages/)).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId("places-map").textContent).toBe("dots:2 areas:1 lines:1 places:1"))
    expect(screen.getByText(/1 moves drawn, 0 gaps of over 2 hours left undrawn/)).toBeTruthy()
    expect(await screen.findByText(/Routine places \(1 of 2 places\)/)).toBeTruthy()
    expect(screen.getByText("Place 1")).toBeTruthy()
    expect(screen.getByText("Gym")).toBeTruthy()
    expect(await screen.findByText(/Usually at Place 1 on Tuesdays 21:00 to 00:00\. On this day 2 hours were somewhere else\./)).toBeTruthy()
    expect(screen.getByText("Investigative location, not cell-site opinion.")).toBeTruthy()
  })

  it("phone layers: a subject with two phones lists both with their positions, and a phone switched off is not drawn", async () => {
    localStorage.setItem("loupe.phone_layers", "on")
    const second = { ...body.observations[0], id: 7, extraction_id: "e2", lat: 41, start_utc: "2023-03-14T10:30:00+00:00", end_utc: "2023-03-14T10:30:00+00:00" }
    vi.spyOn(patternAPI, "places").mockResolvedValue({ ...body, returned: 3, next_cursor: null, observations: [...body.observations, second] })
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 30, label: "x", flagged: [] })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "dossier", dossier_id: "d1" }} last="2023-03-14" /></MemoryRouter>)
    const group = await screen.findByRole("group", { name: "Phone layers" })
    expect(screen.getByText("2 positions")).toBeTruthy()
    expect(screen.getByText("1 position")).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId("places-map").textContent).toContain("dots:3"))
    fireEvent.click(group.querySelector("#pl-e2") as HTMLElement)
    await waitFor(() => expect(screen.getByTestId("places-map").textContent).toContain("dots:2"))
    localStorage.clear()
  })

  it("labels a harvested position plainly and leaves it out of the trajectory", async () => {
    const harvested = { ...body.observations[0], id: 3, kind: "harvested", source_kind: "harvested", radius_m: null, radius_basis: "precision_value" }
    vi.spyOn(patternAPI, "places").mockResolvedValue({ ...body, returned: 3, next_cursor: null, observations: [...body.observations, harvested] })
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: 2, days_scored: 30, label: "x", flagged: [] })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} last="2023-03-14" /></MemoryRouter>)
    expect(await screen.findByText(/1 dot is the position of a network or tower the phone heard, not the phone's own position/)).toBeTruthy()
    expect(screen.getByText("A network or tower the phone heard, not the phone's position")).toBeTruthy()
  })

  it("asks the server for the chosen window", async () => {
    const places = vi.spyOn(patternAPI, "places").mockResolvedValue(body)
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: null, days_scored: 0, flagged: [], label: "x" })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} last="2023-03-14" /></MemoryRouter>)
    await screen.findByText(/Showing 2 of 3/)
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2023-01-01" } })
    await waitFor(() => expect(places).toHaveBeenLastCalledWith("c", { kind: "extraction", extraction_id: "e1" }, "2023-01-01T00:00:00Z", "2023-03-15T00:00:00Z", 0))
  })

  it("names a place through the decision route with the person's reason", async () => {
    vi.spyOn(patternAPI, "places").mockResolvedValue(body)
    vi.spyOn(patternAPI, "routine").mockResolvedValue(routine)
    vi.spyOn(patternAPI, "deviations").mockResolvedValue({ threshold: null, days_scored: 0, flagged: [], label: "x" })
    const name = vi.spyOn(patternAPI, "namePlace").mockResolvedValue({ place_id: "p2", decision_id: "d", label: "Home", previous_label: null })
    wrap(<MemoryRouter><PlacesView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} last="2023-03-14" /></MemoryRouter>)
    fireEvent.click(await screen.findByRole("button", { name: "Name this place" }))
    fireEvent.change(screen.getByLabelText("Place name"), { target: { value: "Home" } })
    fireEvent.change(screen.getByLabelText("Why this name"), { target: { value: "Every night" } })
    fireEvent.click(screen.getByRole("button", { name: "Save the name" }))
    await waitFor(() => expect(name).toHaveBeenCalledWith("c", { kind: "extraction", extraction_id: "e1" }, 0, "Home", "Every night", undefined, { lat: expect.any(Number), lon: expect.any(Number) }))
  })
})

describe("Together", () => {
  const list: SubjectList = {
    extractions: [
      { kind: "extraction", extraction_id: "e1", label: "C1", device_zone: null, first: null, last: "2023-03-14T00:00:00Z", projection_status: "ready", event_count: 1, usual_span: null },
      { kind: "extraction", extraction_id: "e2", label: "C2", device_zone: null, first: null, last: "2023-03-10T00:00:00Z", projection_status: "ready", event_count: 1, usual_span: null },
    ],
    dossiers: [{ kind: "dossier", dossier_id: "d1", name: "Person A", extraction_ids: ["e2"] }],
    total_extractions: 2, total_dossiers: 1,
  } as unknown as SubjectList
  it("compares with a phone or a person over the chosen window and draws every pair it holds", async () => {
    const together = vi.spyOn(patternAPI, "together").mockResolvedValue({ id: "r1", status: "done", total: 2, returned: 2, next_cursor: null,
      counts: { compatible: 1, separated: 1 }, episodes: [],
      items: [{ ordinal: 0, verdict: "compatible", basis: "coordinates", at_utc: "x", distance_m: 5, a_lat: 1, a_lon: 1, b_lat: 1, b_lon: 1 },
        { ordinal: 1, verdict: "separated", basis: "coordinates", at_utc: "x", distance_m: 5000, a_lat: 1, a_lon: 1, b_lat: 2, b_lon: 2 }] })
    wrap(<TogetherView caseId="c" subject={{ kind: "extraction", extraction_id: "e1" }} list={list} />)
    expect(screen.getByRole("option", { name: "Person A (person)" })).toBeTruthy()
    // nothing runs on open or on choosing a person: the user picks, then presses Compare (sitefilms 15 Nov)
    expect(screen.getByText("Choose who to compare with and the dates, then press Compare.")).toBeTruthy()
    fireEvent.change(screen.getByLabelText("Compare with"), { target: { value: "d:d1" } })
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2023-01-01" } })
    await new Promise((ok) => setTimeout(ok, 50))
    expect(together).not.toHaveBeenCalled()
    expect(screen.queryByTestId("places-map")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /Compare 2023-01-01 to/ }))
    expect((await screen.findByTestId("places-map")).textContent).toBe("pairs:2")
    expect(screen.getByText(/The map draws 2 of 2 pairs/)).toBeTruthy()
    expect(together).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(together).toHaveBeenLastCalledWith("c", { kind: "extraction", extraction_id: "e1" }, { kind: "dossier", dossier_id: "d1" },
      "2023-01-01T00:00:00Z", expect.any(String), { assumed_radius_m: 1000, max_speed_mps: 40 }))
  })
})
