import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import type { StreamRow } from "../schemas"
import { ChatBubble } from "./ChatBubble"

// lx-walkfix A and B (independent walk of 2 Dec): a bubble is never empty, a found file is never also called missing,
// an attachment the report records without a file says what it was, and "the report does not say whether this was
// deleted" is not shown at all.
const other = { identity_key: "m", name: "Mateo Synthetic", name_basis: "name_in_record" as const, identifier: null, is_owner: false, owner_basis: null, case_names: [] }
const time = { instant: "2024-06-09T12:00:00Z", row: "8:00 AM", full: "June 9, 2024 8:00:00 AM", offset_present: true }
const row = (over: Partial<StreamRow>): StreamRow =>
  ({
    event_uid: "ev1", record_uid: "r1", kind: "message", phone: { extraction_id: "e1", label: "Phone 4" }, app: "WhatsApp", thread: null,
    direction: "incoming", time, from: other, to: [], body: null, subject: null, call: null, attachments: [], flags: [],
    copies: { count: 1, record_uids: ["r1"], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null }, interpretation_level: "reviewed", line: "", ...over,
  }) as StreamRow

function show(r: StreamRow) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ChatBubble row={r} caseId="c" zone="America/New_York" body={r.body ? <p>{r.body}</p> : null} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("ChatBubble after the 2 Dec walk", () => {
  it("says in words that a message holds nothing but its sender and time", () => {
    show(row({ flags: ["Deletion state unknown"] }))
    expect(screen.getByTestId("bubble-nothing")).toHaveTextContent("No text. The report records only who sent it and when.")
    expect(screen.queryByText(/does not say whether this was deleted/)).toBeNull()
    expect(screen.queryByText(/Deletion state unknown/)).toBeNull()
  })

  it("shows an attachment the report records without a file: what it was, its name and its web address", () => {
    show(row({ attachments: [{ file_uid: null, filename: "image-1", category: "image/", verification: "record_only", mechanism: "attachment_record", url: "https://cdn.example/1.jpg" }] }))
    expect(screen.queryByTestId("bubble-nothing")).toBeNull()
    expect(screen.getByTestId("attachment-record-only")).toHaveTextContent("The report records a picture (image-1) but holds no copy of the file. It gives only where the file was online:")
    expect(screen.getByText("https://cdn.example/1.jpg")).toBeInTheDocument()
  })

  it("never says the report lacks a file that is in the production's folders", () => {
    show(row({ attachments: [{ file_uid: null, filename: "PTT-1.opus", category: null, verification: "in_folders", mechanism: "tagged_file" }] }))
    expect(screen.getByTestId("attachment-missing")).toHaveTextContent("A file at that path is in the production's folders")
    expect(screen.queryByText(/but the report does not include it/)).toBeNull()
  })

  it("shows a file found only in the production's folders from there, and says where it came from", () => {
    const entry = { extraction_id: "e1", relpath: "files/Audio/PTT-1.opus" }
    show(row({ attachments: [
      { file_uid: null, filename: "PTT-1.opus", category: null, verification: "in_folders", mechanism: "tagged_file", entry },
      { file_uid: null, filename: "IMG-2.jpg", category: null, verification: "in_folders", mechanism: "tagged_file", entry: { extraction_id: "e1", relpath: "files/Image/IMG 2.jpg" } },
    ] }))
    expect(screen.queryByTestId("attachment-missing")).toBeNull()
    expect(screen.queryByText(/cannot be shown here/)).toBeNull()
    const sound = screen.getByLabelText("Listen to PTT-1.opus")
    expect(sound.getAttribute("src")).toBe("/api/phones/media-entry/content?case_id=c&extraction_id=e1&relpath=files%2FAudio%2FPTT-1.opus")
    expect(screen.getByAltText("IMG-2.jpg").getAttribute("src")).toBe("/api/phones/media-entry/thumbnail?case_id=c&extraction_id=e1&relpath=files%2FImage%2FIMG+2.jpg")
    expect(screen.getAllByText("From the production's folders. The report's list of files does not include it.")).toHaveLength(2)
  })
})
