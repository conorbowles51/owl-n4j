import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"

/** Screen 17 (pd-mentions): one sentence on the reading, filters by topic and by what the check found with the
 * server's counts, rows with the words marked, what Loupe read (marked "Read by Loupe") and what was found with its
 * source, the actions, a link landing on its row, the export keeping the marker, and one batched request for marks.
 * Invented data. */
const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))
vi.mock("../phones-query", () => ({ phonesQuery: () => ({ queryKey: ["phones", "c1"], queryFn: async () => ({ phones: [{ extraction_id: "p1", label: "Phone 1" }, { extraction_id: "p2", label: "Phone 2" }] }) }) }))
vi.mock("../common", async (orig) => {
  const real = await orig<typeof import("../common")>()
  const tag = (id: string, n: number) => ({ id, tag: `PH${n}`, number: n, name: n === 1 ? "Ada Quill" : null, confirmed: true, shortName: `PH${n}`, label: `Phone ${n}`, model: null, active: true })
  const phones = [tag("p1", 1), tag("p2", 2), tag("p3", 3)]
  return { ...real, PhonePageHeader: ({ actions }: { actions?: React.ReactNode }) => <div>{actions}</div>,
    useViewZone: () => ({ zone: "UTC", caseZone: "UTC", own: null, caseBasis: "case_setting", loaded: true }),
    useCasePhoneTags: () => ({ phones, active: phones, byId: new Map(phones.map((p) => [p.id, p])), loading: false }) }
})
vi.mock("../ui/use-phone-scope", () => ({ useUrlScope: () => ({ scope: { phones: [] }, apply: () => undefined }) }))

import MentionsPage from "./MentionsPage"
import { mentionsCsv, readingSentence, textsWords } from "./mentions-words"
import { MentionMark } from "./MentionMark"

const mention = (id: string, outcome: string, label: string, phrase: string, body: string) => ({
  id, kind: "travel", kind_label: "Travel", phrase, start: body.indexOf(phrase), end: body.indexOf(phrase) + phrase.length, body,
  record_uid: `r-${id}`, record_kind: "message", at: "2025-03-05T19:12:00Z", phone: "p1", phone_label: "Phone 1",
  copies: [{ record_uid: `r-${id}`, phone: "p1", phone_label: "Phone 1" }, { record_uid: `s-${id}`, phone: "p2", phone_label: "Phone 2" }],
  app: "WhatsApp", from: "Ada Quill", to: ["Ben Rook"], who: ["Ada Quill"], with: [], when: { start: "2025-03-07T18:00:00Z", end: "2025-03-08T04:00:00Z" },
  where: { name: "Gull Cabin", located: true }, how: "driving", amounts_minor: [], words: ["Gull Cabin"], reader: "rules", state: "read",
  read_by: "Read by Loupe · not confirmed", corrected_fields: [], original: null, decided_by: null, decided_at: null,
  outcome, outcome_label: label, basis: "2 independent sources agree", why: "Phone 1 is at Gull Cabin.", checked_at: "2025-03-06T00:00:00Z",
  topic: "places", topic_label: "Places and travel",
  check: outcome === "contradicts" ? "contradicted" : outcome === "fits_strongly" ? "supported" : "nothing",
  check_label: outcome === "contradicts" ? "Contradicted" : outcome === "fits_strongly" ? "Supported" : "Nothing found",
  read_text: "A trip to Gull Cabin, by Ada Quill, Fri 7 Mar 2025 18:00 to 23:00.",
  found: outcome === "cant_tell" ? null : { text: outcome === "contradicts" ? "Ada Quill's phone is elsewhere at all 2 positions." : "GULL FUEL, $40.00, on Fri, Mar 7.", source: "places", source_label: outcome === "contradicts" ? "Places" : "Financial", ref: outcome === "contradicts" ? "phone_record:x1" : "financial_transaction:t9", ref_label: outcome === "contradicts" ? "Ada · Wed, Mar 5, 2:05 PM" : "Payment Mar 7", refs_total: 1, more: 0 },
  match: null, look_day: "2025-03-07", english: null as null | { text: string; corrected_by: string | null; machine: boolean },
})

const list = {
  counts: [{ kind: "travel", label: "Travel", fits: 1, against: 1, unknown: 0, total: 2 }, { kind: "money", label: "Money", fits: 0, against: 0, unknown: 3, total: 3 }],
  total: 3, shown: 3, offset: 0, all: 5, focus: null as string | null,
  topics: [{ topic: "money", label: "Money", n: 2 }, { topic: "places", label: "Places and travel", n: 3 }, { topic: "meetings", label: "Meetings and plans", n: 0 }, { topic: "home_away", label: "Home or away", n: 0 }, { topic: "sent", label: "Sent or deleted", n: 0 }],
  checks: [{ check: "supported", label: "Supported", n: 1 }, { check: "contradicted", label: "Contradicted", n: 1 }, { check: "nothing", label: "Nothing found", n: 3 }, { check: "not_checked", label: "Not checked yet", n: 0 }],
  mentions: [mention("m2", "contradicts", "Contradicts", "in bed all day", "Not coming in, in bed all day"),
    mention("m1", "fits_strongly", "Fits, fairly strongly", "I'll drive up Friday night", "Gull Cabin this weekend? I'll drive up Friday night"),
    { ...mention("m3", "cant_tell", "Can't tell", "el taller", "Mañana a las 8 en el taller"), english: { text: "Tomorrow at 8 at the garage", corrected_by: "Ben Rook", machine: false } }],
  phones: [{ phone: "p1", phone_label: "Phone 1", texts: 40, rules: { id: "r", phone: "p1", phone_label: "Phone 1", reader: "rules", status: "done", texts_total: 40, texts_read: 40, mentions_found: 5, model_calls: 0, cost_usd: 0, error: null, started_by: "x", started_at: null, finished_at: null }, model: null, model_estimate: { usd: 0.0021, seconds: 3, basis: "Measured 30 Nov 2026: $0.0315 and 44 s for 600 texts" }, rules_estimate: { usd: 0, seconds: 1, basis: "m" } },
    { phone: "p2", phone_label: "Phone 2", texts: 10, rules: null, model: null, model_estimate: { usd: 0.0005, seconds: 1, basis: "Measured 30 Nov 2026: $0.0315 and 44 s for 600 texts" }, rules_estimate: { usd: 0, seconds: 4, basis: "m" } },
    { phone: "p3", phone_label: "Phone 3", texts: 30, rules: null, model: { id: "r3", phone: "p3", phone_label: "Phone 3", reader: "model", status: "done", texts_total: 30, texts_read: 30, mentions_found: 2, model_calls: 2, cost_usd: 0.004, error: null, started_by: "x", started_at: null, finished_at: null }, model_estimate: { usd: 0.0016, seconds: 2, basis: "m" }, rules_estimate: { usd: 0, seconds: 1, basis: "m" } }],
  how: [{ kind: "travel", label: "Travel", how: "the phone's places on the way" }],
  next_steps: [{ n: 1, title: "Look at “in bed all day” first", why: "Phone 1 was elsewhere.", action: "open_mention", label: "Open the contradiction", mention_id: "m2", primary: true }],
  read_by: "Read by Loupe · not confirmed",
}

const detail = {
  ...mention("m2", "contradicts", "Contradicts", "in bed all day", "Not coming in, in bed all day"),
  checks: [{ source: "places", source_label: "Places", verdict: "contradicts", verdict_label: "Contradicts", text: "Phone 1 is elsewhere at all 2 positions.", note: "Positions are within 10 m.", refs: [{ ref: "phone_record:x1", label: "Ada · Wed, Mar 5, 2:05 PM" }], refs_total: 3, strong: true }],
  would_test: [], window: { start: "2025-03-05T08:00:00Z", end: "2025-03-05T22:00:00Z", label: "Wed 05 Mar 2025 08:00 to 22:00" },
}

function route(url: string) {
  if (url.includes("/phone-mentions/marks")) return Promise.resolve({ marks: { u1: [{ id: "m1", kind: "travel", kind_label: "Travel", start: 0, end: 4, phrase: "made it", outcome: "fits_weakly", outcome_label: "Fits weakly", state: "read", read_by: "Read by Loupe · not confirmed" }] } })
  if (/phone-mentions\/m2$/.test(url)) return Promise.resolve(detail)
  if (url.includes("/elsewhere/statement?part=financial")) return Promise.resolve({ parts: [{ source: "financial", label: "Money", state: "done", searched: "", items: [{ relation: "possible_match", relation_label: "Possible match", text: "$40.00 to Gull Fuel", reason: "Same day; nothing names the people.", citation: { kind: "transaction", id: "t9", label: "Payment Mar 7" } }] }] })
  if (url.includes("/elsewhere/statement")) return Promise.resolve({ parts: [{ source: "x", label: "X", state: "done", searched: "", items: [{ relation: "nothing_found", relation_label: "Nothing found", text: "", reason: "" }] }] })
  if (url.includes("/phone-mentions?")) return Promise.resolve(list)
  return Promise.reject(new Error(`unexpected ${url}`))
}

const wrap = (ui: React.ReactNode, at = "/cases/c1/phones/mentions") => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[at]}><Routes><Route path="/cases/:id/phones/mentions" element={ui} /><Route path="*" element={ui} /></Routes></MemoryRouter>
  </QueryClientProvider>)

describe("What people said, checked against the case", () => {
  it("opens with one sentence on the reading, then filters with the server's counts, then the rows", async () => {
    fetchAPI.mockReset().mockImplementation((url: string) => route(url))
    wrap(<MentionsPage />)
    const sentence = await screen.findByTestId("reading-sentence")
    // fails on the code before: six per-phone rows of reader choices and costs, "Read by word rules"
    expect(sentence).toHaveTextContent("Loupe read the 70 texts on PH1 and PH3 for money, travel, meetings and being home or away, on this server at no charge (PH3 through the model service the case uses, for under $0.01), and checked the 5 mentions it found against the case’s statements, places and documents.")
    expect(sentence).toHaveTextContent("PH2 is not read yet: 10 texts, about 4 seconds.")
    expect(screen.queryByText(/word rules/)).toBeNull()
    expect(screen.queryByRole("button", { name: /model too/ })).toBeNull()
    const filters = screen.getByRole("group", { name: "Filters" })
    expect(within(filters).getByRole("button", { name: "Money 2" })).toBeInTheDocument()
    expect(within(filters).getByRole("button", { name: "Nothing found 3" })).toBeInTheDocument()
    const rows = screen.getAllByRole("listitem")
    expect(rows[0].querySelector("mark")).toHaveTextContent("in bed all day")
    expect(rows[0]).toHaveTextContent("PH2")   // the copy on the other phone is named
    expect(within(rows[0]).getByText("A trip to Gull Cabin, by Ada Quill, Fri 7 Mar 2025 18:00 to 23:00.")).toBeInTheDocument()
    expect(within(rows[0]).getByText("Read by Loupe · not confirmed")).toBeInTheDocument()
    expect(within(rows[0]).getByRole("link", { name: "Open Ada · Wed, Mar 5, 2:05 PM" })).toHaveAttribute("href", "/cases/c1/records/x1")
    expect(within(rows[0]).getByRole("button", { name: "Add to the case" })).toBeInTheDocument()
    expect(within(rows[1]).getByRole("link", { name: "Open Payment Mar 7" })).toHaveAttribute("href", "/cases/c1/financial?view=transactions&payment=t9")
    expect(within(rows[2]).getByText(/English: Tomorrow at 8 at the garage/)).toHaveTextContent("(corrected by Ben Rook)")
    expect(within(rows[2]).getByRole("link", { name: "Look at Mar 7, 2025" })).toHaveAttribute("href", "/cases/c1/phones/p1/day?day=2025-03-07")
  })

  it("filters by topic and check through the server, and reads the unread phone on this server", async () => {
    fetchAPI.mockReset().mockImplementation((url: string, opts?: { method?: string }) =>
      opts?.method === "POST" ? Promise.resolve({ id: "r2", status: "running" }) : route(url))
    wrap(<MentionsPage />)
    fireEvent.click(await screen.findByRole("button", { name: "Money 2" }))
    await waitFor(() => expect(fetchAPI.mock.calls.some(([u]) => String(u).includes("topic=money"))).toBe(true))
    fireEvent.click(screen.getByRole("button", { name: "Contradicted 1" }))
    await waitFor(() => expect(fetchAPI.mock.calls.some(([u]) => String(u).includes("topic=money") && String(u).includes("check=contradicted"))).toBe(true))
    fireEvent.click(screen.getByRole("button", { name: "Read PH2 (no charge)" }))
    await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/cases/c1/phone-mentions/runs", { method: "POST", body: { phone: "p2", reader: "rules" } }))
  })

  it("confirms a match in one click, says not the same, and sets aside as not relevant with Undo", async () => {
    fetchAPI.mockReset().mockImplementation((url: string, opts?: { method?: string }) => opts?.method === "POST" ? Promise.resolve(detail) : route(url))
    wrap(<MentionsPage />)
    const rows = await screen.findAllByRole("listitem")
    fireEvent.click(within(rows[1]).getByRole("button", { name: "Confirm the match" }))
    await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/cases/c1/phone-mentions/m1/decision", { method: "POST", body: { action: "confirm" } }))
    fireEvent.click(within(rows[1]).getByRole("button", { name: "Not the same" }))
    await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/cases/c1/phone-mentions/m1/decision", { method: "POST", body: { action: "not_same" } }))
    fireEvent.click(within(rows[0]).getByRole("button", { name: "Not relevant" }))
    expect(await within(rows[0]).findByText(/set aside as not relevant/)).toBeInTheDocument()
    fireEvent.click(within(rows[0]).getByRole("button", { name: "Undo" }))
    await waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/cases/c1/phone-mentions/m2/decision", { method: "POST", body: { action: "restore" } }))
  })

  it("a link to a message lands on its row, and How it was checked opens the checks in place", async () => {
    fetchAPI.mockReset().mockImplementation((url: string) => (url.includes("/phone-mentions?") ? Promise.resolve({ ...list, focus: "m2" }) : route(url)))
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    wrap(<MentionsPage />, "/cases/c1/phones/mentions?record=r-m2")
    const rows = await screen.findAllByRole("listitem")
    expect(fetchAPI.mock.calls.some(([u]) => String(u).includes("record=r-m2"))).toBe(true)
    await waitFor(() => expect(scrolled).toHaveBeenCalled())
    expect(rows[0].firstElementChild).toHaveClass("ring-2")
    fireEvent.click(within(rows[0]).getByRole("button", { name: "How it was checked" }))
    expect(await within(rows[0]).findByText("Phone 1 is elsewhere at all 2 positions.")).toBeInTheDocument()
    expect(within(rows[0]).getByText("and 2 more")).toBeInTheDocument()
  })

  it("names up to three unread phones and counts the rest, so the sentence stays short", () => {
    const phones = Array.from({ length: 9 }, (_, i) => ({ ...list.phones[1], phone: `q${i}`, texts: 100, rules_estimate: { usd: 0, seconds: 2, basis: "m" } }))
    phones[0] = { ...list.phones[0], phone: "q0" }
    const s = readingSentence({ ...list, phones } as never, (id) => `PH${Number(id.slice(1)) + 1}`)
    expect(s.text).toContain("Loupe read the 40 texts on PH1 for money")
    expect(s.text).toContain("8 more phones are not read yet: 800 texts, about 16 seconds.")
    expect(s.text).not.toContain("PH9")
  })

  it("names what a reading reads and the messages it cannot, so the counts add up to the phone's messages", () => {
    const parts = { messages: 1090, emails: 3, notes: 0, calendar: 1, messages_unread: 3, texts: 1094 }
    const done = { ...list.phones[0].rules!, texts_total: 1094, texts_read: 1094 }
    const s = readingSentence({ ...list, phones: [{ ...list.phones[0], texts: 1094, parts, rules: done }] } as never, () => "C7")
    expect(s.text).toContain("Loupe read the 1,094 texts (1,090 messages, 3 e-mails and 1 calendar entry) on C7")
    expect(s.text).toContain("3 messages have no words or no time, so they are not read.")
    expect(s.text).not.toContain("1,094 messages")
    const running = { ...list.phones[0].rules!, status: "running" as const, texts_total: 1094, texts_read: 600 }
    const r = readingSentence({ ...list, phones: [{ ...list.phones[0], texts: 1094, parts, rules: running }] } as never, () => "C7")
    expect(r.text).toContain("C7 is being read: 600 of 1,094 texts so far.")
    expect(textsWords(260, { messages: 260, emails: 0, notes: 0, calendar: 0, messages_unread: 2, texts: 260 })).toBe("260 messages")
    expect(textsWords(5, { messages: 260, emails: 0, notes: 0, calendar: 0, messages_unread: 2, texts: 260 })).toBe("5 texts")
  })

  it("exports every row with the Read by Loupe marker until a person confirms it", () => {
    const rows = [list.mentions[0], { ...list.mentions[1], state: "confirmed", decided_by: "Ben Rook", decided_at: "2025-03-08T10:00:00Z", match: { decision: "confirmed" as const, ref: "x", ref_label: "y", by: "Ben Rook", at: "2025-03-08T10:00:00Z" } }]
    const csv = mentionsCsv(rows as never, "UTC", (id) => (id === "p1" ? "PH1" : "PH2"))
    const lines = csv.split("\n")
    expect(lines).toHaveLength(3)
    expect(lines[1]).toContain("Read by Loupe · not confirmed")
    expect(lines[2]).toContain("Read by Loupe · confirmed by Ben Rook")
    expect(lines[2]).toContain("Match confirmed by Ben Rook")
  })
})

describe("The mention mark on a message", () => {
  it("asks once for the rows of a moment and links to the mention", async () => {
    fetchAPI.mockReset().mockImplementation((url: string) => route(url))
    wrap(<div><MentionMark caseId="c9" recordUid="u1" /><MentionMark caseId="c9" recordUid="u2" /></div>, "/x")
    const link = await screen.findByRole("link", { name: /Travel.*Fits weakly/ })
    expect(link).toHaveAttribute("href", "/cases/c9/phones/mentions?mention=m1")
    expect(fetchAPI.mock.calls.filter(([u]) => String(u).includes("/marks"))).toHaveLength(1)
    expect(String(fetchAPI.mock.calls[0][0])).toContain("records=u1%2Cu2")
  })

  it("marks the mention as a model's reading wherever it is shown, not only in the chat", async () => {
    // pd-walk, 4 Dec 2026: Search showed "Travel · Fits weakly" under a hit with nothing saying a model read it
    fetchAPI.mockReset().mockImplementation((url: string) => route(url))
    wrap(<MentionMark caseId="c9" recordUid="u1" />, "/x")
    const chip = await screen.findByRole("link", { name: /Travel.*Fits weakly/ })
    const marker = chip.parentElement!.querySelector("[data-read-by-loupe]")
    expect(marker).toHaveAttribute("data-read-by-loupe", "not_checked")
    expect(marker).toHaveTextContent(/Read by Loupe/)
  })
})
