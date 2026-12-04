import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { describe, expect, it, vi, beforeEach } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"

const ov = vi.hoisted(() => ({ getOverview: vi.fn(), getOverviewCounts: vi.fn(), renamePhone: vi.fn(), setPhoneOwner: vi.fn() }))
vi.mock("./overview-api", async (orig) => ({ ...(await orig<object>()), ...ov }))
const api = vi.hoisted(() => ({ getProfile: vi.fn() }))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))
const net = vi.hoisted(() => ({ fetchAPI: vi.fn() }))
vi.mock("@/lib/api-client", async (orig) => ({ ...(await orig<object>()), fetchAPI: net.fetchAPI }))
vi.mock("../check/PhoneCheck", () => ({ PhoneCheckLine: () => <p>Synthetic check line</p>, CellebriteTable: () => <p>Synthetic Reader table</p> }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: "editor" } }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true }) }))
vi.mock("../common/use-view-zone", () => ({ useViewZone: () => ({ zone: "America/New_York", caseZone: "America/New_York", own: null }) }))
vi.mock("../common/use-phone-tags", async () => {
  const { tagPhone } = await import("../common/phone-tag")
  const phones = [
    tagPhone({ extraction_id: "e1", label: "C3", owner: { name: "Synthetic Owner" }, standing: "active", tag: "PH2", tag_number: 2 } as never),
    tagPhone({ extraction_id: "e4", label: "C1", owner: { name: "Orrin Ravensworth" }, standing: "active", tag: "PH4", tag_number: 4 } as never),
  ]
  return { useCasePhoneTags: () => ({ phones, active: phones, byId: new Map(phones.map((p) => [p.id, p])), loading: false }) }
})

import PhoneSummaryPage from "./PhoneSummaryPage"
import { OVERVIEW } from "./overview-fixture"
import { COMPLETENESS, COUNTS, OWNER, PEOPLE, SHAPE } from "./facts-fixture"
import { nextSteps } from "./next-steps"
import { bothReadings, dayWords, rankClues } from "./page-words"

const NOT_READ = { phone: "e1", phone_label: "C3", texts: 264, rules: null, model: null, model_estimate: { usd: 0.0139, seconds: 19, basis: "Measured 30 Nov 2026: $0.0315 and 44 s for 600 texts" } }
const DONE_RUN = { id: "r1", phone: "e1", phone_label: "C3", reader: "model", status: "done", texts_total: 264, texts_read: 264, mentions_found: 12, model_calls: 3, cost_usd: 0.01, error: null, started_by: "Synthetic Reviewer", started_at: "2026-11-29T15:00:00Z", finished_at: "2026-11-29T15:01:00Z" }
let mentionPhone: Record<string, unknown> = NOT_READ
let facts: Record<string, unknown>

function route(url: string, init?: { method?: string }) {
  const m = url.match(/\/api\/phones\/e1\/facts\/(\w+)\?/)
  if (m) return Promise.resolve(facts[m[1]])
  if (url.startsWith("/api/cases/case-1/phone-mentions/runs") && init?.method === "POST") return Promise.resolve({ ...DONE_RUN, status: "running" })
  if (url.startsWith("/api/cases/case-1/phone-mentions?")) return Promise.resolve({ counts: [], total: 0, shown: 0, offset: 0, mentions: [], phones: [mentionPhone], how: [], next_steps: [], read_by: "Read by Loupe · not confirmed" })
  return new Promise(() => {})
}

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function page(at = "/cases/case-1/phones/e1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[at]}>
          <Routes><Route path="/cases/:id/phones/:extraction" element={<PhoneSummaryPage />} /><Route path="/cases/:id/phones/search" element={<Where />} /><Route path="*" element={<Where />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe("A phone's own page (pd-phone, Phone.dc.html)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mentionPhone = NOT_READ
    facts = { counts: COUNTS, shape: SHAPE, people: PEOPLE, owner: OWNER, completeness: COMPLETENESS }
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, device: { ...OVERVIEW.device, extraction_start: "05/20/2024 09:30:00 AM +00:00" } })
    net.fetchAPI.mockImplementation(route)
  })

  it("opens with the name, Rename, the search box and four ways in, Read the conversations first", async () => {
    page()
    expect(await screen.findByRole("heading", { level: 1, name: "iPhone 5s (A1533) · June 2019 extraction" })).toBeTruthy()
    expect(screen.getByRole("button", { name: "Rename" })).toBeTruthy()
    const line = screen.getByTestId("phone-read-line")
    await waitFor(() => expect(line.textContent).toContain("Covers Dec 4, 2023 to May 31, 2024 · extracted May 20, 2024"))
    const ways = ["Read the conversations", "Day by day", "Pictures, video and audio", "Places on a map"].map((name) => screen.getByRole("link", { name }))
    expect(ways.map((a) => a.getAttribute("href"))).toEqual([
      "/cases/case-1/phones/e1/records/conversations", "/cases/case-1/phones/e1/day", "/cases/case-1/phones/e1/records/media", "/cases/case-1/map?phones=e1"])
    expect(ways[0].className).toContain("bg-primary")
    expect(ways[1].className).not.toContain("bg-primary")
    const box = screen.getByRole("searchbox", { name: "Search this phone" })
    fireEvent.change(box, { target: { value: "dock 4" } })
    fireEvent.submit(box.closest("form")!)
    expect((await screen.findByTestId("where")).textContent).toBe("/cases/case-1/phones/search?q=dock%204&phones=e1")
  })

  it("What it holds shows the facts' counts: app parts add up to the messages and every number opens its list", async () => {
    page()
    const holds = await screen.findByRole("region", { name: "What it holds" })
    const msgs = await within(holds).findByRole("link", { name: "Messages: 262" })
    expect(msgs.getAttribute("href")).toBe("/cases/case-1/phones/e1/records/conversations?kinds=message")
    const parts = ["WhatsApp: 122", "Telegram: 62", "Signal: 43", "Native Messages: 35"].map((p) => within(holds).getByRole("link", { name: `Messages, ${p}` }))
    expect(122 + 62 + 43 + 35).toBe(262)
    expect(parts[3].getAttribute("href")).toBe(COUNTS.tiles[0].parts[3].link)
    expect(within(holds).queryByText(/App not named/)).toBeNull()
    // a tile of several lists opens its parts; an empty kind says so
    expect(within(holds).getByRole("link", { name: "Deleted, recovered: 2" }).getAttribute("href")).toBe("/cases/case-1/phones/e1/records/conversations?kinds=message&deleted=only")
    expect(within(holds).getByRole("link", { name: "Deleted, recovered, Messages: 2" })).toBeTruthy()
    expect(within(screen.getByTestId("tile-audio")).getByText("None in the report")).toBeTruthy()
  })

  it("Week by week links each week, the busiest day and the longest gap", async () => {
    page()
    const weeks = await screen.findByRole("region", { name: "Week by week" })
    expect((await within(weeks).findByRole("link", { name: "Busiest day: Sunday, December 31, 2023, 7 records" })).getAttribute("href")).toBe("/cases/case-1/phones/e1/day?day=2023-12-31")
    expect(within(weeks).getByRole("link", { name: "Nothing recorded Feb 11 to Feb 25, 2024: see the days around it" }).getAttribute("href")).toBe("/cases/case-1/phones/e1/day?day=2024-02-10")
    // a long button wraps on a phone-width screen instead of running past the card
    expect(within(weeks).getByRole("link", { name: /^Busiest day/ }).parentElement!.className).toContain("[&>a]:whitespace-normal")
    expect(within(weeks).getByText("May 31, 2024")).toBeTruthy()
    const bars = within(weeks).getAllByRole("listitem")
    expect(bars).toHaveLength(SHAPE.weeks.length)
    expect(within(weeks).getByRole("link", { name: /^Week of Jan 29, 2024: \d+ records$/ }).getAttribute("href")).toBe(SHAPE.weeks[0].link)
  })

  it("lists the people it is in touch with most, each count opening its messages or calls", async () => {
    page()
    const people = await screen.findByRole("region", { name: "Who this phone is in touch with most" })
    expect((await within(people).findByRole("link", { name: "Everyone on this phone (10)" })).getAttribute("href")).toBe(PEOPLE.everyone_link)
    expect(within(people).getAllByRole("listitem")).toHaveLength(5)
    expect(within(people).getByRole("link", { name: "107 messages" }).getAttribute("href")).toBe(PEOPLE.items[0].messages_link)
    expect(within(people).getByRole("link", { name: "15 calls" }).getAttribute("href")).toBe(PEOPLE.items[0].calls_link)
    expect(within(people).getAllByText("Last on May 31, 2024").length).toBeGreaterThan(0)
  })

  it("Whose phone names who confirmed the owner, ranks clues with their source, and offers Change the owner", async () => {
    page()
    const whose = await screen.findByRole("region", { name: "Whose phone" })
    expect(await within(whose).findByText("Synthetic Owner (live check)")).toBeTruthy()
    expect(within(whose).getByText(/^Confirmed by Loupe jobs \(automated checks\) on Dec 1, 2026/)).toBeTruthy()
    const shown = within(whose).getAllByRole("listitem")
    expect(shown).toHaveLength(4)
    expect(shown.map((li) => li.lastElementChild!.textContent)).toEqual(["Messages it sent", "Device information", "Other phones in this case", "The production"])
    fireEvent.click(within(whose).getByRole("button", { name: "Show all 9 clues" }))
    expect(within(whose).getAllByRole("listitem")).toHaveLength(9)
    expect(within(whose).getAllByRole("link", { name: "Other phones in this case" })[0].getAttribute("href")).toBe("/cases/case-1/phones/4c217697-651a-4678-82d8-d40eb58fabe4")
    fireEvent.click(within(whose).getByRole("button", { name: "Change the owner" }))
    expect(within(whose).getByRole("form", { name: "Set the owner" })).toBeTruthy()
  })

  it("a suggested owner wears Read by Loupe until a person confirms it", async () => {
    facts = { ...facts, owner: { ...OWNER, confirmed: null } }
    page()
    const whose = await screen.findByRole("region", { name: "Whose phone" })
    expect(await within(whose).findByText(/Read by Loupe/)).toBeTruthy()
    expect(within(whose).getByRole("button", { name: "Set the owner" })).toBeTruthy()
  })

  it("Is it complete? states the facts' answer, and where a partly read report stopped", async () => {
    facts = { ...facts, completeness: { ...COMPLETENESS, whole: false, line: "Partly read: reading stopped part way.", stop: { line: 632, words: "Reading stopped at line 632, in Password entry 3.", records_read: 600, last_read_day: "2024-05-01", extracted: null, missing_words: "How many records come after it is not known until the report is read again.", means: "" } } }
    page()
    const card = await screen.findByRole("region", { name: "Is it complete?" })
    expect(await within(card).findByText("Partly read: reading stopped part way.")).toBeTruthy()
    expect(within(card).getByText(/^Reading stopped at line 632, in Password entry 3\. How many records/)).toBeTruthy()
    expect(within(card).getByRole("link", { name: "Compare with Reader, side by side" }).getAttribute("href")).toBe("/cases/case-1/phones/e1/complete")
  })

  it("The extraction prints the extraction time in words, never the report's raw stamp", async () => {
    page()
    const card = await screen.findByRole("region", { name: "The extraction" })
    expect(within(card).getByText("Mon, May 20, 2024, 5:30 AM")).toBeTruthy()
    expect(card.textContent).not.toContain("+00:00")
    expect(within(card).getByText("Cellebrite Physical Analyzer 7.17.1.1")).toBeTruthy()
  })

  it("says a phone's messages were not read yet, with how long and the cost, behind a button", async () => {
    page()
    const card = await screen.findByRole("region", { name: "People, places and money in messages" })
    expect(await within(card).findByText("Not read yet.")).toBeTruthy()
    expect(card.textContent).toContain("Reading its 264 texts with the model takes under a minute and costs about $0.01")
    fireEvent.click(within(card).getByRole("button", { name: "Read them with the model" }))
    await waitFor(() => expect(net.fetchAPI).toHaveBeenCalledWith("/api/cases/case-1/phone-mentions/runs", { method: "POST", body: { phone: "e1", reader: "model" } }))
  })

  it("says when the messages were read, by what, and how many mentions, each marked Read by Loupe", async () => {
    mentionPhone = { ...NOT_READ, model: DONE_RUN }
    page()
    const card = await screen.findByRole("region", { name: "People, places and money in messages" })
    expect(await within(card).findByText(/^Read on Nov 29, 2026 by the model on this server:/)).toBeTruthy()
    expect(card.textContent).toContain("12 mentions in 264 texts")
    expect(within(card).getByText(/Read by Loupe/)).toBeTruthy()
    expect(within(card).getByRole("link", { name: "See what was found" }).getAttribute("href")).toBe("/cases/case-1/phones/mentions?phones=e1")
    expect(within(card).queryByRole("button", { name: "Read them with the model" })).toBeNull()
  })

  it("names the kinds of text read and the messages a reading cannot read", async () => {
    mentionPhone = { ...NOT_READ, texts: 1094, parts: { messages: 1090, emails: 3, notes: 0, calendar: 1, messages_unread: 3, texts: 1094 }, model: { ...DONE_RUN, texts_total: 1094, texts_read: 1094 } }
    page()
    const card = await screen.findByRole("region", { name: "People, places and money in messages" })
    expect(await within(card).findByText(/^Read on Nov 29, 2026/)).toBeTruthy()
    expect(card.textContent).toContain("in 1,094 texts (1,090 messages, 3 e-mails and 1 calendar entry).")
    expect(card.textContent).toContain("3 messages have no words or no time, so they are not read.")
  })

  it("a phone with no texts says so and offers no reading", async () => {
    mentionPhone = { ...NOT_READ, texts: 0 }
    page()
    const card = await screen.findByRole("region", { name: "People, places and money in messages" })
    expect(await within(card).findByText("This phone has no texts to read.")).toBeTruthy()
    expect(within(card).queryByRole("button", { name: "Read them with the model" })).toBeNull()
  })

  it("Next for this phone gives 3 ranked steps from the facts, each opening its records", async () => {
    page()
    const next = await screen.findByRole("region", { name: "Next for this phone" })
    const steps = await within(next).findAllByRole("listitem")
    expect(steps.map((s) => s.querySelector(".font-semibold")!.textContent)).toEqual([
      "Read the 2 deleted messages Loupe recovered", "Look at Sunday, December 31, 2023, the busiest day", "Line this phone up with PH4 (Orrin Ravensworth, owner not confirmed)"])
    expect(within(steps[0]).getByRole("link", { name: "Open the 2" }).getAttribute("href")).toBe("/cases/case-1/phones/e1/records/conversations?kinds=message&deleted=only")
    expect(within(steps[2]).getByRole("link", { name: "Open the 107 messages" }).getAttribute("href")).toBe(PEOPLE.phones[0].messages_link)
  })

  it("leaves out a step whose fact is missing and never invents one", () => {
    const none = nextSteps({ ...COUNTS, tiles: COUNTS.tiles.filter((t) => t.key !== "deleted") } as never, { ...SHAPE, busiest_days: [] } as never, { ...PEOPLE, phones: [] } as never, () => null)
    expect(none).toEqual([])
    const one = nextSteps(undefined, SHAPE as never, undefined, () => null)
    expect(one.map((s) => s.key)).toEqual(["busiest"])
    expect(one[0].why).toBe("7 records: 6 messages and 1 call.")
  })

  it("states both readings of an extraction date whose day and month can be read either way", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, device: { ...OVERVIEW.device, extraction_start: "06/01/2024 09:30:00 AM +00:00" } })
    page()
    const card = await screen.findByRole("region", { name: "The extraction" })
    expect(within(card).getByText("Sat, Jan 6, 2024, 4:30 AM or Sat, Jun 1, 2024, 5:30 AM (the report writes 06/01/2024, which can be read either way)")).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId("phone-read-line").textContent).toContain("extracted Jan 6, 2024 or Jun 1, 2024"))
    expect(bothReadings("05/05/2024 09:30:00 AM +00:00")).toBeNull()
    expect(bothReadings("05/20/2024 09:30:00 AM +00:00")).toBeNull()
  })

  it("ranks one clue of each source first, and reads the server's day words as a date", () => {
    const r = rankClues([{ source: "Accounts", v: 1 }, { source: "Accounts", v: 2 }, { source: "Messages it sent", v: 3 }, { source: "The production", v: 4 }])
    expect(r.map((c) => c.v)).toEqual([3, 4, 1, 2])
    expect(dayWords("Tuesday, December 1, 2026")).toBe("Dec 1, 2026")
    expect(dayWords("someday")).toBe("someday")
  })

  it("an owner link (#set-owner) opens the owner form on the page, not the full summary", async () => {
    page("/cases/case-1/phones/e1#set-owner")
    const whose = await screen.findByRole("region", { name: "Whose phone" })
    expect(await within(whose).findByRole("form", { name: "Set the owner" })).toBeTruthy()
    expect(api.getProfile).not.toHaveBeenCalled()
  })

  it("renames in one step, in place", async () => {
    ov.renamePhone.mockResolvedValue({ decision_id: "d1", label: "Zeno's iPhone", before: null })
    page()
    fireEvent.click(await screen.findByRole("button", { name: "Rename" }))
    const box = screen.getByLabelText("Phone name")
    fireEvent.change(box, { target: { value: "Zeno's iPhone" } })
    fireEvent.submit(box.closest("form")!)
    await waitFor(() => expect(ov.renamePhone).toHaveBeenCalledWith("case-1", "e1", "Zeno's iPhone"))
  })

  it("sets the owner by name with a reason; the number is optional", async () => {
    ov.setPhoneOwner.mockResolvedValue({ decision_id: "d2", owner_identity_keys: [], owner_name: "Ana Synthetic" })
    page()
    const whose = await screen.findByRole("region", { name: "Whose phone" })
    fireEvent.click(await within(whose).findByRole("button", { name: "Change the owner" }))
    const form = screen.getByRole("form", { name: "Set the owner" })
    fireEvent.change(within(form).getByLabelText("Owner's name"), { target: { value: "Ana Synthetic" } })
    expect((within(form).getByRole("button", { name: "Save owner" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(within(form).getByLabelText("How you know, in your own words"), { target: { value: "synthetic reason" } })
    fireEvent.submit(form)
    await waitFor(() => expect(ov.setPhoneOwner).toHaveBeenCalledWith("case-1", "e1", { name: "Ana Synthetic", identityKey: undefined }, "synthetic reason"))
  })

  it("a link to a summary control opens the full summary too", async () => {
    api.getProfile.mockReturnValue(new Promise(() => {}))
    page("/cases/case-1/phones/e1#set-zone")
    await screen.findByTestId("phone-overview")
    await waitFor(() => expect(api.getProfile).toHaveBeenCalled())
  })

  it("points to Set up only when times wait for a zone", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, times_without_zone: 4069 })
    page()
    const line = await screen.findByTestId("phone-zone-wait")
    expect(line.textContent).toContain("4,069 times on this phone were written with no time zone")
    expect(within(line).getByRole("link", { name: "Choose it on Set up" }).getAttribute("href")).toBe("/cases/case-1/phones/set-up?phone=e1")
  })

  it("shows the name and owner at once while a large phone is still being counted", async () => {
    facts = { ...facts, counts: new Promise(() => {}) }
    net.fetchAPI.mockImplementation((url: string, init?: { method?: string }) => (url.includes("/facts/counts") ? new Promise(() => {}) : route(url, init)))
    page()
    expect(await screen.findByRole("heading", { level: 1, name: "iPhone 5s (A1533) · June 2019 extraction" })).toBeTruthy()
    expect(await within(screen.getByRole("region", { name: "Whose phone" })).findByText("Synthetic Owner (live check)")).toBeTruthy()
    expect(within(screen.getByRole("region", { name: "What it holds" })).getByRole("status").textContent).toMatch(/^Reading what this phone holds/)
  })

  it("folds the apps' own entries behind one line under the clues", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, clues: { ...OVERVIEW.clues, app_entries: ["FlurryAPIKey", "secretKey"], app_entries_total: 2 } })
    page()
    const fold = await screen.findByTestId("clues-app-entries")
    expect(fold).not.toHaveAttribute("open")
    expect(within(fold).getByText(/^2 entries the phone's apps saved for themselves/)).toBeInTheDocument()
  })
})
