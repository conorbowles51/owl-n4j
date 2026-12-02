import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, within } from "@testing-library/react"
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

// lx-chatreader: one conversation reads as a chat. The owner's messages on one side, the others' on the other, each
// sender named; the "mapped by the system" label is a quiet mark, not words on every row; attachments are in place.
const owner = { identity_key: "o", name: "Desmond Synthetic", name_basis: "name_in_record" as const, identifier: null, is_owner: true, owner_basis: "report", case_names: [] }
const other = { identity_key: "m", name: "Mateo Synthetic", name_basis: "name_in_record" as const, identifier: null, is_owner: false, owner_basis: null, case_names: [] }
const time = { instant: "2024-06-09T12:00:00Z", row: "8:00 AM", full: "June 9, 2024 8:00:00 AM", offset_present: true }
const row = (i: number, over: Partial<StreamRow>): StreamRow =>
  ({
    event_uid: `ev${i}`, record_uid: `r${i}`, kind: "message", phone: { extraction_id: "e1", label: "Phone 4" }, app: "WhatsApp", thread: { thread_key: "t", title: "Mateo" },
    direction: "unknown", time, from: null, to: [], body: null, subject: null, call: null, attachments: [], flags: ["Mapped by the system, not yet confirmed"],
    copies: { count: 1, record_uids: [`r${i}`], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "applied_unconfirmed", line: "", ...over,
  }) as StreamRow

const ROWS = [
  row(0, { direction: "outgoing", from: owner, to: [other], body: "Synthetic hello from the owner" }),
  row(1, { from: other, to: [owner], body: "Synthetic reply", attachments: [{ file_uid: "f1", filename: "PTT-20240609-0001.opus", category: "Audio", verification: "match", mechanism: "m" }, { file_uid: "f2", filename: "IMG-2.jpg", category: "Image", verification: "match", mechanism: "m" }] }),
  row(2, { from: other, to: [owner], body: null, flags: ["Mapped by the system, not yet confirmed", "Deleted"], attachments: [{ file_uid: null, filename: "IMG-1.jpg", category: "Image", verification: "missing", mechanism: "m" }] }),
  row(3, { from: null, to: [], body: "Synthetic orphan" }),
]
const items: StreamItem[] = ROWS.map((r, i) => ({ type: "row", segment: 0, offset: i, row: r, state: "loaded", windowKey: "0|0" }))
const stream: UseStream = {
  status: "ready", error: null, index: null, segments: [], count: items.length, total: items.length, notice: null, item: (i) => items[i], rowsVersion: 1,
  ensure: vi.fn(), retry: vi.fn(), reload: vi.fn(), positionOf: () => null, allRows: async () => [], checkSnapshot: async () => true, setFocused: vi.fn(),
}

function show(layout?: "chat" | "rows") {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <StreamList stream={stream} caseId="c" caseName="Synthetic" filterWords="none" zoneName="Eastern Time" zone="America/New_York" layout={layout} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("StreamList as a chat", () => {
  it("puts the owner's messages on one side and the others' on the other, each sender named", () => {
    const { container } = show("chat")
    const sides = [...container.querySelectorAll("[data-side]")].map((e) => e.getAttribute("data-side"))
    expect(sides).toEqual(["owner", "other", "other", "unknown"])
    const senders = screen.getAllByTestId("bubble-sender").map((e) => e.textContent)
    expect(senders[0]).toMatch(/Desmond Synthetic.*phone owner/)
    expect(senders[1]).toMatch(/Mateo Synthetic/)
    expect(senders[3]).toBe("Who sent this is not recorded in the report")
  })

  it("shows the reading label as one quiet mark per message, not as words", () => {
    show("chat")
    expect(screen.queryByText("Mapped by the system, not yet confirmed")).toBeNull()
    expect(screen.getAllByTestId("reading-mark")).toHaveLength(4)
    // a tap shows the words, for a touch screen with no hover
    fireEvent.click(screen.getAllByTestId("reading-mark")[0])
    expect(screen.getByRole("note")).toHaveTextContent(/No person has checked that rule for this phone yet/)
  })

  it("plays a voice note in place, marks a deleted message and says when a file is not in the extraction", () => {
    show("chat")
    // one press on the player itself; nothing is fetched before it
    const player = screen.getByLabelText("Listen to PTT-20240609-0001.opus")
    expect(player.tagName).toBe("AUDIO")
    expect(player).toHaveAttribute("preload", "none")
    expect(player.getAttribute("src")).toBe("/api/phones/media/f1/content?case_id=c")
    // a picture's preview is loaded by the browser, lazily, and opens large on a press
    const thumb = screen.getByAltText("IMG-2.jpg")
    expect(thumb).toHaveAttribute("src", "/api/phones/media/f2/thumbnail?case_id=c")
    expect(thumb).toHaveAttribute("loading", "lazy")
    expect(screen.queryByText(/\[attachment:/)).toBeNull()
    // deleted is a small mark explained on hover, and in words on a tap; never a line inside the bubble
    const mark = screen.getByTestId("bubble-deleted")
    expect(mark).toHaveTextContent(/^Deleted$/)
    expect(mark.getAttribute("title")).toMatch(/^Deleted on the phone, recovered by the extraction/)
    expect(within(screen.getAllByTestId("message-body")[2]).queryByText(/recovered by the extraction/)).toBeNull()
    expect(within(screen.getByTestId("attachment-missing")).getByText(/IMG-1\.jpg\), but that file is not in the extraction/)).toBeInTheDocument()
  })

  it("shows the reading label as a ring on Search and Timeline rows too, explained once, other labels in words", () => {
    show()
    expect(document.querySelector("[data-side]")).toBeNull()
    expect(screen.queryByText("Mapped by the system, not yet confirmed")).toBeNull()
    expect(screen.getAllByTestId("reading-mark")).toHaveLength(4)
    expect(screen.getAllByTestId("reading-note")).toHaveLength(1)
    expect(screen.getByText("Deleted")).toBeInTheDocument()
    fireEvent.click(screen.getAllByTestId("reading-mark")[0])
    expect(screen.getByRole("note")).toHaveTextContent(/No person has checked that rule for this phone yet/)
  })
})
