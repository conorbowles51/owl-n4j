import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** lx-phonechrono: a phone's day. Synthetic data only. */
vi.mock("../api", async (orig) => ({
  ...(await orig<object>()),
  getPhones: vi.fn(async () => ({
    case_id: "c1", total: 2, case_zone: { name: "America/New_York", basis: "case_setting", note: null },
    phones: [{ extraction_id: "e1", label: "Phone 1", owner: { name: "Synthetic Owner" } }, { extraction_id: "e2", label: "Phone 2", owner: null }],
  })),
}))

// the case time zone control is lx-phonetimes' and tested there; here it only has to be in the header
vi.mock("../ui/CaseZonePicker", () => ({ CaseZonePicker: () => <span>Times in Eastern Time</span> }))

import { PhoneDayPage } from "./PhoneDayPage"
import { zoneWords } from "./chrono-api"

const zone = { name: "America/New_York", label: "Eastern Time", basis: "case_setting", note: null }
const kinds = [
  { key: "messages", label: "Messages", count: 2, on: true }, { key: "calls", label: "Calls", count: 1, on: true },
  { key: "navigation", label: "Navigation", count: 1, on: true }, { key: "locations", label: "Places", count: 3, on: true },
  { key: "web", label: "Web and searches", count: 4, on: false },
]
const days = { case_id: "c1", phones: ["e1"], zone, kinds, total: 7, no_time: 0, days: [
  { day: "2023-03-13", header: "Monday, 13 March 2023", count: 1, by_kind: { messages: 1 } },
  { day: "2023-03-14", header: "Tuesday, 14 March 2023", count: 6, by_kind: { messages: 1, calls: 1, navigation: 1, locations: 3 } },
] }

function item(uid: string, kind: string, row: string, extra: object = {}) {
  return {
    uid, record_uid: `r-${uid}`, source: "other", kind, kind_label: kind, phone: { extraction_id: "e1", label: "Phone 1" },
    time: { instant: "2023-03-14T13:00:00+00:00", row, full: row, offset_present: true }, app: null, direction: null, who: null,
    what: "Location Home Wi-Fi", thread: null, attachments: 0, deleted: false, model_type: "Location", where: null, on_case_timeline: null, ...extra,
  }
}
const day14 = { case_id: "c1", phones: ["e1"], day: "2023-03-14", header: "Tuesday, 14 March 2023", zone, counts: {}, total: 6, places: [], items: [
  item("a", "messages", "9:00 AM", { source: "comm", who: "Synthetic Owner → Ana", what: "on the 14th", app: "WhatsApp" }),
  item("b", "navigation", "10:00 AM", { what: "Journey Apple Maps", where: { lat: 38.9, lon: -77.03, radius_m: 25, text: "38.90000, -77.03000 (within 25 m)" } }),
  item("c", "locations", "11:00 AM"), item("d", "locations", "11:05 AM"), item("e", "locations", "11:10 AM"),
  item("f", "calls", "12:00 PM", { source: "comm", who: "Ana → Synthetic Owner", what: "Call, 2 min", on_case_timeline: "timeline-entry:k1" }),
] }

let calls: { url: string; method: string; body?: string }[] = []
beforeEach(() => {
  calls = []
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input)
    calls.push({ url, method: init?.method ?? "GET", body: init?.body as string | undefined })
    let body: unknown = {}
    if (url.includes("/chronology/locate")) body = { extraction_id: "e1", day: "2023-03-14", record_uid: "r-b" }
    else if (url.includes("/chronology/days")) body = days
    else if (url.includes("/chronology/day")) body = url.includes("day=2023-03-13") ? { ...day14, day: "2023-03-13", header: "Monday, 13 March 2023", total: 1, items: [day14.items[0]] } : day14
    else if (url.includes("/entries/preview")) body = { revision: "rv", ready: 2, already_added: 0, undated: 0 }
    else if (url.includes("/api/timeline/entries")) body = init?.method === "DELETE" ? { removed: 1 } : { added: 2, already_added: 0, undated: 0, event_keys: [] }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } })
  })
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => vi.restoreAllMocks())

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function show(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Routes>
          <Route path="/cases/:id/phones/:extraction/day" element={<><PhoneDayPage /><Where /></>} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

describe("A phone's day", () => {
  it("states the zone once: the case's chosen zone, or the zone in use with the reason", () => {
    expect(zoneWords({ label: "Eastern Time", basis: "case_setting", note: null })).toBe("Times are Eastern Time, the case time zone.")
    expect(zoneWords({ label: "UTC", basis: "utc_default", note: "No phone report states a time zone." })).toBe("Times are UTC. No phone report states a time zone.")
  })

  it("opens on the day of the record Show on Timeline came from, in the case time zone, and marks the record", async () => {
    show("/cases/c1/phones/e1/day?record=r-b")
    expect(await screen.findByRole("heading", { name: /Tuesday, 14 March 2023/ })).toBeInTheDocument()
    expect(screen.getByText(/Times are Eastern Time, the case time zone/)).toBeInTheDocument()
    expect(screen.getByText("Times in Eastern Time")).toBeInTheDocument()
    const row = document.querySelector('[data-record="r-b"]')!
    expect(row.className).toContain("bg-amber")
    expect(within(row as HTMLElement).getByText("Journey Apple Maps")).toBeInTheDocument()
    expect(within(row as HTMLElement).getByText("38.90000, -77.03000 (within 25 m)")).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes("/chronology/day?") && c.url.includes("day=2023-03-14") && c.url.includes("kinds=messages%2Ccalls%2Cnavigation%2Clocations"))).toBe(true)
  })

  it("shows who and what at a glance and folds a run of places into one row", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    expect(await screen.findByText("Synthetic Owner → Ana")).toBeInTheDocument()
    expect(screen.getByText("on the 14th")).toBeInTheDocument()
    expect(screen.getByText("3 place records: Location Home Wi-Fi")).toBeInTheDocument()
    expect(screen.getByText("11:00 AM to 11:10 AM")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Show each" }))
    expect(screen.getAllByText("Location Home Wi-Fi")).toHaveLength(3)
  })

  it("adds chosen records to the case timeline with their record links, and removes one in one click", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    await screen.findByText("on the 14th")
    fireEvent.click(screen.getByRole("checkbox", { name: "Choose the message at 9:00 AM" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Choose the navigation at 10:00 AM" }))
    expect(screen.getByText("2 chosen")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Add to case timeline" }))
    expect(await screen.findByText("2 added to the case timeline.")).toBeInTheDocument()
    const save = calls.find((c) => c.method === "POST" && /\/api\/timeline\/entries\?/.test(c.url))!
    expect(JSON.parse(save.body!)).toEqual({ source_kind: "phone_record", source_ids: ["r-a", "r-b"], expected_revision: "rv" })
    // a record already on the case timeline says so and cannot be chosen twice
    expect(screen.getByRole("checkbox", { name: "Choose the call at 12:00 PM" })).toBeDisabled()
    fireEvent.click(screen.getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.includes("event_key=timeline-entry%3Ak1"))).toBe(true))
    expect(await screen.findByText(/Taken off the case timeline/)).toBeInTheDocument()
  })

  it("filters by kind, moves between days and keeps other phones one choice away", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    await screen.findByText("on the 14th")
    expect(screen.queryByText("Web and searches")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "More kinds" }))
    fireEvent.click(screen.getByRole("checkbox", { name: /Web and searches/ }))
    expect(screen.getByTestId("where")).toHaveTextContent("kinds=messages%2Ccalls%2Cnavigation%2Clocations%2Cweb")
    fireEvent.click(screen.getByRole("button", { name: "Day before" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=2023-03-13")
    fireEvent.change(screen.getByRole("combobox", { name: /Add a phone/ }), { target: { value: "e2" } })
    expect(screen.getByTestId("where")).toHaveTextContent(/\/cases\/c1\/phones\/e1\/day\?day=2023-03-13&kinds=.*web&with=e2/)
  })

  it("says why a day has no map", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    expect(await screen.findByText(/no position of their own/)).toBeInTheDocument()
  })
})
