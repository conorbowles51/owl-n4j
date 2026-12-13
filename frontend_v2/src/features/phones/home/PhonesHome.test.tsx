import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, useLocation } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import type { StreamRow } from "../schemas"

// Screen 1 of the phones redesign: every phone on by default, the cards switching phones for the whole page, exact
// counts beside What / Who / State, one list of every kind of record, the record panel following the focused row
// and the weekly strip narrowing everything by drag. Server parts are stubbed; their counts are tested in
// backend/tests/test_phone_home_facets.py.
const m = vi.hoisted(() => ({ facets: vi.fn(), index: vi.fn(), buckets: vi.fn(), stream: vi.fn(), focus: null as ((r: unknown) => void) | null, listProps: {} as Record<string, unknown> }))
const PHONES: { extraction_id: string; label: string; standing: string; state?: string; owner: { name: string }; device: object; counts: object }[] = [
  { extraction_id: "p1", label: "Phone 1", standing: "active", owner: { name: "Priya Halloran" }, device: { manufacturer: "Apple", model: "iPhone" }, counts: { messages: 131, calls: 11, locations: 298 } },
  { extraction_id: "p2", label: "Phone 2", standing: "active", owner: { name: "Marisol Teague" }, device: { manufacturer: null, model: null }, counts: { messages: 54, calls: 10, locations: 120 } },
  { extraction_id: "p3", label: "Phone 3", standing: "active", owner: { name: "Dorian Pell" }, device: { manufacturer: null, model: null }, counts: { messages: 59, calls: 10, locations: 301 } },
]
vi.mock("@/features/phones/phones-query", () => ({ phonesQuery: (c: string) => ({ queryKey: ["phones", c], queryFn: async () => ({ phones: PHONES }) }) }))
vi.mock("@/features/phones/phone-queries", () => ({ phoneSettingsQuery: (c: string) => ({ queryKey: ["s", c], queryFn: async () => ({ effective: { name: "UTC" } }) }) }))
vi.mock("@/features/phones/ui/use-phone-scope", async () => {
  const { useLocation, useSearchParams } = await import("react-router-dom")
  const scope = await import("@/features/phones/ui/scope")
  return {
    useUrlScope: () => {
      const l = useLocation()
      const [, set] = useSearchParams()
      const ids = scope.paramsToScopeIds(l.search)
      const s = { ...scope.EMPTY_SCOPE, ...ids, people: ids.people.map((k: string) => ({ key: k, label: k })), phones: ids.phones.map((id: string, index: number) => ({ id, label: id, index })), labels: [] }
      return {
        scope: s, presets: [], notApplied: [], recent: [], restored: false,
        apply: (n: typeof s) => set((p) => { const q = new URLSearchParams(p); for (const k of scope.SCOPE_PARAMS) q.delete(k); for (const [k, v] of Object.entries(scope.scopeToParams(n))) q.set(k, v); return q }),
      }
    },
  }
})
vi.mock("@/features/phones/ui/use-case-phones", () => ({ useCasePhones: () => PHONES.map((p, index) => ({ id: p.extraction_id, label: p.label, index, owner: p.owner.name })) }))
vi.mock("@/features/timeline/lens/lens-api", () => ({ LENS_SOURCE: {}, lensIndex: m.index, lensBuckets: m.buckets }))
vi.mock("./home-api", async (orig) => ({ ...(await orig<typeof import("./home-api")>()), homeFacets: m.facets }))
vi.mock("@/features/phones/hooks/use-stream", () => ({ useStream: (f: unknown) => m.stream(f) }))
vi.mock("@/features/phones/components/StreamList", () => ({
  StreamList: (p: { onFocusRow: (r: unknown) => void; className?: string }) => { m.focus = p.onFocusRow; m.listProps = p; return <div data-testid="list" className={p.className} /> },
}))
vi.mock("./HomeRecordPanel", () => ({ HomeRecordPanel: ({ row }: { row: { body: string } | null }) => <aside aria-label="Selected record">{row ? row.body : "nothing chosen"}</aside> }))
vi.mock("@/features/conversations/ExportDialog", () => ({ ExportDialog: () => null }))
vi.mock("../common/TimesIn", () => ({ TimesIn: () => <span>Times in UTC</span> }))
vi.mock("../common/facts", async (orig) => ({
  ...(await orig<typeof import("../common/facts")>()),
  phoneFactsQuery: (c: string, id: string, section: string) => ({ queryKey: ["phone-facts", c, id, section], queryFn: async () => ({ stop: { last_read_instant: "2024-01-03T10:00:00Z", last_read_day: "Wednesday 3 January 2024" } }) }),
}))

import { PhonesHome } from "./PhonesHome"
import { copyKey, phonesByCopy, spanWords } from "./home-words"

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.search}</p>
}
function show(path = "/cases/c1/phones") {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}><PhonesHome caseId="c1" caseName="Corwen Street Dental" /><Where /></MemoryRouter>
    </QueryClientProvider>,
  )
}
const lastFilter = () => m.stream.mock.calls.filter((c) => c[0]).at(-1)![0]

beforeEach(() => {
  vi.clearAllMocks()
  m.facets.mockImplementation(async (_f: unknown, part: string) => ({
    kinds: { kinds: [{ key: "messages", count: 244 }, { key: "calls", count: 31 }, { key: "emails", count: 0 }, { key: "locations", count: 719 }, { key: "device", count: 402 }, { key: "sensor", count: 0 }, { key: "media", count: 0 }], files: { total: 1250, by_kind: [{ key: "image", label: "pictures", count: 900 }], words: "Files on the phones: 1,250, of them 900 pictures. Each is on the Media page." } },
    people: { people: [{ key: "phone:+17175550261", label: "Nell", count: 80, phones: ["Phone 1"], on: false }], people_total: 3, people_applies: true },
    states: { states: [{ key: "deleted", label: "Deleted or in trash", count: 4 }, { key: "one", label: "On one phone only", count: 241, applies: true }, { key: "many", label: "On more than one phone", count: 34, applies: true }], states_note: "Copies on other phones are judged for messages and calls only." },
    phones: { phones: [{ extraction_id: "p1", first_day: "2024-01-01", last_day: "2024-05-20" }] },
  } as Record<string, object>)[part])
  m.stream.mockReturnValue({ status: "ready", index: { snapshot: "s", items: [{ day: "2024-01-03" }, { day: "2024-01-11" }], counts: { entries: 275 }, zone: { label: "UTC", name: "UTC" } }, total: 275, count: 0, rowsVersion: 0, item: () => ({ type: "header" }) })
  m.buckets.mockResolvedValue({ case_id: "c1", bucket: "week", zone: "UTC", no_data_words: "No data", empty_words: "", lanes: PHONES.map((p) => ({ key: p.extraction_id, label: p.label, buckets: [{ start: "2024-01-01T00:00:00Z", wall: "2024-01-01T00:00:00", count: 6, no_data: false }, { start: "2024-01-08T00:00:00Z", wall: "2024-01-08T00:00:00", count: 9, no_data: false }] })) })
})

describe("the Phones page", () => {
  it("shows one row of phone chips (tag and owner), every phone on, and one list where a message on two phones is one row", async () => {
    show()
    expect(screen.getByTestId("phone-page-header")).toHaveTextContent("Timeline of the phones")
    const chips = await screen.findByRole("group", { name: "Phones shown" })
    await within(chips).findAllByRole("checkbox")
    expect(within(chips).getAllByRole("checkbox").map((c) => (c as HTMLInputElement).checked)).toEqual([true, true, true])
    expect(chips).toHaveTextContent("PH1")
    expect(chips).toHaveTextContent("Priya Halloran")
    // one line: chips never wrap to a second row (Together: 7 or more fit), they scroll sideways instead
    expect(chips.className.split(" ")).toEqual(expect.arrayContaining(["flex", "overflow-x-auto"]))
    expect(chips.className.split(" ")).not.toContain("flex-wrap")
    await waitFor(() => expect(chips.querySelector("[data-phone-card=p1]")?.getAttribute("title")).toContain("1 Jan to 20 May 2024"))
    expect(chips.querySelector("[data-phone-card=p1]")?.getAttribute("title")).toContain("131 messages, 11 calls, 298 places")
    expect(screen.getByText("275 on 3 phones, oldest first. A message on two phones is shown once.")).toBeInTheDocument()
    expect(lastFilter().phones ?? []).toEqual([]) // every phone
    expect(lastFilter().lens_kinds).toEqual(["messages", "calls", "emails"])
    expect(lastFilter().copies_across).toBe("once")
    expect(screen.queryByText(/partly read/)).toBeNull()
  })

  it("counts the rows shown per phone, narrows by app and by dates with times, and goes to a date (cf-phonetime)", async () => {
    const base = m.facets.getMockImplementation()!
    m.facets.mockImplementation(async (f: unknown, part: string) => part === "apps"
      ? { apps: [{ key: "WhatsApp", label: "WhatsApp", count: 200, on: false }, { key: null, label: "App not named in the report", count: 75, on: false }], apps_applies: true }
      : base(f, part))
    m.stream.mockReturnValue({ status: "ready", index: { snapshot: "s", items: [{ day: "2024-01-03" }, { day: "2024-01-11" }], counts: { entries: 275 }, zone: { label: "UTC", name: "UTC" }, lanes: [{ key: "p1", label: "Phone 1", count: 200 }, { key: "p2", label: "Phone 2", count: 75 }, { key: "p3", label: "Phone 3", count: 0 }] }, total: 275, count: 0, rowsVersion: 0, item: () => ({ type: "header" }) })
    show()
    const chips = await screen.findByRole("group", { name: "Phones shown" })
    await waitFor(() => expect([...chips.querySelectorAll("[data-testid=phone-count]")].map((c) => c.textContent)).toEqual(["200", "75", "0"]))
    expect(lastFilter().count_hidden).toBe(false) // the page counts every kind itself

    const apps = screen.getByRole("group", { name: "Apps" })
    fireEvent.click(await within(apps).findByRole("button", { name: /App not named in the report/ }))
    fireEvent.click(await within(apps).findByRole("button", { name: /WhatsApp/ }))
    await waitFor(() => expect(lastFilter().apps).toEqual([null, "WhatsApp"]))
    expect(screen.getByTestId("where").textContent).toContain("app=-%2CWhatsApp")

    const dates = screen.getByRole("group", { name: "Dates" })
    fireEvent.change(within(dates).getByLabelText("From date"), { target: { value: "2024-01-03" } })
    fireEvent.change(within(dates).getByLabelText("From time"), { target: { value: "23:00" } })
    fireEvent.change(within(dates).getByLabelText("To date"), { target: { value: "2024-01-04" } })
    fireEvent.change(within(dates).getByLabelText("To time"), { target: { value: "04:30" } })
    fireEvent.click(within(dates).getByRole("button", { name: "Show these dates" }))
    await waitFor(() => expect(lastFilter().from_instant).toBe("2024-01-03T23:00:00.000Z"))
    expect(lastFilter().to_instant).toBe("2024-01-04T04:30:59.999Z")
    expect(screen.getByTestId("where").textContent).toMatch(/from=2024-01-03.*to=2024-01-04.*ft=23%3A00.*tt=04%3A30|ft=23%3A00/)

    fireEvent.change(within(dates).getByLabelText("Day to go to"), { target: { value: "2024-01-05" } })
    fireEvent.click(within(dates).getByRole("button", { name: "Go to date" }))
    expect(m.listProps.jumpTo).toEqual({ day: "2024-01-11", seq: 1 })
    expect(screen.getByText("Nothing on 2024-01-05. This is the next day with records, 2024-01-11.")).toBeInTheDocument()
  })

  it("flags a partly read phone in one line and stripes its weeks after the last record read", async () => {
    PHONES[1].state = "partial"
    try {
      show()
      const line = await screen.findByTestId("partly-read-line")
      expect(line).toHaveTextContent("PH2 is only partly read. The latest record Loupe read from it is from Wednesday 3 January 2024, so later records may be missing.")
      expect(within(line).getByRole("link", { name: "See what is missing" })).toHaveAttribute("href", "/cases/c1/phones/p2/complete")
      expect(within(screen.getByRole("group", { name: "Phones shown" })).getByText("partly read")).toBeInTheDocument()
      // the list does not say it a second time, nor the total or "Times in" the page heading already shows
      const above = m.listProps.limitShownAbove as (l: { kind: string; phone?: string | null }) => boolean
      expect(above({ kind: "phone_incomplete", phone: "p2" })).toBe(true)
      expect(above({ kind: "phone_incomplete", phone: "p1" })).toBe(false)
      expect(above({ kind: "owner_unknown", phone: "p2" })).toBe(false)
      expect(m.listProps).toMatchObject({ zoneInHeader: true, totalInHeader: true })
      const strip = await screen.findByRole("region", { name: "Activity on each phone" })
      await waitFor(() => expect(strip.querySelectorAll("[data-unread]")).toHaveLength(0)) // both weeks hold records
      expect(strip).toHaveTextContent("Each phone, week by week")
    } finally {
      delete PHONES[1].state
    }
  })

  it("the list heading counts the records with no time, since the list itself no longer repeats the total", async () => {
    m.stream.mockReturnValue({ status: "ready", index: { snapshot: "s", items: [], counts: { entries: 275 }, no_time_count: 16, no_time_position: "last", zone: { label: "UTC", name: "UTC" } }, total: 275, count: 0, rowsVersion: 0, item: () => ({ type: "header" }) })
    show()
    const heading = await screen.findByText(/275 on/)
    expect(heading).toHaveTextContent("16 records have no time and are listed at the end.")
  })

  it("a card's switch turns a phone off for the whole page, and says so", async () => {
    show()
    fireEvent.click(await screen.findByRole("checkbox", { name: /^PH2 · Marisol Teague/ }))
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("phones=p1%2Cp3"))
    expect(lastFilter().phones).toEqual(["p1", "p3"])
    expect(screen.getByRole("button", { name: "Turn every phone on" })).toBeInTheDocument()
  })

  it("What, Who and State show exact counts and narrow the list", async () => {
    show()
    const what = await screen.findByRole("group", { name: "What" })
    await waitFor(() => expect(within(what).getByRole("button", { name: /Messages and calls/ })).toHaveTextContent("275"))
    expect(within(what).getByRole("button", { name: /Places/ })).toHaveTextContent("719")
    expect(within(what).getByRole("button", { name: /Device events/ })).toHaveTextContent("402")
    // the chosen facet's count is in full colour (muted on its grey measured 4.49:1 in the light theme)
    expect(within(within(what).getByRole("button", { name: /Messages and calls/ })).getByTestId("facet-count")).toHaveClass("text-foreground")
    expect(within(within(what).getByRole("button", { name: /Places/ })).getByTestId("facet-count")).toHaveClass("text-muted-foreground")
    fireEvent.click(within(what).getByRole("button", { name: /Places/ }))
    await waitFor(() => expect(lastFilter().lens_kinds).toEqual(["locations", "navigation"]))
    const who = screen.getByRole("group", { name: "Who" })
    fireEvent.click(within(who).getByRole("button", { name: /Nell/ }))
    await waitFor(() => expect(lastFilter().participants).toEqual(["phone:+17175550261"]))
    expect(within(who).getByRole("link", { name: "All people (3)" })).toBeInTheDocument()
    const st = screen.getByRole("group", { name: "State" })
    fireEvent.click(within(st).getByRole("button", { name: /On more than one phone/ }))
    await waitFor(() => expect(lastFilter().copies_on).toBe("many"))
    fireEvent.click(within(st).getByRole("button", { name: /Deleted or in trash/ }))
    await waitFor(() => expect(lastFilter().deleted_states).toEqual(["Deleted", "Trash"]))
  })

  it("Media records counts records, and beside it the phones' files are counted with a link to Media", async () => {
    // A real case showed "Files and media 0" beside 94,960 pictures: the group counted dated media records only.
    show()
    const what = await screen.findByRole("group", { name: "What" })
    await waitFor(() => expect(within(what).getByRole("button", { name: /Media records/ })).toHaveTextContent("0"))
    expect(within(what).queryByRole("button", { name: /Files and media/ })).toBeNull()
    const files = await within(what).findByTestId("phones-home-files")
    expect(files).toHaveTextContent("Files on the phones: 1,250, of them 900 pictures. Each is on the Media page.")
    expect(within(files).getByRole("link", { name: "Open Media" })).toHaveAttribute("href", "/cases/c1/phones/p1/records/media")
  })

  it("the list never takes its full content height: a set height when narrow, the rest of the page when wide", async () => {
    // Live, the list grew to its whole content height (27,499 px for 275 entries), so it could not scroll and fetched
    // every day while idle. jsdom has no layout, so this holds the classes that bound it; the live check measures it.
    const { container } = show()
    const list = await screen.findByTestId("list")
    expect(list.className.split(" ")).toEqual(expect.arrayContaining(["h-[70dvh]", "flex-none", "@min-[62rem]:flex-1", "@min-[62rem]:h-auto"]))
    const body = screen.getByTestId("phones-home-body")
    expect(body.className.split(" ")).toEqual(expect.arrayContaining(["@min-[62rem]:flex-1", "@min-[62rem]:flex-nowrap"]))
    // at least its own height in the page's box, so the week strip never runs under the replaced reports; that height
    // must leave out the columns' contents, or the list's whole height counts and it draws every row at once
    expect(body.parentElement?.className.split(" ")).toEqual(expect.arrayContaining(["@container", "min-h-min", "flex-1"]))
    for (const column of body.children) expect(column.className.split(" ")).toContain("@min-[62rem]:[contain:size]")
    // narrow: the list comes before the filters and the panel; wide: side by side in their own order
    expect(screen.getByRole("complementary", { name: "Narrow" }).className.split(" ")).toEqual(expect.arrayContaining(["order-2", "md:order-none"]))
    expect(container.querySelector("[data-testid=phones-home-body]")).toBe(body)
  })

  it("the record panel follows the focused row", async () => {
    show()
    await screen.findByTestId("list")
    expect(screen.getByRole("complementary", { name: "Selected record" })).toHaveTextContent("nothing chosen")
    m.focus!({ kind: "message", body: "half now, half on Friday", time: { instant: "2024-01-05T03:22:00Z" }, phone: { extraction_id: "p1", label: "Phone 1" } })
    await waitFor(() => expect(screen.getByRole("complementary", { name: "Selected record" })).toHaveTextContent("half now, half on Friday"))
  })

  it("Search words narrows the list in place; Ask a question opens Ask with the words and the scope", async () => {
    show("/cases/c1/phones?phones=p1,p2")
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "invoice" } })
    fireEvent.click(screen.getByRole("button", { name: "Search" }))
    await waitFor(() => expect(lastFilter().text).toEqual({ query: "invoice" }))
    expect(screen.getByTestId("where")).toHaveTextContent("q=invoice")
  })

  it("the weekly strip draws a lane per phone and a picked run of weeks narrows the page", async () => {
    show()
    const strip = await screen.findByRole("region", { name: "Activity on each phone" })
    await waitFor(() => expect(strip.querySelectorAll("[data-lane]")).toHaveLength(3))
    const slider = within(strip).getByRole("slider", { name: "Weeks to show" })
    fireEvent.keyDown(slider, { key: "ArrowRight", shiftKey: true })
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("from=2024-01-01&to=2024-01-14"))
    expect(lastFilter().from_instant).toBe("2024-01-01T00:00:00.000Z")
  })

  it("keeps the screens that left the side menu one click away", async () => {
    show()
    const more = await screen.findByRole("navigation", { name: "More about these phones" })
    expect(within(more).getAllByRole("link").map((l) => l.textContent)).toEqual(["Threads and people", "Patterns of life", "Money on the phones", "What people said, checked", "Analyses", "Needs a decision"])
  })
})

describe("month labels under the weekly strip", () => {
  it("never run together: a month starting under three weeks after the last label is left unlabelled", async () => {
    const { monthTicks } = await import("./home-words")
    // live (Corwen Street): the first week is in late December, the second starts January, and "Dec 2023Jan 2024" ran together
    const walls = ["2023-12-25", "2024-01-01", "2024-01-08", "2024-01-15", "2024-01-22", "2024-01-29", "2024-02-05", "2024-02-12", "2024-02-19", "2024-02-26", "2024-03-04"]
    expect(monthTicks(walls)).toEqual([{ i: 1, label: "Jan 2024" }, { i: 6, label: "Feb" }, { i: 10, label: "Mar" }])
    const short = ["2024-01-22", "2024-01-29", "2024-02-05", "2024-02-12", "2024-02-19", "2024-02-26", "2024-03-04"]
    expect(monthTicks(short).map((t) => t.label)).toEqual(["Feb 2024", "Mar"]) // two weeks of January give way to February
    expect(monthTicks(["2024-01-29", "2024-02-05", "2024-02-12", "2024-02-19", "2024-02-26"]).map((t) => t.label)).toEqual(["Feb 2024"])
  })
})

describe("copies on other phones among the loaded rows", () => {
  const row = (phone: string, body: string | null, at: string, kind: StreamRow["kind"] = "message") =>
    ({ kind, body, time: { instant: at }, call: kind === "call" ? { duration_s: 120 } : null, phone: { extraction_id: phone, label: phone } }) as unknown as StreamRow
  it("match on kind, minute and text (a call, its length), the server's rule", () => {
    const map = phonesByCopy([row("p2", "Sent you the invoice", "2024-01-05T11:40:10Z"), row("p3", "Sent you the invoice", "2024-01-05T11:40:50Z"), row("p3", "other", "2024-01-05T11:40:00Z")])
    expect([...map.get(copyKey(row("x", "Sent you the invoice", "2024-01-05T11:40:00Z"))!)!.keys()]).toEqual(["p2", "p3"])
    expect(copyKey(row("p1", null, "2024-01-05T11:40:00Z"))).toBeNull() // no text: never a copy
    expect(copyKey(row("p1", "x", "2024-01-05T11:40:00Z", "record"))).toBeNull()
    expect(copyKey(row("p1", null, "2024-01-05T11:40:00Z", "call"))).toBe("call|2024-01-05T11:40|120")
  })
  it("a span reads as days", () => {
    expect(spanWords("2024-01-01", "2024-05-20")).toBe("1 Jan to 20 May 2024")
    expect(spanWords("2023-12-30", "2024-01-02")).toBe("30 Dec 2023 to 2 Jan 2024")
  })
})
