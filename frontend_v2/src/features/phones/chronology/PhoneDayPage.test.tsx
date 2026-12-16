import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** pd-day: a phone, day by day (design Day.dc.html). Synthetic data only. */
vi.mock("../api", async (orig) => ({
  ...(await orig<object>()),
  getPhones: vi.fn(async () => ({
    case_id: "c1", total: 2, case_zone: { name: "America/New_York", basis: "case_setting", note: null },
    phones: [{ extraction_id: "e1", label: "Phone 1", owner: { name: "Synthetic Owner" } }, { extraction_id: "e2", label: "Phone 2", owner: null }],
  })),
}))
// the one-line header is pd-found's and tested there; here it only has to name the page
vi.mock("../common/PhonePageHeader", () => ({ PhonePageHeader: ({ page, togetherHref }: { page: string; togetherHref?: string }) => <header>Phones / PH1 / {page} · Times in Eastern Time<a href={togetherHref}>Several phones together</a></header> }))
vi.mock("../common/use-phone-tags", () => ({ useCasePhoneTags: () => ({ active: [{ id: "e1" }, { id: "e2" }, { id: "e3" }], byId: new Map(), loading: false }) }))
vi.mock("../hooks/use-collect", () => ({ useCollectTargets: () => ({ data: [] }) }))
// the map library needs WebGL; the stub shows what the page hands it
vi.mock("@/features/map/components/PlacesMap", () => ({
  PlacesMap: ({ layers }: { layers: { pins?: { features: { properties: { n: number } }[] }; path?: { features: unknown[] } } }) => (
    <div data-testid="map">pins {layers.pins?.features.map((f) => f.properties.n).join(",")}; dashed lines {layers.path?.features.length}</div>
  ),
}))

import { PhoneDayPage } from "./PhoneDayPage"

const zone = { name: "America/New_York", label: "Eastern Time", basis: "case_setting", note: null }
const kinds = [
  { key: "messages", label: "Messages", count: 2, on: true }, { key: "calls", label: "Calls", count: 1, on: true },
  { key: "navigation", label: "Navigation", count: 1, on: true }, { key: "locations", label: "Places", count: 3, on: true },
  { key: "web", label: "Web and searches", count: 4, on: false }, { key: "device", label: "Device activity", count: 9, on: false },
  { key: "apps", label: "Apps", count: 0, on: false },
]
const days = { case_id: "c1", phones: ["e1"], zone, kinds, total: 11, no_time: 0, days: [
  { day: "2023-03-13", header: "Monday, March 13, 2023", count: 1, by_kind: { messages: 1 } },
  { day: "2023-03-14", header: "Tuesday, March 14, 2023", count: 6, by_kind: { messages: 1, calls: 1, navigation: 1, locations: 3 } },
  { day: "2023-03-20", header: "Monday, March 20, 2023", count: 4, by_kind: { messages: 4 } },
] }
const link = (d: string) => `/cases/c1/phones/e1/day?day=${d}`
const shapeDay = (d: (typeof days.days)[number]) => ({ ...d, link: link(d.day) })
// pd-facts' shape: the 14th is the busiest day; nothing on the 15th to the 19th
const shape = {
  case_id: "c1", extraction_id: "e1", zone, kinds: kinds.slice(0, 4), total: 11, no_time: 2, no_time_link: link("none"),
  first_day: "2023-03-13", last_day: "2023-03-20", days: days.days.map(shapeDay),
  busiest_days: [shapeDay(days.days[1]), shapeDay(days.days[2]), shapeDay(days.days[0])],
  gaps: [{ first_day: "2023-03-15", last_day: "2023-03-19", days: 5, words: "Nothing recorded Wednesday, March 15, 2023 to Sunday, March 19, 2023",
    before: { day: "2023-03-14", link: link("2023-03-14") }, after: { day: "2023-03-20", link: link("2023-03-20") } }],
}

function item(uid: string, kind: string, row: string, extra: object = {}) {
  return {
    uid, record_uid: `r-${uid}`, source: "other", kind, kind_label: kind, phone: { extraction_id: "e1", label: "Phone 1" },
    time: { instant: "2023-03-14T13:00:00+00:00", row, full: row, offset_present: true }, app: null, direction: null, who: null,
    what: "Location Home Wi-Fi", who_words: "Location from Home Wi-Fi", what_words: "Near 38.91000, -77.04000",
    thread: null, attachments: 0, deleted: false, model_type: "Location", where: null, on_case_timeline: null, ...extra,
  }
}
const at = (lat: number, lon: number) => ({ lat, lon, radius_m: 25, text: `${lat}, ${lon} (within 25 m)` })
const day14 = { case_id: "c1", phones: ["e1"], day: "2023-03-14", header: "Tuesday, March 14, 2023", zone, counts: {}, total: 6, places: [], items: [
  item("a", "messages", "9:00 AM", { source: "comm", who: "Synthetic Owner → Ana", what: "on the 14th", app: "WhatsApp", who_words: "WhatsApp, to Ana", what_words: "on the 14th", model_type: null, thread: { thread_key: "t-ana", title: "Ana" } }),
  item("b", "navigation", "10:00 AM", { what: "Journey Apple Maps", who_words: "Journey in Apple Maps", what_words: "1201 Chocolate Ave", where: at(38.9, -77.03), model_type: "Journey" }),
  item("c", "locations", "11:00 AM", { where: at(38.91, -77.04) }), item("d", "locations", "11:05 AM", { what_words: "Near 38.92000, -77.05000" }), item("e", "locations", "11:10 AM"),
  item("f", "calls", "12:00 PM", { source: "comm", who: "Ana → Synthetic Owner", what: "Call, 2 min", who_words: "From Ana", what_words: "Call, 2 min", on_case_timeline: "timeline-entry:k1", model_type: null }),
] }

let calls: { url: string; method: string; body?: string }[] = []
let hold13: Promise<void> | null = null
beforeEach(() => {
  calls = []
  hold13 = null
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input)
    calls.push({ url, method: init?.method ?? "GET", body: init?.body as string | undefined })
    let body: unknown = {}
    if (hold13 && url.includes("/chronology/day?") && url.includes("day=2023-03-13")) await hold13
    if (url.includes("/facts/shape")) body = shape
    else if (url.includes("/chronology/locate")) body = { extraction_id: "e1", day: "2023-03-14", record_uid: "r-b" }
    else if (url.includes("/chronology/days")) body = days
    else if (url.includes("/chronology/day")) body = url.includes("day=2023-03-13") ? { ...day14, day: "2023-03-13", header: "Monday, March 13, 2023", total: 1, items: [day14.items[0]] } : day14
    else if (url.includes("/entries/preview")) body = { revision: "rv", ready: 3, already_added: 0, undated: 0 }
    else if (url.includes("/api/timeline/entries")) body = init?.method === "DELETE" ? { removed: 1 } : { added: 3, already_added: 0, undated: 0, event_keys: [] }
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

describe("A phone, day by day", () => {
  it("Several phones together keeps the day, with every other phone beside this one (task walk 8 Dec)", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })
    expect(screen.getByRole("link", { name: "Several phones together" })).toHaveAttribute("href", "/cases/c1/phones/e1/day?day=2023-03-14&with=e2%2Ce3")
  })

  it("opens on the busiest day from pd-facts, not the first day with records", async () => {
    show("/cases/c1/phones/e1/day")
    expect(await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })).toBeInTheDocument()
    expect(screen.getByText(/6 records\. The busiest day on this phone\./)).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes("/chronology/day?") && c.url.includes("day=2023-03-14"))).toBe(true)
    expect(calls.some((c) => c.url.includes("/chronology/day?") && c.url.includes("day=2023-03-13"))).toBe(false)
  })

  it("shades every day on a calendar, and any day is one click from it", async () => {
    show("/cases/c1/phones/e1/day")
    await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })
    const grid = screen.getByRole("grid", { name: /Records per day, Mar 13, 2023 to Mar 20, 2023/ })
    // 8 days from the first to the last, the empty ones included
    expect(within(grid).getAllByRole("gridcell")).toHaveLength(8)
    expect(within(grid).getByRole("gridcell", { name: "Mar 16, 2023: nothing recorded" })).toBeInTheDocument()
    expect(within(grid).getByRole("gridcell", { name: "Mar 14, 2023: 6 records" })).toHaveAttribute("aria-selected", "true")
    // keyboard focus on a day shows its date and count, not only a mouse resting on it
    fireEvent.focus(within(grid).getByRole("gridcell", { name: "Mar 13, 2023: 1 record" }))
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Mar 13, 2023: 1 record")
    fireEvent.click(within(grid).getByRole("gridcell", { name: "Mar 13, 2023: 1 record" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=2023-03-13")
    expect(await screen.findByRole("heading", { name: "Monday, March 13, 2023" })).toBeInTheDocument()
  })

  it("links the busiest days and the empty stretches, and steps a day either way", async () => {
    show("/cases/c1/phones/e1/day")
    await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })
    expect(screen.getByRole("link", { name: "Mar 14 (6)" })).toBeInTheDocument()
    fireEvent.click(screen.getByRole("link", { name: "Mar 20 (4)" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=2023-03-20")
    fireEvent.click(screen.getByRole("link", { name: "March 15 to 19" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=2023-03-14")
    fireEvent.click(screen.getByRole("button", { name: "Previous day with records" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=2023-03-13")
    fireEvent.click(screen.getByRole("link", { name: "2 records" }))
    expect(screen.getByTestId("where")).toHaveTextContent("day=none")
  })

  it("puts every kind behind a toggle with its count, in plain words", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    await screen.findByText("on the 14th")
    const group = screen.getByRole("group", { name: "What to show" })
    for (const [label, n] of [["Messages", "2"], ["Calls", "1"], ["Places", "3"], ["Maps and directions", "1"], ["Web and searches", "4"], ["Phone events", "9"]])
      expect(within(group).getByRole("checkbox", { name: `${label} ${n}` })).toBeInTheDocument()
    // a kind the phone has none of is left out unless it is ticked
    expect(within(group).queryByText("Apps")).not.toBeInTheDocument()
    expect(within(group).getByRole("checkbox", { name: "Web and searches 4" })).not.toBeChecked()
    fireEvent.click(within(group).getByRole("checkbox", { name: "Phone events 9" }))
    expect(screen.getByTestId("where")).toHaveTextContent("kinds=messages%2Ccalls%2Cnavigation%2Clocations%2Cdevice")
    // no control to add phones with no word on what it does
    expect(screen.queryByText(/Add a phone/)).not.toBeInTheDocument()
  })

  it("says who and what of each row in words, never the record type or an arrow", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    expect(await screen.findByText("WhatsApp, to Ana")).toBeInTheDocument()
    expect(screen.getByText("on the 14th")).toBeInTheDocument()
    expect(screen.getByText("From Ana")).toBeInTheDocument()
    expect(screen.getByText("Journey in Apple Maps")).toBeInTheDocument()
    expect(screen.queryByText(/→/)).not.toBeInTheDocument()
    expect(screen.queryByText("Journey Apple Maps")).not.toBeInTheDocument()
    expect(screen.getByText("3 place records")).toBeInTheDocument()
  })

  it("opens each row: a message in its chat, any other record on its own page (task walk T07)", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    const chat = await screen.findByRole("link", { name: "Show it in the chat: the message at 9:00 AM" })
    expect(chat).toHaveAttribute("href", "/cases/c1/phones/e1/records/conversations?record=r-a")
    expect(screen.getByRole("link", { name: /^Open the record: .* at 10:00 AM$/ })).toHaveAttribute("href", "/cases/c1/records/r-b")
  })

  it("numbers the day's places on the map to match the list and says the line is not a route", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    expect(await screen.findByTestId("map")).toHaveTextContent("pins 1,2; dashed lines 1")
    const list = screen.getByRole("list", { name: "The day's places in time order" })
    expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "10:00 AM, 1201 Chocolate Ave", "11:00 AM to 11:10 AM, 3 place records, first near 38.91000, -77.04000",
    ])
    const journey = document.querySelector('[data-record="r-b"]') as HTMLElement
    expect(within(journey).getByLabelText("Place 1 on the map")).toHaveTextContent("1")
    expect(screen.getByLabelText("Place 2 on the map")).toBeInTheDocument()
    expect(screen.getByText("The dashed line joins the places in time order. The phone did not record the route between them.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Open on the case map" })).toHaveAttribute("href", "/cases/c1/map?phones=e1&from=2023-03-14&to=2023-03-14")
  })

  it("adds 3 ticked records to the case timeline in 4 clicks, and marks a row already on it", async () => {
    show("/cases/c1/phones/e1/day?day=2023-03-14")
    await screen.findByText("on the 14th")
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick the message at 9:00 AM" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick the directions at 10:00 AM" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick all 3 place records, 11:00 AM to 11:10 AM" }))
    const bar = screen.getByRole("region", { name: "Ticked records" })
    expect(within(bar).getByText("5 ticked")).toBeInTheDocument()
    fireEvent.click(within(bar).getByRole("button", { name: "Clear" }))
    expect(screen.queryByRole("region", { name: "Ticked records" })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick the message at 9:00 AM" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick the directions at 10:00 AM" }))
    fireEvent.click(screen.getByRole("button", { name: "Show each" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick the place at 11:05 AM" }))
    const bar3 = screen.getByRole("region", { name: "Ticked records" })
    expect(within(bar3).getByText("9:00 AM message, 10:00 AM directions, 11:05 AM place")).toBeInTheDocument()
    expect(within(bar3).getByRole("button", { name: "Add to a finding" })).toBeInTheDocument()
    fireEvent.click(within(bar3).getByRole("button", { name: "Add 3 to the case timeline" }))
    expect(await screen.findByText("3 added to the case timeline.")).toBeInTheDocument()
    const save = calls.find((c) => c.method === "POST" && /\/api\/timeline\/entries\?/.test(c.url))!
    expect(JSON.parse(save.body!)).toEqual({ source_kind: "phone_record", source_ids: ["r-a", "r-b", "r-d"], expected_revision: "rv" })
    // a record already on the case timeline says so and cannot be ticked twice
    expect(screen.getByText("On the case timeline")).toBeInTheDocument()
    expect(screen.getByRole("checkbox", { name: "Tick the call at 12:00 PM" })).toBeDisabled()
    fireEvent.click(screen.getByRole("button", { name: "Remove" }))
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.includes("event_key=timeline-entry%3Ak1"))).toBe(true))
  })

  it("never shows the last day's title or rows while the chosen day is still loading", async () => {
    let release = () => {}
    hold13 = new Promise<void>((r) => { release = r })
    show("/cases/c1/phones/e1/day")
    await screen.findByText("WhatsApp, to Ana")
    fireEvent.click(screen.getByRole("gridcell", { name: "Mar 13, 2023: 1 record" }))
    expect(await screen.findByText("Reading the day")).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "Tuesday, March 14, 2023" })).not.toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "Mar 13, 2023" })).toBeInTheDocument()
    expect(screen.queryByText("From Ana")).not.toBeInTheDocument()
    release()
    expect(await screen.findByRole("heading", { name: "Monday, March 13, 2023" })).toBeInTheDocument()
  })

  it("opens on the day of the record Show on Timeline came from and marks the record", async () => {
    show("/cases/c1/phones/e1/day?record=r-b")
    expect(await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })).toBeInTheDocument()
    const row = document.querySelector('[data-record="r-b"]')!
    expect(row.className).toContain("bg-sky-500/20")
  })

  it("keeps the reader's place in the day when they open the map and come Back", async () => {
    // jsdom lays nothing out: every pane is 3000 px tall in an 800 px window and remembers its scrollTop
    const tops = new WeakMap<Element, number>()
    const proto = HTMLElement.prototype
    Object.defineProperty(proto, "scrollTop", { configurable: true, get() { return tops.get(this) ?? 0 }, set(v: number) { tops.set(this, v) } })
    Object.defineProperty(proto, "scrollHeight", { configurable: true, get: () => 3000 })
    Object.defineProperty(proto, "clientHeight", { configurable: true, get: () => 800 })
    function Away() {
      const nav = useNavigate()
      return <button type="button" onClick={() => nav(-1)}>Back</button>
    }
    function Go() {
      const nav = useNavigate()
      return <button type="button" onClick={() => nav("/cases/c1/map")}>Open the map</button>
    }
    try {
      render(
        <MemoryRouter initialEntries={["/cases/c1/phones/e1/day?day=2023-03-14"]}>
          <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <Routes>
              <Route path="/cases/:id/phones/:extraction/day" element={<><PhoneDayPage /><Go /></>} />
              <Route path="/cases/:id/map" element={<Away />} />
            </Routes>
          </QueryClientProvider>
        </MemoryRouter>,
      )
      expect(await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })).toBeInTheDocument()
      const pane = screen.getByTestId("day-scroll")
      pane.scrollTop = 420
      fireEvent.scroll(pane)
      fireEvent.click(screen.getByText("Open the map"))
      fireEvent.click(await screen.findByText("Back"))
      await screen.findByRole("heading", { name: "Tuesday, March 14, 2023" })
      await waitFor(() => expect(screen.getByTestId("day-scroll").scrollTop).toBe(420))
    } finally {
      for (const k of ["scrollTop", "scrollHeight", "clientHeight"]) delete (proto as unknown as Record<string, unknown>)[k]
      sessionStorage.clear()
    }
  })
})
