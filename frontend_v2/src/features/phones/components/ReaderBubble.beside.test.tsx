import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import type { StreamRow } from "../schemas"
import { ReaderBubble } from "./ReaderBubble"

// cf-trans A: English beside the original is a bubble of its own, on the sender's side, with the sender and the time,
// so who said what reads the same as in the original. Synthetic data only.
const person = (name: string, owner: boolean) => ({ identity_key: name, name, name_basis: "name_in_record" as const, identifier: null, is_owner: owner, owner_basis: null, case_names: [] })
const time = { instant: "2024-06-09T12:00:00Z", row: "8:00 AM", full: "June 9, 2024 8:00:00 AM", offset_present: true }
const row = (over: Partial<StreamRow>): StreamRow =>
  ({
    event_uid: "ev1", record_uid: "r1", kind: "message", phone: { extraction_id: "e1", label: "Phone 4" }, app: "WhatsApp", thread: null,
    direction: "incoming", time, from: person("Mateo Synthetic", false), to: [], body: "Hola", subject: null, call: null, attachments: [], flags: [],
    copies: { count: 1, record_uids: ["r1"], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "reviewed", line: "", ...over,
  }) as StreamRow

function show(r: StreamRow, english: React.ReactNode | undefined, namedSenders = true) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ReaderBubble row={r} caseId="c" zone="America/New_York" namedSenders={namedSenders} body={r.body ? <p>{r.body}</p> : null} focused={false} english={english} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("ReaderBubble with English beside (cf-trans A)", () => {
  it("draws the English as a second bubble on the same side, with the sender above it and the time in it", () => {
    show(row({}), <p>Hello</p>)
    const original = screen.getByTestId("message-body")
    const english = screen.getByTestId("english-bubble")
    expect(original).toHaveTextContent("Hola")
    expect(english).toHaveTextContent("Hello")
    expect(english).toHaveAttribute("lang", "en")
    // both bubbles take the sender's side and colour: the same classes as the original's
    expect(english.className).toContain("rounded-bl-sm")
    expect(original.className).toContain("rounded-bl-sm")
    expect(english.parentElement!.parentElement!.className).toContain("justify-start")
    // the sender is named over each bubble (the second only shows when the columns are side by side)
    expect(screen.getAllByTestId("bubble-sender")).toHaveLength(2)
    expect(screen.getAllByTestId("bubble-time")).toHaveLength(2)
    // at phone width the English sits under the original and says what it is
    expect(english).toHaveTextContent("English translation")
  })

  it("puts the owner's English on the owner's side", () => {
    show(row({ direction: "outgoing", from: person("Owner Synthetic", true) }), <p>See you</p>, false)
    const english = screen.getByTestId("english-bubble")
    expect(english.className).toContain("rounded-br-sm")
    expect(english.parentElement!.parentElement!.className).toContain("justify-end")
    expect(screen.queryAllByTestId("bubble-sender")).toHaveLength(0) // a one-to-one chat names nobody over a bubble
  })

  it("a message with nothing to translate keeps only its original bubble; a call stays one slim line", () => {
    show(row({ body: null, attachments: [{ file_uid: null, filename: "image-1", category: "image/", verification: "record_only", mechanism: "attachment_record" }] }), null)
    expect(screen.getByTestId("message-body")).toBeInTheDocument()
    expect(screen.queryByTestId("english-bubble")).toBeNull()
  })

  it("a call is the same slim line with English on", () => {
    show(row({ kind: "call", body: null, call: { words: "Call, 2 minutes" } as StreamRow["call"] }), null)
    expect(screen.getByTestId("call-line")).toBeInTheDocument()
    expect(screen.queryByTestId("english-bubble")).toBeNull()
  })

  it("without English the message is one bubble, as before", () => {
    show(row({}), undefined)
    expect(screen.queryByTestId("english-bubble")).toBeNull()
    expect(document.querySelector("[data-beside]")).toBeNull()
  })
})
