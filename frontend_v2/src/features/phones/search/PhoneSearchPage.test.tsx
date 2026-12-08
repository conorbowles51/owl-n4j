import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

/** Search every phone (Phones screen 2): counts by kind and phone, highlights, the hit in context, saved
 * differently, next steps. Invented data only. */
const tagList = vi.hoisted(() => ({ slow: false }))
const api = vi.hoisted(() => ({ search: vi.fn(), kind: vi.fn(), elsewhere: vi.fn(), context: vi.fn(), save: vi.fn(), people: vi.fn(), facts: vi.fn() }))
vi.mock("./api", async (orig) => ({
  ...(await orig<typeof import("./api")>()),
  searchPhones: api.search, searchPhonesKind: api.kind, searchPhonesElsewhere: api.elsewhere, hitContext: api.context,
  searchPhonesPeople: api.people,
}))
vi.mock("@/features/search/api", async (orig) => ({ ...(await orig<typeof import("@/features/search/api")>()), saveKeywordList: api.save }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { id: "c1" } }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true }) }))
vi.mock("@/features/phones/hooks/use-collect", () => ({ useCollectTargets: () => ({ data: [] }) }))
vi.mock("@/features/phones/common", async (orig) => {
  const real = await orig<typeof import("@/features/phones/common")>()
  const tag = (id: string, n: number, name: string | null) => ({ id, tag: `PH${n}`, number: n, name, confirmed: true, shortName: `PH${n} · ${name ?? "owner not known"}`, label: `Phone ${n} · May 2024 extraction of a very long name`, model: null, active: true })
  const list = [tag("p1", 1, "Priya Halloran"), tag("p2", 2, "Marisol Teague"), tag("p3", 3, null)]
  return {
    ...real,
    PhonePageHeader: ({ page }: { page?: string }) => <nav aria-label="Where you are">Phones / {page}</nav>,
    useCasePhoneTags: () => (tagList.slow ? { phones: [], active: [], byId: new Map(), loading: true } : { phones: list, active: list, byId: new Map(list.map((p) => [p.id, p])), loading: false }),
    useViewZone: () => ({ zone: "America/New_York", own: null, loaded: true }),
    phoneFactsQuery: (_c: string, id: string) => ({ queryKey: ["facts", id], queryFn: () => api.facts(id) }),
  }
})
vi.mock("@/features/phones/ui/use-phone-scope", async () => {
  const { EMPTY_SCOPE } = await import("@/features/phones/ui/scope")
  return { useUrlScope: () => ({ scope: EMPTY_SCOPE, apply: vi.fn(), presets: [], recent: [], restored: false, notApplied: [] }) }
})
import PhoneSearchPage from "./PhoneSearchPage"
import { dayPath, hasRoute, stepPath, withElsewhere, withPeople } from "./step-path"
import type { NextStep } from "./api"

const phones = [{ extraction_id: "p1", label: "Phone 1" }, { extraction_id: "p2", label: "Phone 2" }, { extraction_id: "p3", label: "Phone 3" }]
const msgHit = {
  kind: "message", title: "Phone 2 WhatsApp message", phone_label: "Phone 2", extraction_id: "p2", time: "12 Mar 2024, 10:14 AM",
  snippet: { before: "Tell ", match: "Pell", after: " the checks are in the drawer" }, record_uid: "r1", evidence_file_id: null,
  event_uid: "e1", thread_key: "t1", thread_title: "Front desk", deleted: true, app: "WhatsApp", instant: "2024-03-12T14:14:00Z",
  matched_in: "words", body: null, english: null,
  sender: { identity_key: "phone:+12025550100", name: "Marisol Teague", name_basis: "case_person", identifier: null, is_owner: true, owner_basis: null, case_names: [] },
  receivers: [{ identity_key: "phone:+12025550199", name: "Front desk", name_basis: "contact_on_this_phone", identifier: null, is_owner: false, owner_basis: null, case_names: [] }],
  open: { screen: "conversations", params: { phone: "p2", thread: "t1", event: "e1", q: "pell" } },
}
/** found through its English (UXP-04): a message, its Spanish words shown, the English marked and labelled */
const englishHit = {
  ...msgHit, title: "Phone 1 WhatsApp message", phone_label: "Phone 1", extraction_id: "p1", event_uid: "e9", record_uid: "r9", deleted: false,
  instant: "2024-01-14T04:40:00Z", matched_in: "english", body: "¿Pell ya sabe?", snippet: { before: "Does ", match: "Pell", after: " know already?" },
  english: { text: "Does Pell know already?", machine: true, language: "Spanish", label: null, machine_text: null, origin: { state: "machine", words: null, confirmed: false }, snippet: { before: "Does ", match: "Pell", after: " know already?" } },
}
const wordHit = {
  kind: "record", title: "Phone 1 DictionaryWord", phone_label: "Phone 1", extraction_id: "p1", masked: true, field_path: "Word", value_index: 0,
  where: "Keyboard learned word", snippet: { before: "Word: ", match: "••••", after: " (hidden; it holds exactly what you typed)" },
  record_uid: "r2", evidence_file_id: null, open: { screen: "record", params: { record_uid: "r2" } },
}
const result = {
  query: "pell", exact: false, short: null, number_digits: null, phones, total: 31,
  kinds: [
    { kind: "messages", label: "Messages", total: 29, by_phone: { p1: 9, p2: 6, p3: 14 }, deleted: 1 },
    { kind: "contacts", label: "Contacts", total: 0, by_phone: { p1: 0, p2: 0, p3: 0 }, deleted: 0 },
    { kind: "typed_words", label: "Typed words", total: 2, by_phone: { p1: 2, p2: 0, p3: 0 }, deleted: 0 },
  ],
  groups: [
    { kind: "messages", label: "Messages", total: 29, items: [msgHit, englishHit], next_cursor: "2" },
    { kind: "typed_words", label: "Typed words", total: 2, items: [wordHit], next_cursor: "1" },
  ],
  saved_differently: [{
    identity_keys: ["phone:+17175550221"], person_id: null, name: "Dorian Pell",
    sentence: "Phone 1: “Dorian (office)”. Phone 2: “D Pell”. Phone 3 is this person's own phone.",
    names: [{ extraction_id: "p1", phone: "Phone 1", names: ["Dorian (office)"] }, { extraction_id: "p2", phone: "Phone 2", names: ["D Pell"] }],
    own_phones: [{ extraction_id: "p3", phone: "Phone 3" }],
  }],
  complete: true, limits: [], not_searched: [],
  next_steps: ([
    { id: "person", rank: 1, title: "Open Dorian Pell across every phone", why: "Saved under different names on 2 phones.", open: { screen: "person", params: { people: "phone:+17175550221", person_id: null } } },
    { id: "deleted", rank: 2, title: "Read the 1 deleted item first", why: "1 of the 31 results was deleted.", open: { screen: "conversations", params: { q: "pell", deleted: "1" } } },
    { id: "ask", rank: 3, title: "Ask a question about these results", why: "31 results on 3 phones.", open: { screen: "ask", params: { q: "pell" } } },
    { id: "keyword_list", rank: 4, title: "Keep watching for “pell”", why: "Saved as a keyword list.", open: { screen: "keyword_list", params: { q: "pell" } } },
  ] as NextStep[]),
}
const corroborate: NextStep = { id: "corroborate", title: "Check it against the rest of the case", why: "The same words are in 21 documents outside the phones.", open: { screen: "corroborate", params: { q: "pell" } } }

function open(url = "/cases/c1/phones/search?q=pell") {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes><Route path="/cases/:id/phones/search" element={<PhoneSearchPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  tagList.slow = false
  api.search.mockResolvedValue(result)
  api.elsewhere.mockResolvedValue({ counts: { documents: 21, payments: 0 }, step: corroborate })
  api.context.mockResolvedValue({ event_uid: "e1", extraction_id: "p2", phone: "Phone 2", thread_key: "t1", thread_title: "Front desk", thread_count: 14, deleted: true, items: [], note: null,
    day: { date: "2024-03-12", from: "2024-03-12T04:00:00Z", to: "2024-03-13T03:59:59.999999Z", zone: "America/New_York" } })
  api.kind.mockResolvedValue({ kind: "messages", label: "Messages", total: 6, items: [msgHit], next_cursor: null, complete: true })
  api.save.mockResolvedValue({})
  api.people.mockResolvedValue({ saved_differently: result.saved_differently, steps: [], people_total: 1, people: [{ ...result.saved_differently[0], saved_differently: true }] })
  api.facts.mockResolvedValue({ stop: { last_read_instant: "2024-03-03T03:00:00Z", last_read_day: "Saturday, March 2, 2024" } })
})

describe("Search every phone", () => {
  it("counts each kind on each phone under short tags, the owner on hover, and each number opens its results", async () => {
    open()
    const table = await screen.findByRole("table")
    const rows = within(table).getAllByRole("row")
    // short tags never wrap; the phone's long label is not in the table (UXP-16)
    expect(rows.map((r) => r.textContent)).toEqual(["Found inPH1PH2PH3All", "Messages1 deleted961429", "Typed words2··2"])
    expect(table.querySelector("[data-phone-tag=PH1]")).toHaveAttribute("title", "PH1 · Priya Halloran")
    expect(table).not.toHaveTextContent("extraction")
    fireEvent.click(within(table).getByRole("button", { name: "6 messages on PH2 · Marisol Teague" }))
    await waitFor(() => expect(api.kind).toHaveBeenCalled())
    expect(api.kind.mock.calls[0][1]).toMatchObject({ q: "pell", phones: ["p2"] })
    expect(api.kind.mock.calls[0][2]).toBe("messages")
    expect(await screen.findByRole("heading", { name: "Messages on PH2 · Marisol Teague · 6" })).toBeInTheDocument()
  })

  it("shows the tags the search carries while the case phone list is still loading, never the report labels (pd-search)", async () => {
    tagList.slow = true
    api.search.mockResolvedValue({ ...result, phones: phones.map((p, i) => ({ ...p, tag: `PH${i + 1}`, tag_number: i + 1 })) })
    open()
    const table = await screen.findByRole("table")
    expect(within(table).getAllByRole("row")[0].textContent).toBe("Found inPH1PH2PH3All")
    expect(table).not.toHaveTextContent("Phone 1")
    expect(table.querySelector("[data-phone-tag=PH2]")).toHaveAttribute("title", "PH2")
  })

  it("shows each hit's words with the match marked, its date and time, its phone and who wrote to whom (UXP-03)", async () => {
    open()
    const results = await screen.findByRole("region", { name: "Results" })
    const row = (await within(results).findAllByRole("button", { pressed: true }))[0]
    expect(row).toHaveTextContent("PH2")
    expect(row).toHaveTextContent("WhatsApp")
    expect(row).toHaveTextContent("Tue, Mar 12, 2024, 10:14 AM")
    expect(row).toHaveTextContent("Marisol Teague → Front desk")
    expect(within(row).getByText("Pell", { selector: "mark" })).toBeInTheDocument()
    expect(row).toHaveTextContent("Tell Pell the checks are in the drawer")
    expect(row).toHaveTextContent("Deleted, recovered")
    expect(within(results).getByText("Hidden value")).toBeInTheDocument()
    expect(screen.queryByText(/hunter|Pellucid/)).toBeNull()
  })

  it("says when a hit has no time recorded, so no row is left without a date or a reason (check 14)", async () => {
    open()
    const typed = within(await screen.findByRole("region", { name: "Results" })).getByRole("region", { name: "Typed words" })
    expect(within(typed).getByRole("button", { pressed: false })).toHaveTextContent("No time recorded")
  })

  it("files a hit found through its English as a message, the Spanish shown and the English marked as Loupe's reading (UXP-04)", async () => {
    open()
    const results = await screen.findByRole("region", { name: "Results" })
    const group = within(results).getByRole("region", { name: "Messages" })
    expect(within(group).getByText("¿Pell ya sabe?")).toBeInTheDocument()
    const english = within(group).getByText("English:").parentElement!.parentElement!
    expect(english).toHaveTextContent("English: Does Pell know already?")
    expect(within(english).getByText("Pell", { selector: "mark" })).toBeInTheDocument()
    expect(english).toHaveTextContent("Read by Loupe")
    // the mark is a button of its own, so it never sits inside the row's button
    expect(english.querySelector("[data-read-by-loupe]")!.parentElement!.closest("button")).toBeNull()
    expect(screen.queryByText(/Text read from photos and audio/)).toBeNull()
  })

  it("puts the person the words name first, with how each phone saves them and Between", async () => {
    open()
    const card = await screen.findByRole("region", { name: "A person named like “pell”" })
    expect(card).toHaveTextContent("Dorian Pell · owner of PH3")
    expect(card).toHaveTextContent("Saved as “Dorian (office)” on PH1, “D Pell” on PH2. The phones save them differently.")
    expect(within(card).getByRole("link", { name: "Between Dorian and…" })).toHaveAttribute("href", "/cases/c1/phones/between?a=phone%3A%2B17175550221")
    const results = screen.getByRole("region", { name: "Results" })
    // the person card comes before the first hit
    expect(results.firstElementChild?.contains(card)).toBe(true)
  })

  it("says when a phone saves the person under other words, which the record count leaves out (task walk T13)", async () => {
    // the words are found on Phone 1 only; Phone 2 saves Dorian as "D Pell", which a word count cannot reach
    const onlyP1 = result.kinds.map((k) => ({ ...k, by_phone: { p1: k.by_phone.p1, p2: 0, p3: 0 } }))
    api.search.mockResolvedValue({ ...result, kinds: onlyP1 })
    open()
    const card = await screen.findByRole("region", { name: "A person named like “pell”" })
    expect(within(card).getByTestId("person-uncounted")).toHaveTextContent(
      "The record count finds the words “pell”, so it leaves out what is saved as “D Pell” on PH2. Read Dorian’s messages to see those too.")
  })

  it("says nothing more when every phone that saves the person is counted", async () => {
    open()
    await screen.findByRole("region", { name: "A person named like “pell”" })
    expect(screen.queryByTestId("person-uncounted")).toBeNull()
  })

  it("opens the chosen hit in context with the design's actions", async () => {
    open()
    await waitFor(() => expect(api.context).toHaveBeenCalledWith("c1", "e1", expect.anything()))
    const pane = screen.getByRole("region", { name: "In context" })
    expect(await within(pane).findByText(/14 messages in this chat · this one is deleted/)).toBeInTheDocument()
    expect(within(pane).getByRole("link", { name: "Open the chat" })).toHaveAttribute("href", expect.stringContaining("/cases/c1/phones/p2/records/conversations?thread=t1&at=e1&hl=pell"))
    expect(within(pane).getByRole("button", { name: "Add to the case" })).toBeInTheDocument()
    expect(within(pane).getByRole("link", { name: "That moment, every phone" })).toHaveAttribute("href", expect.stringContaining("/cases/c1/phones/moment?from=2024-03-12T13%3A44"))
    expect(within(pane).getByRole("button", { name: "Copy with source" })).toBeInTheDocument()
    await waitFor(() => expect(within(pane).getAllByText("Corroborate")).toHaveLength(1))
  })

  it("names the owner's phone by its tag above the owner's messages in context, not the report's long label", async () => {
    // pd-walk, 4 Dec 2026: each of the owner's messages in context began "Owner of iPhone (Phone PH1) · May 2024 extraction: …"
    const owner = { name: "Synthetic Owner", identifier: { kind: "phone", display: "+1 202-555-0101" }, is_owner: true, phone_label: "iPhone (Phone PH2) · May 2024 extraction", phone_tag: "PH2" }
    api.context.mockResolvedValue({ event_uid: "e1", extraction_id: "p2", phone: "Phone 2", thread_key: "t1", thread_title: "Front desk", thread_count: 14, deleted: false, note: null,
      items: [{ event_uid: "e0", from: owner, time: { instant: "2024-03-12T13:40:00Z", row: "1:40 PM" }, flags: [], body: "on my way" }],
      day: { date: "2024-03-12", from: "2024-03-12T04:00:00Z", to: "2024-03-13T03:59:59.999999Z", zone: "America/New_York" } })
    open()
    const pane = await screen.findByRole("region", { name: "In context" })
    const line = await within(pane).findByText(/Owner of PH2: Synthetic Owner \(\+1 202-555-0101\)/)
    expect(line.textContent).not.toContain("May 2024 extraction")
  })

  it("warns when a phone is only partly read, with the last day read", async () => {
    api.search.mockResolvedValue({ ...result, complete: false, limits: [{ kind: "phone_incomplete", phone: "p2", state: "partial", message: "Phone 2's report could only be partly read." }] })
    open()
    expect(await screen.findByText("PH2 is partly read: nothing from it after Mar 2, 2024 is searched yet")).toBeInTheDocument()
  })

  it("ranks the next steps, the corroborate step taking its place when it arrives", async () => {
    api.people.mockResolvedValue({ saved_differently: [], steps: [], people: [], people_total: 0 })
    open()
    const steps = await screen.findByRole("region", { name: "Next steps" })
    await waitFor(() => expect(within(steps).getByText("Check it against the rest of the case")).toBeInTheDocument())
    const titles = within(steps).getAllByRole("listitem").map((li) => li.querySelector("p")?.textContent)
    expect(titles).toEqual(["Open Dorian Pell across every phone", "Read the 1 deleted item first", "Check it against the rest of the case", "Ask a question about these results", "Keep watching for “pell”"])
    fireEvent.click(within(steps).getByRole("button", { name: "Save as a keyword list" }))
    await waitFor(() => expect(api.save).toHaveBeenCalledWith("c1", "pell", ["pell"], false))
  })

  it("says what an empty result means and what to do", async () => {
    api.search.mockResolvedValue({ ...result, total: 0, kinds: [], groups: [], saved_differently: [], next_steps: [] })
    api.people.mockResolvedValue({ saved_differently: [], steps: [], people: [], people_total: 0 })
    open()
    expect(await screen.findByText(/No record on these 3 phones holds “pell”\. Check the spelling/)).toBeInTheDocument()
  })
})

describe("next step links carry the people, phones and period", () => {
  const scope = { phones: ["p1", "p2"], from: "2024-03-01", to: "2024-03-31" }
  it("opens the timeline on the phones and dates the step names", () => {
    const s: NextStep = { id: "empty_phones", title: "", why: "", open: { screen: "timeline", params: { phones: "p3", from: "2024-03-11", to: "2024-06-01" } } }
    expect(stepPath("c1", s, scope)).toBe("/cases/c1/timeline?phones=p3&from=2024-03-11&to=2024-06-01")
  })
  it("opens the deleted items with the search's words and scope", () => {
    expect(stepPath("c1", result.next_steps[1], scope)).toBe("/cases/c1/conversations?q=pell&deleted=1&phones=p1%2Cp2&from=2024-03-01&to=2024-03-31")
  })
  it("puts the person steps first, after a search-again step", () => {
    const [person, ...rest] = result.next_steps
    expect(withPeople(rest, [person]).map((s) => [s.id, s.rank])).toEqual([["person", 1], ["deleted", 2], ["ask", 3], ["keyword_list", 4]])
    const limits = { id: "limits", title: "", why: "", open: { screen: "phones", params: {} } }
    expect(withPeople([limits, ...rest], [person]).map((s) => s.id)).toEqual(["limits", "person", "deleted", "ask", "keyword_list"])
  })
  it("ranks a late step after the person and deleted steps", () => {
    expect(withElsewhere(result.next_steps, corroborate).map((s) => [s.id, s.rank])).toEqual([["person", 1], ["deleted", 2], ["corroborate", 3], ["ask", 4], ["keyword_list", 5]])
  })
  it("links a sibling screen only once its route is in the build", () => {
    expect(hasRoute("phones/search")).toBe(true)
    expect(hasRoute("phones/no-such-screen")).toBe(false)
    const person = stepPath("c1", result.next_steps[0], scope)
    expect(person).toBe(hasRoute("phones/person") ? "/cases/c1/phones/person?people=phone%3A%2B17175550221" : "/cases/c1/conversations?tab=people&people=phone%3A%2B17175550221")
    const day = { date: "2024-03-12", from: "2024-03-12T04:00:00Z", to: "2024-03-13T03:59:59.999999Z", zone: "America/New_York" }
    expect(dayPath("c1", day)).toBe(hasRoute("phones/moment")
      ? "/cases/c1/phones/moment?from=2024-03-12T04%3A00%3A00Z&to=2024-03-13T03%3A59%3A59.999999Z"
      : "/cases/c1/conversations?from=2024-03-12&to=2024-03-12")
  })
})
