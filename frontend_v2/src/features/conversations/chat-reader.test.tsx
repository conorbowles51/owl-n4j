import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import type { StreamItem, UseStream } from "@/features/phones/hooks/use-stream"
import type { StreamRow, ThreadRow } from "@/features/phones/schemas"
import { StreamList } from "@/features/phones/components/StreamList"
import { shownAttachments } from "@/features/phones/lib/chat-side"
import { viewFromSearch, viewToFilter, viewToSearch } from "@/features/phones/lib/filter-url"
import { fileTab, missingWords } from "./chat-files-words"
import { initialsOf, lastWords, rowMeta } from "./chat-list-words"
import { ThreadList } from "./ThreadList"

// pd-chat (3 Dec 2026), synthetic rows only: the conversation reader of the Chat design.
vi.mock("@tanstack/react-virtual", async (orig) => ({
  ...(await orig<typeof import("@tanstack/react-virtual")>()),
  useVirtualizer: ({ count }: { count: number }) => ({
    getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, start: 60 * index, key: index })),
    getTotalSize: () => 60 * count,
    scrollToIndex: () => {},
    measureElement: () => {},
    range: { startIndex: 0, endIndex: count - 1 },
  }),
}))
vi.mock("@/features/phones/mentions/marks-store", () => ({
  useMentionMarks: (_c: string, r: string) =>
    r === "r1" ? [{ id: "m1", kind: "money", kind_label: "Money", start: 0, end: 4, phrase: "half now, half on Friday", outcome: null, outcome_label: "Can't tell", state: "open", read_by: null }] : [],
}))

const owner = { identity_key: "o", name: "Priya Synthetic", name_basis: "name_in_record" as const, identifier: null, is_owner: true, owner_basis: "report", case_names: [] }
const other = { identity_key: "n", name: "Nell Synthetic", name_basis: "name_in_record" as const, identifier: null, is_owner: false, owner_basis: null, case_names: [] }
const time = { instant: "2024-01-06T03:02:00Z", row: "10:02 PM", full: "Fri, Jan 5, 2024, 10:02:00 PM", offset_present: true }
const row = (i: number, over: Partial<StreamRow>): StreamRow =>
  ({
    event_uid: `ev${i}`, record_uid: `r${i}`, kind: "message", phone: { extraction_id: "e1", label: "PH1" }, app: "WhatsApp", thread: { thread_key: "t", title: "Nell" },
    direction: "incoming", time, from: other, to: [owner], body: null, subject: null, call: null, attachments: [], flags: [],
    copies: { count: 1, record_uids: [`r${i}`], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "reviewed", line: "", ...over,
  }) as StreamRow

const ROWS = [
  row(0, { direction: "outgoing", from: owner, to: [other], body: "leaving now. did you get it?" }),
  row(1, { body: "half now, half on Friday" }),
  row(2, { body: "don’t text me about it. call", flags: ["Deleted"] }),
  row(3, { kind: "call", body: null, call: { duration_s: 240, status: "Established", video: false, words: "Call, 4 min 0 s, answered" } }),
]

function show(rows: StreamRow[]) {
  const items: StreamItem[] = [
    { type: "header", segment: 0 } as StreamItem,
    ...rows.map((r, i) => ({ type: "row", segment: 0, offset: i, row: r, state: "loaded", windowKey: "0|0" }) as StreamItem),
  ]
  const stream = {
    status: "ready", error: null, index: null, segments: [{ day: "2024-01-05", header: "Friday, January 5, 2024", zoneLabel: "Eastern Time", count: rows.length }], count: items.length, total: rows.length,
    notice: null, item: (i: number) => items[i], rowsVersion: 1, ensure: vi.fn(), retry: vi.fn(), reload: vi.fn(), positionOf: () => null, allRows: async () => [],
    checkSnapshot: async () => true, setFocused: vi.fn(),
  } as unknown as UseStream
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <StreamList stream={stream} caseId="c" caseName="Synthetic" filterWords="none" zoneName="Eastern Time" zone="America/New_York" layout="chat"
          reader={{ namedSenders: false }} onOpenRecord={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("the conversation reader", () => {
  it("shows a day pill, the time inside each bubble, no toolbar or explanation above the first message", () => {
    show(ROWS)
    expect(screen.getByRole("heading", { name: "Friday, January 5, 2024" })).toBeInTheDocument()
    // the old day bar's Previous day / Next day buttons and the ring sentence are gone from above the messages
    expect(screen.queryByRole("button", { name: "Previous day" })).toBeNull()
    expect(screen.queryByTestId("reading-note")).toBeNull()
    expect(screen.getByTestId("stream-toolbar").className).toContain("sr-only")
    const bodies = screen.getAllByTestId("message-body")
    expect(within(bodies[0]).getByTestId("bubble-time")).toHaveTextContent("10:02 PM")
    // a one-to-one chat names no sender over each bubble; the side is said to screen readers
    expect(screen.queryAllByTestId("bubble-sender")).toHaveLength(0)
    expect(bodies[0]).toHaveTextContent("Sent by the phone's owner:")
  })

  it("labels a deleted message at its top and shows a call as one slim line", () => {
    show(ROWS)
    expect(screen.getByTestId("bubble-deleted")).toHaveTextContent("Deleted on the phone, recovered")
    const call = screen.getByTestId("call-line")
    expect(call).toHaveTextContent("4 min 0 s, answered")
    expect(screen.getAllByTestId("message-body")).toHaveLength(3)
  })

  it("keeps a model's reading off the page until the message is pointed at or chosen, and labels it as Loupe's", () => {
    show(ROWS)
    const hover = screen.getAllByTestId("bubble-hover")[1]
    expect(hover.className).toContain("hidden")
    expect(within(hover).getByText("Read by Loupe · not checked")).toBeInTheDocument()
    expect(within(hover).getByRole("link", { name: "Check it against the case" })).toHaveAttribute("href", "/cases/c/phones/mentions?mention=m1")
    expect(within(hover).getByRole("button", { name: "Open its record" })).toBeInTheDocument()
    fireEvent.click(screen.getAllByTestId("message-body")[1])
    expect(screen.getAllByTestId("bubble-hover")[1].className).not.toContain("hidden")
  })
})

describe("the chat list", () => {
  const t = (over: Partial<ThreadRow>): ThreadRow => ({
    thread_key: "k", phone: { extraction_id: "e1", label: "PH1" }, app: "WhatsApp", chat_type: "OneOnOne", thread_kind: "chat", title: "Nell Synthetic",
    participants: [], participant_count: 2, first_instant: "2024-01-03T12:00:00Z", last_instant: "2024-05-14T12:00:00Z", last_full: "", event_count: 312, event_count_total: 312,
    deleted_count: 31, has_unreadable: false, review: null, tab: "chats", last_text: "ok see you there", last_kind: "message", call_threads: [], ...over,
  })

  it("shows each row's last message, its date, the count and how many were deleted", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <div style={{ height: 600, display: "flex", flexDirection: "column" }}>
          <ThreadList threads={[t({})]} total={1} open={null} multiPhone={false} byName={false} onPick={vi.fn()} zone="America/New_York" noun="Chats" />
        </div>
      </QueryClientProvider>,
    )
    const opt = within(screen.getByRole("listbox", { name: "Chats (1)" })).getByRole("option")
    expect(opt).toHaveTextContent("ok see you there")
    expect(within(opt).getByTestId("thread-date")).toHaveTextContent("May 14, 2024")
    expect(opt).toHaveTextContent("WhatsApp · 312 messages · 31 deleted")
  })

  it("says what a last event was when it has no words, and gives two letters for the round mark", () => {
    expect(lastWords(t({ last_text: null, last_kind: "call", tab: "calls" }))).toBe("A call")
    expect(lastWords(t({ last_text: null }))).toBe("A message with no text")
    expect(rowMeta(t({ tab: "calls", event_count: 6, deleted_count: 0 }))).toBe("WhatsApp · 6 calls")
    expect(initialsOf("Nell Ashby")).toBe("NA")
    expect(initialsOf("+1 717-555-0188")).toBe("88")
    expect(initialsOf("Mom")).toBe("M")
  })
})

describe("files in a chat", () => {
  it("never draws a file as missing beside the same file that is shown (UXP-01)", () => {
    const shown = shownAttachments([
      { file_uid: "f1", filename: "IMG_4471.jpg" },
      { file_uid: null, filename: "img_4471.JPG" },
      { file_uid: null, filename: "PTT-1.opus" },
    ])
    expect(shown.map((a) => a.filename)).toEqual(["IMG_4471.jpg", "PTT-1.opus"])
  })

  it("puts each file in its tab and says plainly what a missing one is", () => {
    expect(fileTab({ category: "Image", filename: "a.jpg" })).toBe("pictures")
    expect(fileTab({ category: null, filename: "b.mp4" })).toBe("pictures")
    expect(fileTab({ category: null, filename: "PTT-1.opus" })).toBe("audio")
    expect(fileTab({ category: null, filename: "c.pdf" })).toBe("documents")
    const words = missingWords({ filename: "PTT-20240209.opus", verification: "missing", category: null })
    expect(words).toBe("A voice note or sound (PTT-20240209.opus). The report names it, but the production does not hold it.")
    expect(words).not.toContain("cannot be shown")
    // the call notes: the reason from the report's own fields comes first
    expect(missingWords({ filename: "IMG_1.jpg", verification: "missing", category: "Image", absence: { kind: "deleted_on_phone", label: "Deleted on the phone", words: "The report marks it as deleted, and it holds no copy of the file." } }))
      .toBe("Deleted on the phone: a picture (IMG_1.jpg). The report marks it as deleted, and it holds no copy of the file.")
  })
})

describe("the conversation's address", () => {
  it("keeps the tab and the calls by outcome in the link, and asks for a chat's calls", () => {
    const v = viewFromSearch("?thread=t1&call_status=Missed,not-recorded")
    expect(v.list).toBe("calls")
    expect(viewToSearch(v)).toContain("call_status=Missed%2Cnot-recorded")
    const f = viewToFilter("c", v, "UTC")
    expect(f.call_statuses).toEqual(["Missed", null])
    expect(f.with_calls).toBeUndefined()
    const chat = viewToFilter("c", viewFromSearch("?thread=t1"), "UTC")
    expect(chat.threads).toEqual(["t1"])
    expect(chat.with_calls).toBe(true)
    expect(viewFromSearch("?list=groups").list).toBe("groups")
  })
})
