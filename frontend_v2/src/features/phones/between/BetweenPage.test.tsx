import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

/** Between two people (pd-search, Between.dc.html; UXP-11). Invented data only. */
const api = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock("@/lib/api-client", async (orig) => ({ ...(await orig<typeof import("@/lib/api-client")>()), fetchAPI: api.fetch }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { id: "c1" } }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: false }) }))
vi.mock("@/features/phones/hooks/use-collect", () => ({ useCollectTargets: () => ({ data: [] }) }))
vi.mock("@/features/phones/common", async (orig) => {
  const real = await orig<typeof import("@/features/phones/common")>()
  const tag = (id: string, n: number, name: string | null) => ({ id, tag: `PH${n}`, number: n, name, confirmed: true, shortName: `PH${n} · ${name ?? "owner not known"}`, label: `Phone ${n}`, model: null, active: true })
  const list = [tag("p1", 1, "Priya Halloran"), tag("p6", 6, "Nell Ashby")]
  return {
    ...real,
    PhonePageHeader: ({ page }: { page?: string }) => <nav aria-label="Where you are">Phones / {page}</nav>,
    useCasePhoneTags: () => ({ phones: list, active: list, byId: new Map(list.map((p) => [p.id, p])), loading: false }),
    useViewZone: () => ({ zone: "America/New_York", own: null, loaded: true }),
  }
})
import { BetweenPage } from "./BetweenPage"

const NELL = "phone:+12025550188"
const PRIYA = "phone:+12025550100"
const DORIAN = "phone:+12025550177"
const owners = [{ extraction_id: "p1", phone: "Phone 1", keys: [PRIYA], name: "Priya Halloran" }, { extraction_id: "p6", phone: "Phone 6", keys: [NELL], name: "Nell Ashby" }]
const label = (key: string, name: string) => ({ identity_key: key, name, name_basis: "case_person", identifier: null, is_owner: false, owner_basis: null, case_names: [] })
const row = (id: string, from: string, name: string, body: string, instant: string) => ({
  event_uid: id, record_uid: `r${id}`, kind: "message", phone: { extraction_id: "p1", label: "Phone 1" }, app: "WhatsApp", thread: null, direction: "incoming",
  time: { instant, row: "", full: "", offset_present: true }, from: label(from, name), to: [], body, subject: null, call: null, attachments: [], flags: [], copies: { count: 1 },
})
const talk = {
  case_id: "c1", person: { name: "Nell Ashby", identifiers: [], name_basis: "case_person", keys: [NELL], own_phones: ["p6"] }, with: { name: "Priya Halloran", keys: [PRIYA] },
  phones: [
    { extraction_id: "p1", label: "Phone 1", owner: "Priya Halloran", is_own: false, owner_key: PRIYA, saved_as: [], messages: 3, calls: 0, first: null, last: null, conversations_href: "" },
    { extraction_id: "p6", label: "Phone 6", owner: "Nell Ashby", is_own: true, owner_key: NELL, saved_as: [], messages: 2, calls: 0, first: null, last: null, conversations_href: "" },
  ],
  zone: "America/New_York",
  summary: { messages: 3, calls: 0, apps: ["WhatsApp"], phones_holding: 2, phones_in_scope: 2, first: "2024-01-06T02:58:00Z", last: "2024-01-12T03:44:00Z", no_time: 0, copies: 5 },
  records: [
    { row: row("e1", NELL, "Nell Ashby", "are you still at the office", "2024-01-06T02:58:00Z"), on: ["p1", "p6"], missing: [], deleted_on: [], copies: [], spread_s: 0, diff: [] },
    { row: row("e2", NELL, "Nell Ashby", "don’t text me about it. call", "2024-01-06T14:14:00Z"), on: ["p1", "p6"], missing: [], deleted_on: ["p1"], copies: [], spread_s: 0, diff: ["deleted"] },
    { row: row("e3", PRIYA, "Priya Halloran", "is it still tomorrow", "2024-01-12T03:44:00Z"), on: ["p1"], missing: [{ extraction_id: "p6", not_recording: false }], deleted_on: [], copies: [], spread_s: 0, diff: ["missing"] },
  ],
  records_total: 3, contacts_total: 3, only: null, offset: 0, limit: 200, compare: [], volume: { bucket: "month", rows: [] },
  differs: [
    { code: "missing", title: "On one phone, missing from another", n: 1, explained: 0, by_phone: { p6: 1 }, explained_by_phone: { p6: 0 }, body: "" },
    { code: "deleted", title: "Deleted on one phone, kept on another", n: 1, body: "1 deleted on Phone 1 and still on Phone 6." },
    { code: "names", title: "Saved under different names", n: 2, body: "“Priya” on Phone 1, “P. Halloran” on Phone 6." },
    { code: "clocks", title: "Clocks disagree", n: 0, body: "Where the same contact is on two phones, the times match to the second (2 contacts)." },
  ],
  places: { own_phones: [], squares: [], observations: 0, words: "" },
  next_steps: [{ code: "open_deleted", rank: 1, title: "Read the 1 contact deleted on one phone that another kept", why: "", action: "Open the 1", filter: "deleted" }],
  rule_words: "",
}

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.search}</p>
}

function open(url: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes><Route path="/cases/:id/phones/between" element={<><BetweenPage /><Where /></>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  api.fetch.mockReset().mockImplementation(async (url: string) => {
    if (url.startsWith("/api/phones/between/choices")) {
      const a = new URL(url, "http://x").searchParams.get("a")
      return {
        case_id: "c1", phones: ["p1", "p6"], owners, people: [{ keys: [DORIAN], name: "Dorian Pell", events: 96 }],
        first: a ? { keys: a.split(","), name: a === NELL ? "Nell Ashby" : "Priya Halloran" } : null,
        often: a === NELL ? [{ keys: [PRIYA], name: "Priya Halloran", messages: 3, calls: 0, n: 3 }, { keys: [DORIAN], name: "Dorian Pell", messages: 90, calls: 6, n: 96 }].sort((x, y) => y.n - x.n) : [],
      }
    }
    if (url.startsWith("/api/phones/person-across")) return talk
    throw new Error(`unexpected ${url}`)
  })
})

describe("Between two people", () => {
  it("opened alone shows the picker and each phone's owner to start from, never a blank page", async () => {
    open("/cases/c1/phones/between")
    expect(screen.getByRole("combobox", { name: "First person" })).toBeInTheDocument()
    expect(screen.getByRole("combobox", { name: "Second person" })).toBeDisabled()
    expect(screen.getByRole("combobox", { name: "Phones" })).toHaveValue("")
    const chip = await screen.findByRole("button", { name: /Nell Ashby/ })
    expect(screen.getByText("Start from a phone's owner:")).toBeInTheDocument()
    fireEvent.click(chip)
    expect(screen.getByTestId("where").textContent).toBe(`?a=${encodeURIComponent(NELL)}`)
  })

  it("offers who the first person is most in touch with, so the second choice is one click", async () => {
    open(`/cases/c1/phones/between?a=${encodeURIComponent(NELL)}`)
    const quick = await screen.findByLabelText("Quick choices")
    await waitFor(() => expect(quick).toHaveTextContent("Nell Ashby is most in touch with"))
    const chips = within(quick).getAllByRole("button")
    expect(chips.map((c) => c.textContent)).toEqual(["Dorian Pell 96", "Priya Halloran 3"])
    fireEvent.click(chips[1])
    expect(screen.getByTestId("where").textContent).toBe(`?a=${encodeURIComponent(NELL)}&b=${encodeURIComponent(PRIYA)}`)
  })

  it("reads their messages as one chat, each once with the phones that hold it, and what differs opens its messages", async () => {
    open(`/cases/c1/phones/between?a=${encodeURIComponent(NELL)}&b=${encodeURIComponent(PRIYA)}`)
    const chat = await screen.findByRole("region", { name: "Every message and call between Nell Ashby and Priya Halloran" })
    expect(chat).toHaveTextContent("3 messages and 0 calls")
    expect(chat).toHaveTextContent("on PH1 and PH6")
    expect(within(chat).getByText("Friday, January 5, 2024")).toBeInTheDocument()
    const deleted = within(chat).getByText("don’t text me about it. call").closest("li")!
    expect(deleted).toHaveTextContent("Deleted on PH1 and recovered; still on PH6")
    expect(deleted.querySelectorAll("[data-phone-tag]")).toHaveLength(2)
    expect(within(chat).getByText("is it still tomorrow").closest("li")).toHaveTextContent("Not on PH6")
    expect(within(chat).getByText("are you still at the office").closest("li")).toHaveClass("items-start")
    expect(within(chat).getByText("is it still tomorrow").closest("li")).toHaveClass("items-end")
    const differs = screen.getByRole("complementary", { name: "What differs between the phones" })
    const notOn = within(differs).getByRole("button", { name: /Not on PH6/ })
    expect(notOn).toHaveTextContent("1")
    fireEvent.click(notOn)
    expect(screen.getByTestId("where").textContent).toContain("only=missing_from%3Ap6")
    await waitFor(() => expect(api.fetch.mock.calls.some(([u]) => String(u).includes("only=missing_from%3Ap6"))).toBe(true))
    // the names count is names, not messages: it opens the review where they are confirmed as one person
    expect(within(await screen.findByRole("complementary", { name: "What differs between the phones" })).getByRole("link", { name: /Saved under different names/ })).toHaveAttribute("href", "/cases/c1/phone-review")
    expect(await screen.findByRole("region", { name: "Next steps" })).toHaveTextContent("Read the 1 contact deleted on one phone that another kept")
    expect(await screen.findByRole("button", { name: "Export as PDF" })).toBeEnabled()
  })

  it("says when undecided joins may hold more of their contacts, with the way to decide (task walk T06)", async () => {
    api.fetch.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/phones/person-across")) return { ...talk, pending_joins: 2 }
      return { case_id: "c1", phones: ["p1", "p6"], owners, people: [], first: null, often: [] }
    })
    open(`/cases/c1/phones/between?a=${encodeURIComponent(NELL)}&b=${encodeURIComponent(PRIYA)}`)
    const note = await screen.findByTestId("pending-joins")
    expect(note).toHaveTextContent("2 suggestions that another number, name or account is Nell Ashby or Priya Halloran wait for a decision. Until someone decides, those contacts are not counted here.")
    expect(within(note).getByRole("link", { name: "Decide in Set up" })).toHaveAttribute("href", "/cases/c1/phones/set-up")
  })

  it("says nothing about joins when none waits", async () => {
    open(`/cases/c1/phones/between?a=${encodeURIComponent(NELL)}&b=${encodeURIComponent(PRIYA)}`)
    await screen.findByRole("region", { name: "Every message and call between Nell Ashby and Priya Halloran" })
    expect(screen.queryByTestId("pending-joins")).toBeNull()
  })

  it("opens two phones chosen on the Phones list with each phone's owner as a side", async () => {
    open("/cases/c1/phones/between?phones=p6,p1")
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe(`?phones=p6%2Cp1&a=${encodeURIComponent(NELL)}&b=${encodeURIComponent(PRIYA)}`))
  })
})
