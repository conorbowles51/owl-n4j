import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"

/** Is the phone complete? (pd-trust A to C; backend tests/test_phone_trust.py). Invented data only. */
const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI, ApiError: class extends Error {} }))
vi.mock("../common", async (orig) => ({
  ...(await orig<typeof import("../common")>()),
  PhonePageHeader: () => <div data-testid="header" />,
  useCasePhoneTags: () => ({ byId: new Map([["p1", { tag: "PH2" }]]), active: [], loading: false }),
}))

import CompletePage from "./CompletePage"

const base = "/cases/c1/phones/p1"
const PARTLY = {
  extraction_id: "p1", whole: false, line: "Not complete", records_report: 2441, records_kept: 2441, differences: 0, state: "partial",
  stop: { line: 632, words: "Reading stopped at line 632.", records_read: 2441, last_read_day: "Saturday, June 15, 2024", extracted: null, missing_words: "x", means: "y" },
  rows: [
    { model_type: "Call", reader_name: "Call log", section: "Personal information", name_from: "guide", report: 28, kept: 28, deleted: 0, shown: 28, reason: "Same count.", why: null, link: `${base}/records/Call`, state: "same", state_words: "Same, up to the stop" },
    { model_type: "Password", reader_name: "Password", section: "Other record types", name_from: "type", report: 1, kept: 1, deleted: 0, shown: null, reason: "Same count.", why: null, link: `${base}/records/Password`, state: "stopped", state_words: "Reading stopped in entry 1" },
  ],
  files: { report: 21, kept: 21, same: true, link: `${base}/records/media` },
  answer: { state: "partly", headline: "Partly read. Loupe holds the 2,441 records and 21 files read before the report stopped; the rest of the report is not in Loupe.", detail: "Reading stopped at line 632. How many are missing is not known until it is read again.", means: "Until it is read again, finding nothing on this phone after Saturday, June 15, 2024 does not mean nothing happened." },
  again: { can: false, button: null, words: "Reading it again would stop at the same place: Loupe cannot read past this entry." },
  counted_words: "“In the report” is the report's own count.",
}

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`${base}/complete`]}>
        <Routes><Route path="/cases/:id/phones/:extraction/complete" element={<CompletePage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("Is the phone complete?", () => {
  it("answers first for a partly read phone: what is missing, what it means, and why reading again would not help", async () => {
    fetchAPI.mockImplementation(async (url: string) => (url.includes("/facts/completeness") ? PARTLY : {}))
    show()
    const answer = await screen.findByTestId("complete-answer")
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Is PH2 complete?")
    expect(answer).toHaveTextContent("Partly read.")
    expect(answer).toHaveTextContent("What it means for the case: Until it is read again")
    expect(screen.getByTestId("again-words")).toHaveTextContent("would stop at the same place")
    expect(within(answer).queryByRole("button", { name: "Read it again" })).toBeNull()
    expect(within(answer).getByRole("link", { name: "Tell the system owner" })).toHaveAttribute("href", "/cases/c1/phones/set-up#for-system-owner")
    // the answer comes before the table
    const table = screen.getByTestId("reader-table")
    expect(answer.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it("the table uses Reader's category names, marks the stop, and every Loupe number opens its records", async () => {
    fetchAPI.mockImplementation(async (url: string) => (url.includes("/facts/completeness") ? PARTLY : {}))
    show()
    const row = await screen.findByTestId("reader-row-Password")
    expect(row).toHaveTextContent("Reading stopped in entry 1")
    expect(within(screen.getByTestId("reader-row-Call")).getByRole("link", { name: "28" })).toHaveAttribute("href", `${base}/records/Call`)
    expect(screen.getByTestId("reader-table")).toHaveTextContent("Read part way")
  })

  it("offers Read it again only when the server says it can", async () => {
    fetchAPI.mockImplementation(async (url: string) => (url.includes("/facts/completeness")
      ? { ...PARTLY, again: { can: true, button: "Read it again", words: "An earlier version made this reading." } } : {}))
    show()
    expect(await screen.findByRole("button", { name: "Read it again" })).toBeEnabled()
  })

  it("Check a record yourself finds a record by its entry number, or says why it is not here", async () => {
    fetchAPI.mockImplementation(async (url: string) => {
      if (url.includes("/facts/completeness")) return PARTLY
      if (url.includes("q=12906")) return { query: "12906", how: "number", headline: null, found: [], hits: [], why: "Entry 12,906 is not in Loupe. This phone was read only part way." }
      return { query: "1", how: "number", headline: "Entry 1 of Call log", hits: [], why: null, found: [
        { record_uid: "r1", model_type: "Call", category: "Call log", entry: 1, cellebrite_id: null, title: "Call with Rafa", when: "Sun, Feb 18, 2024, 7:02 PM EST", deleted: false, partial: false, fields: [{ name: "Duration", text: "00:01:05" }], link: "/cases/c1/records/r1" },
      ] }
    })
    show()
    const input = await screen.findByLabelText("Words, record id or entry number from Reader")
    fireEvent.change(input, { target: { value: "1" } })
    fireEvent.click(screen.getByRole("button", { name: "Find" }))
    const res = await screen.findByTestId("record-check-result")
    expect(res).toHaveTextContent("Entry 1 of Call log: Call with Rafa")
    expect(within(res).getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/cases/c1/records/r1")
    fireEvent.change(input, { target: { value: "12906" } })
    fireEvent.click(screen.getByRole("button", { name: "Find" }))
    expect(await screen.findByTestId("record-check-why")).toHaveTextContent("read only part way")
  })

  it("a words hit shows its words, where it sits and its full date, and opens in the chat", async () => {
    fetchAPI.mockImplementation(async (url: string) => {
      if (url.includes("/facts/completeness")) return PARTLY
      return { query: "go today", how: "words", headline: "Found 1 record with these words", found: [], total: 1, why: null, hits: [
        { kind: "message", title: "Phone PH2 · June 2024 extraction", snippet: { before: "they let me ", match: "go today", after: "." }, time: "6:30 PM", record_uid: null, evidence_file_id: null,
          event_uid: "ev1", app: "Telegram", instant: "2024-06-14T22:30:00Z", open: { screen: "conversations", params: { event: "ev1" } } },
      ] }
    })
    show()
    fireEvent.change(await screen.findByLabelText("Words, record id or entry number from Reader"), { target: { value: "go today" } })
    fireEvent.click(screen.getByRole("button", { name: "Find" }))
    const res = await screen.findByTestId("record-check-result")
    expect(res).toHaveTextContent("Telegram message · Fri, Jun 14, 2024")
    expect(within(res).getByRole("link", { name: "Open it in the chat" })).toBeInTheDocument()
  })
})
