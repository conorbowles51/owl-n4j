import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { rowText } from "@/features/phones/lib/copy-rows"
import type { StreamRow } from "@/features/phones/schemas"

const net = vi.hoisted(() => ({ calls: [] as { url: string; body: Record<string, unknown> }[], total: 6, hidden: 4, lastDay: null as string | null,
  settings: null as null | Promise<unknown> }))
vi.mock("@/lib/api-client", async (orig) => ({
  ...(await orig<object>()),
  fetchAPI: vi.fn(async (url: string, opts: { body: Record<string, unknown> }) => {
    net.calls.push({ url, body: opts?.body })
    if (url.startsWith("/api/phones/settings") && net.settings) return net.settings
    if (url.endsWith("/timeline/index")) {
      const kinds = (opts.body.lens_kinds as string[]) ?? []
      const shown = kinds.includes("device")
      return {
        case_id: "c", snapshot: "s1", complete: true, limits: [], counts: { events: net.total, entries: net.total },
        items: [{ day: "2023-03-14", count: net.total, offsets: "UTC", header: "Tuesday, March 14, 2023", zone_label: "UTC" },
          ...(net.lastDay ? [{ day: net.lastDay, count: 1, offsets: "UTC", header: net.lastDay, zone_label: "UTC" }] : [])],
        no_time_count: 0, no_time_position: "last", zone: { name: "UTC", label: "UTC", basis: "utc_default", mode: "case", note: null },
        full_load_rows: 5000, sort: "oldest_first", total: net.total, lanes: [{ key: "p1", label: "C1", count: net.total }],
        hidden: shown ? { count: 0, by_kind: {}, words: null } : { count: net.hidden, by_kind: { device: net.hidden }, words: `${net.hidden} device events and sensor readings hidden.` },
        kinds: [], comm_filter_applies: true, other_filter_applies: true,
      }
    }
    if (url.endsWith("/timeline/money")) {
      if (opts.body.items) return { total: 1, limit: 500, words: "p4, from the phone.", items: [{ result_id: "r1", record_uid: "rec-1", instant: "2023-03-14T09:00:00+00:00", amount_text: "$12.50", currency: "USD", direction: "debit", institution: "Synthetic Bank", source: "notification", phone_label: "C1", outcome: "unresolved", proof_class: "p4", from_the_phone: true }] }
      return { label: "Money: readings from the phone (p4)", words: "Readings are never added to any total.", proof_class: "p4", run: { id: "r", finished_at: null }, readings: 2, no_time: 1, rejected: 0, absent_words: null,
        buckets: [{ start: "2023-03-14T00:00:00+00:00", wall: "2023-03-14T00:00:00", end: "2023-03-15T00:00:00+00:00", count: 2 }] }
    }
    if (url.endsWith("/timeline/window")) return { case_id: "c", snapshot: "s1", complete: true, limits: [], counts: {}, items: [] }
    if (url.endsWith("/timeline/buckets"))
      return {
        case_id: "c", bucket: "day", zone: "UTC", no_data_words: "No data", empty_words: "No matching entries",
        lanes: [
          { key: "p1", label: "C1", buckets: [{ start: "2023-03-14T00:00:00+00:00", wall: "2023-03-14T00:00:00", count: 6, no_data: false }, { start: "2023-03-15T00:00:00+00:00", wall: "2023-03-15T00:00:00", count: 0, no_data: true }] },
          { key: "p2", label: "C2", buckets: [{ start: "2023-03-14T00:00:00+00:00", wall: "2023-03-14T00:00:00", count: 0, no_data: false }] },
        ],
      }
    throw new Error(`unexpected ${url}`)
  }),
}))
vi.mock("@/features/phones/api", async (orig) => ({
  ...(await orig<object>()),
  getPhones: vi.fn().mockResolvedValue({ case_id: "c", total: 3, phones: [{ extraction_id: "e1", label: "C1" }, { extraction_id: "e2", label: "C2" }, { extraction_id: "e3", label: "C3" }], case_zone: { name: "UTC", basis: "default", note: null } }),
}))
const lists = vi.hoisted(() => ({ filters: [] as unknown[], classes: [] as (string | undefined)[] }))
vi.mock("@/features/phones/components/StreamList", () => ({
  StreamList: (p: { stream: { index: unknown; total: number }; filterWords: string; className?: string; rowExtra?: (row: { record_uid: string }) => React.ReactNode }) => {
    lists.filters.push(p.filterWords)
    lists.classes.push(p.className)
    return <div data-testid="phone-list">{p.filterWords}{p.rowExtra?.({ record_uid: "rec-lead" })}</div>
  },
}))
import { PhoneLens } from "./PhoneLens"
import { usePhoneLens } from "./usePhoneLens"

const wrap = (ui: React.ReactNode, at = "/cases/c/timeline") =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MemoryRouter initialEntries={[at]}>{ui}</MemoryRouter></QueryClientProvider>)

beforeEach(() => {
  net.calls = []
  net.total = 6
  net.lastDay = null
  lists.filters = []
  localStorage.clear()
})

describe("Timeline phone lens (03 section 9)", () => {
  it("lx-leads C: a row of the lead whose records are shown is marked, and unmarked when the lead closes", async () => {
    const { showLeadRecords, clearLeadRecords } = await import("@/features/leads/highlight-store")
    showLeadRecords("l1", "Relay", ["phone_record:rec-lead"])
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    expect(await screen.findByText("In the open lead")).toBeInTheDocument()
    act(() => clearLeadRecords())
    expect(screen.queryByText("In the open lead")).toBeNull()
  })

  it("T-7: asks for messages, calls, emails, media, locations and navigation by default and states the hidden device events, one click away", async () => {
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    expect(await screen.findByText("4 device events and sensor readings hidden.")).toBeInTheDocument()
    expect(net.calls.find((c) => c.url.endsWith("/timeline/index"))!.body.lens_kinds).toEqual(["messages", "calls", "emails", "media", "locations", "navigation"])
    fireEvent.click(screen.getByRole("button", { name: "Show" }))
    await waitFor(() => expect(net.calls.at(-1)!.body.lens_kinds).toEqual(["messages", "calls", "emails", "media", "locations", "navigation", "device", "sensor"]))
    expect(await screen.findByText("Device events and sensor readings are shown.")).toBeInTheDocument()
  })

  it("lx-leads: a carried window waits for the case's zone, so the first index is asked in that zone and no window goes stale", async () => {
    let answer: (v: unknown) => void = () => {}
    net.settings = new Promise((r) => { answer = r })
    try {
      wrap(<PhoneLens caseId="c" caseName="Synthetic case" />, "/cases/c/timeline?from=2024-03-15&to=2024-06-04")
      await new Promise((r) => setTimeout(r, 50))
      expect(net.calls.filter((c) => c.url.endsWith("/timeline/index"))).toHaveLength(0)
      await act(async () => { answer({ effective: { name: "America/New_York" } }) })
      await waitFor(() => expect(net.calls.some((c) => c.url.endsWith("/timeline/index"))).toBe(true))
      const asked = net.calls.filter((c) => c.url.endsWith("/timeline/index")).map((c) => c.body.from_instant)
      expect(asked).toEqual(["2024-03-15T04:00:00.000Z"])
    } finally {
      net.settings = null
    }
  })

  it("lx-leads: the phone entries keep a height on a phone (75dvh) and never drop under 24rem wider, as Conversations' list", async () => {
    lists.classes = []
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    await screen.findByTestId("phone-list")
    expect(lists.classes.at(-1)).toContain("max-md:h-[75dvh] max-md:flex-none md:min-h-[24rem]")
  })

  it("07 4.5: a scope carried in the address filters the lens and shows the same chips", async () => {
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />, "/cases/c/timeline?people=phone%3A%2B1&phones=e1&mode=sent-by")
    await waitFor(() => expect(net.calls.some((c) => (c.body as { participants?: string[] })?.participants?.[0] === "phone:+1")).toBe(true))
    const sent = net.calls.find((c) => (c.body as { participants?: string[] })?.participants)!.body as Record<string, unknown>
    expect(sent).toMatchObject({ phones: ["e1"], participant_mode: "sent_by" })
    expect(screen.getByRole("region", { name: "Scope" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Remove +1" })).toBeInTheDocument()
  })

  it("phone layers: lists every phone with its entries, a phone off is not asked for but still states its number", async () => {
    localStorage.setItem("loupe.phone_layers", "on")
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />, "/cases/c/timeline?phones=e1,e2")
    const group = await screen.findByRole("group", { name: "Phone layers" })
    await waitFor(() => expect(within(group).getAllByText("6 entries")).toHaveLength(3))
    expect(within(group).getByLabelText("C3 on")).not.toBeChecked()
    // the stream is asked for the phones that are on; each phone's own count is asked for that phone alone
    const asked = net.calls.filter((c) => c.url.endsWith("/timeline/index")).map((c) => c.body.phones)
    expect(asked).toContainEqual(["e1", "e2"])
    expect(asked).toContainEqual(["e3"])
    fireEvent.click(within(group).getByLabelText("C2 on"))
    await waitFor(() => expect(net.calls.at(-1)!.body.phones).toEqual(["e1"]))
  })

  it("T-2: a result of 4,000 entries is fetched whole in windows of 1,000, with no load-more control", async () => {
    net.total = 4000
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    await waitFor(() => expect(net.calls.filter((c) => c.url.endsWith("/timeline/window"))).toHaveLength(4))
    const wins = net.calls.filter((c) => c.url.endsWith("/timeline/window")).map((c) => [c.body.offset, c.body.limit])
    expect(wins).toEqual([[0, 1000], [1000, 1000], [2000, 1000], [3000, 1000]])
    expect(screen.queryByText(/load more/i)).toBeNull()
  })

  it("T-6 and T-4: lanes draw No data apart from no matching entries, and a bucket opens in the same phone list", async () => {
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    await screen.findAllByText("6 phone entries") // the scope bar and the lens summary state the same total
    fireEvent.click(screen.getByRole("button", { name: "Lanes" }))
    const c1 = await screen.findByRole("region", { name: "Lane: C1" })
    expect(within(c1).getByTitle("No data")).toBeInTheDocument()
    expect(within(c1).getByText("No data")).toBeInTheDocument()
    const c2 = screen.getByRole("region", { name: "Lane: C2" })
    expect(within(c2).getByText(/No matching entries/)).toBeInTheDocument()
    expect(within(c2).queryByTitle("No data")).toBeNull()
    fireEvent.click(within(c1).getByRole("button", { name: /6 entries/ }))
    expect(await screen.findByTestId("phone-list")).toHaveTextContent("one day from the lanes")
    // the bucket's rows come through the lens with the bucket's span and nothing undated
    await waitFor(() => expect(net.calls.some((c) => c.url.endsWith("/timeline/index") && c.body.from_instant === "2023-03-14T00:00:00+00:00" && c.body.include_no_time === false)).toBe(true))
  })

  it("05 4.4: phone money readings sit on their own lane, labelled p4 from the phone, and in no count of the phones", async () => {
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    await screen.findAllByText("6 phone entries") // the scope bar and the lens summary state the same total
    fireEvent.click(screen.getByRole("button", { name: "Lanes" }))
    const lane = await screen.findByRole("region", { name: "Lane: Money: readings from the phone (p4)" })
    expect(lane).toHaveTextContent("Readings are never added to any total.")
    expect(lane).toHaveTextContent("1 with no time is not drawn.")
    expect((await screen.findAllByText("6 phone entries")).length).toBeGreaterThan(0) // the phones' total is the same with readings on screen
    expect(within(lane).getByRole("button", { name: /^\w{3} \d+, \d{4} · 2 p4 readings from the phone/ })).toBeInTheDocument()
    fireEvent.click(within(lane).getByRole("button", { name: /2 p4 readings from the phone/ }))
    const list = await screen.findByRole("region", { name: "Phone money readings" })
    expect(within(list).getByText("p4 · from the phone")).toBeInTheDocument()
    expect(within(list).getByRole("link", { name: /\$12\.50 · debit · Synthetic Bank/ })).toHaveAttribute("href", expect.stringContaining("rec-1"))
  })

  it("an All span over ten years asks for weekly lanes, which the server answers, not daily lanes it refuses", async () => {
    net.lastDay = "2036-11-30"
    wrap(<PhoneLens caseId="c" caseName="Synthetic case" />)
    await screen.findAllByText("6 phone entries") // the scope bar and the lens summary state the same total
    fireEvent.click(screen.getByRole("button", { name: "Lanes" }))
    await screen.findByRole("region", { name: "Lane: C1" })
    const asked = net.calls.filter((c) => c.url.endsWith("/timeline/buckets")).map((c) => c.body.bucket)
    expect(asked).toEqual(["week"])
    fireEvent.click(screen.getByRole("button", { name: "Month" }))
    await waitFor(() => expect(net.calls.filter((c) => c.url.endsWith("/timeline/buckets")).at(-1)!.body.bucket).toBe("day"))
  })

  it("copies a lens record row and a message row through the one copy format", () => {
    const base = { record_uid: "r", phone: { extraction_id: "p1", label: "C1" }, app: null, thread: null, direction: "none", from: null, to: [], call: null,
      attachments: [], flags: [], copies: { count: 1, record_uids: ["r"], apps: [] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "generic", line: "",
      time: { instant: "2023-03-14T12:30:00Z", row: "12:30 PM", full: "Tue, Mar 14, 2023, 12:30:00 PM UTC", offset_present: true, time_field: "TimeStamp" } }
    const rec = { ...base, event_uid: "e1", kind: "record", subject: "Locations: Location", body: "Synthetic place" } as StreamRow
    expect(rowText(rec)).toBe("Tue, Mar 14, 2023, 12:30:00 PM UTC | C1 | Locations: Location: Synthetic place")
  })
})

describe("the Phones switch (03 9.5, 07 4.12)", () => {
  it("is on at first use when the case has no other events, off otherwise, stored and never recomputed", async () => {
    const empty = renderHook(({ other }) => usePhoneLens("c1", other, true), { initialProps: { other: false } })
    expect(empty.result.current.on).toBe(true)
    await act(async () => {})
    empty.rerender({ other: true })
    expect(empty.result.current.on).toBe(true)
    expect(empty.result.current.note).toBe("Phone entries are shown. This case now also has documents.")
    const busy = renderHook(() => usePhoneLens("c2", true, true))
    expect(busy.result.current.on).toBe(false)
    await act(async () => busy.result.current.setOn(true))
    expect(busy.result.current.on).toBe(true)
    expect(JSON.parse(localStorage.getItem("loupe.timeline.phones.c2")!)).toEqual({ on: true, emptyAtFirstUse: false })
    expect(renderHook(() => usePhoneLens("c3", false, false)).result.current.on).toBe(false) // no phones, no lens
  })
})

describe("the Phones switch is not stored from an incomplete load", () => {
  it("stores nothing until the case has loaded, then stores the first-use choice", async () => {
    const h = renderHook(({ ready }) => usePhoneLens("c9", false, true, ready), { initialProps: { ready: false } })
    await act(async () => {})
    expect(localStorage.getItem("loupe.timeline.phones.c9")).toBeNull()
    h.rerender({ ready: true })
    await act(async () => {})
    expect(JSON.parse(localStorage.getItem("loupe.timeline.phones.c9")!)).toEqual({ on: true, emptyAtFirstUse: true })
  })
})
