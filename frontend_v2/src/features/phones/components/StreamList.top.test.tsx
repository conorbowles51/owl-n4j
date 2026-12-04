import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import type { StreamItem, UseStream } from "../hooks/use-stream"
import type { StreamRow } from "../schemas"
import { StreamList } from "./StreamList"

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count }: { count: number }) => ({
    getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, start: 100 * index })),
    getTotalSize: () => 100 * count,
    scrollToIndex: () => {},
    measureElement: () => {},
    range: { startIndex: 0, endIndex: count - 1 },
  }),
}))
vi.mock("../common/TimesIn", () => ({ TimesIn: () => <span>Times in</span> }))

// Several phones together: the page heading says the total, the undated count and the ring's meaning, and a line above
// the list flags a partly read phone. The list then starts with its first record, without saying any of it again;
// a limit the page does not state (a phone with no known owner) still shows.
const time = { instant: "2024-06-09T12:00:00Z", row: "8:00 AM", full: "June 9, 2024 8:00:00 AM", offset_present: true }
const row = {
  event_uid: "ev0", record_uid: "r0", kind: "message", phone: { extraction_id: "e1", label: "Phone 4" }, app: "WhatsApp", thread: { thread_key: "t", title: "Mateo" },
  direction: "unknown", time, from: null, to: [], body: "Synthetic hello", subject: null, call: null, attachments: [], flags: ["Mapped by the system, not yet confirmed"],
  copies: { count: 1, record_uids: ["r0"], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "applied_unconfirmed", line: "",
} as unknown as StreamRow
const items: StreamItem[] = [{ type: "row", segment: 0, offset: 0, row, state: "loaded", windowKey: "0|0" }]
const index = {
  case_id: "c", snapshot: "s", complete: false, items: [], counts: { events: 1, records: 1, collapsed_copies: 0 }, no_time_count: 16, no_time_position: "last",
  zone: { mode: "case", name: "UTC", label: "UTC" },
  limits: [
    { kind: "phone_incomplete", phone: "e2", message: "Phone 2's report could only be partly read. Results from Phone 2 are incomplete. See Phone summary." },
    { kind: "owner_unknown", phone: "e3", message: "No owner is known for Phone 3." },
  ],
}
const stream = {
  status: "ready", error: null, index, segments: [], count: 1, total: 1, notice: null, item: (i: number) => items[i], rowsVersion: 1,
  ensure: vi.fn(), retry: vi.fn(), reload: vi.fn(), positionOf: () => null, allRows: async () => [], checkSnapshot: async () => true, setFocused: vi.fn(),
} as unknown as UseStream

function show(extra: Partial<Parameters<typeof StreamList>[0]>) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <StreamList stream={stream} caseId="c" caseName="Synthetic" filterWords="none" zoneName="UTC" zone="UTC" {...extra} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("StreamList under a page heading that already says it", () => {
  it("by default says the total, the undated count, every limit and the ring's meaning above the rows", () => {
    show({})
    expect(screen.getByTestId("stream-total")).toHaveTextContent("1 message (incomplete)")
    expect(screen.getByTestId("stream-undated")).toHaveTextContent("16 messages have no time")
    expect(screen.getByTestId("stream-limits")).toHaveTextContent("Phone 2's report could only be partly read")
    expect(screen.getByTestId("reading-note")).toBeInTheDocument()
  })

  it("leaves out what the page states, keeps a limit the page does not, and the empty toolbar takes no room", () => {
    show({ zoneInHeader: true, totalInHeader: true, limitShownAbove: (l) => l.kind === "phone_incomplete" && l.phone === "e2" })
    expect(screen.queryByTestId("stream-total")).toBeNull()
    expect(screen.queryByTestId("stream-undated")).toBeNull()
    expect(screen.queryByTestId("reading-note")).toBeNull()
    const limits = screen.getByTestId("stream-limits")
    expect(limits).not.toHaveTextContent("partly read")
    expect(limits).toHaveTextContent("No owner is known for Phone 3.")
    const toolbar = screen.getByTestId("stream-toolbar")
    expect(toolbar).toBeEmptyDOMElement()
    expect(toolbar.className.split(" ")).toContain("empty:hidden")
  })

  it("shows no limits box when the page states every limit", () => {
    show({ totalInHeader: true, limitShownAbove: () => true })
    expect(screen.queryByTestId("stream-limits")).toBeNull()
  })
})
