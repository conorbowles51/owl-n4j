import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { WhoseMoney } from "./WhoseMoney"
import { minorText, parseMinor } from "../lib/matters"

const calls = vi.hoisted(() => ({ list: [] as { url: string; body?: unknown }[], matters: [] as unknown[], brief: null as unknown }))
const choices = {
  roles: { owner: "Whose money it was", trusted: "Trusted with it", beneficiary: "Who else benefited" },
  account_kinds: { owner: "The owner's account", pooled: "Holds several owners' money" },
  authority_kinds: { dates: "Dates of authority", allowed_gifts: "Gifts allowed", expected_receipts: "Expected receipts (dues, fees)" },
  life_events: { moved_into_care: "Moved into care" },
  cadences: { monthly: "a month", quarterly: "a quarter", yearly: "a year" },
}
const suggestion = {
  id: "s1",
  rule_id: "payee_holds_account",
  rule: "A payee who holds another account in the case",
  status: "open",
  summary: "Mara Quill, who holds Example Bank 4321, is paid from Ruth Lowe's account Example Bank 1111: 2 payments, 1,200.00.",
  evidence: {
    reasons: ["2 payments out of Example Bank 1111 name Mara Quill as payee, by the initial and surname only."],
    lines: [
      { id: "t1", date: "2025-03-03", amount_minor: 50000, currency: "USD", direction: "debit", description: "ONLINE TRANSFER TO M QUILL XXXX4321" },
    ],
    line_count: 2,
    lines_shown: 1,
    totals: { USD: 120000 },
    pages: [],
    proposal: { kind: "role", role: "trusted", choices: ["trusted", "beneficiary"] },
  },
}
vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, options?: { body?: unknown }) => {
    calls.list.push({ url, body: options?.body })
    if (url.includes("/suggestions")) {
      return { suggestions: [suggestion], counts: { open: 1 }, limitation: "Loupe's suggestion.", build: { built_at: null, payments: 2, note: null } }
    }
    if (url.includes("/files")) return { files: [], total: 0, shown: 0 }
    if (url.includes("/parties")) return { case_id: "c", parties: [] }
    if (url.includes("/brief")) return calls.brief
    return {
      case_id: "c",
      matters: calls.matters,
      choices,
      case_accounts: { accounts: [{ id: "a1", label: "Ruth Lowe · Example Bank · 1111" }], total: 1, shown: 1 },
    }
  },
}))
vi.mock("../hooks/use-financial-access", () => ({ useFinancialAccess: () => ({ canEdit: true }) }))

afterEach(() => {
  cleanup()
  calls.list = []
  calls.matters = []
  calls.brief = null
})

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <WhoseMoney caseId="c" />
    </QueryClientProvider>
  )
}

it("shows a suggestion as Loupe's, with its lines, and cannot confirm it before a matter exists", async () => {
  draw()
  expect(await screen.findByText(/Mara Quill, who holds Example Bank 4321/)).toBeTruthy()
  expect(screen.getByText(/not counted until you confirm/)).toBeTruthy()
  expect(screen.getByText("Start a matter to confirm suggestions.")).toBeTruthy()
  expect((screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole("button", { name: /Show the 2 lines/ }))
  expect(screen.getByText("Showing the first 1 of 2 lines.")).toBeTruthy()
})

it("starts a matter with no kind of case to choose", async () => {
  draw()
  fireEvent.click(await screen.findByRole("button", { name: "Start a matter" }))
  await vi.waitFor(() => expect(calls.list.some((c) => c.body && (c.body as { reason?: string }).reason === "Started a matter")).toBe(true))
  expect(screen.queryByLabelText("Relationship")).toBeNull()
  expect(calls.list.some((c) => c.body && "relationship" in (c.body as object))).toBe(false)
})

it("shows an authority item with no document as not in the production, and what each test needs", async () => {
  calls.matters = [
    {
      id: "m1",
      revision: 2,
      title: "Matter 1",
      brief: null,
      brief_versions: [],
      brief_points: [],
      roles: [],
      accounts: [],
      authority: [{ id: "x", kind: "allowed_gifts", habit_before_date: true, not_in_production: true, set_by: "Investigator" }],
      connections: [],
      tests: {
        note: "The checks on every case run whatever the brief says.",
        tests: [
          { key: "cash", label: "Cash taken out of the owner's accounts", group: "every", on: true, needs: ["the owner's accounts"], missing: ["the owner's accounts"], ready: false, facts: [], switched_by: null },
          { key: "gifts", label: "Gifts against the owner's habit before the date", group: "fact", on: false, needs: [], missing: [], ready: false, facts: [], switched_by: "the gifts allowed" },
          { key: "under_limit", label: "Payments just under the approval limit, and split payments", group: "fact", on: true, needs: [], missing: [], ready: true, switched_by: "an approval limit",
            facts: [{ text: "Approval limit 2,500.00", source: { evidence_file_id: "f1", page: 2, file: "policy.pdf" }, authority_id: "y" }] },
        ],
      },
      history: [],
    },
  ]
  draw()
  const marks = await screen.findAllByText("Not in the production")
  expect(marks.some((e) => e.tagName === "SPAN")).toBe(true)
  expect(screen.getByText("Checks on every case")).toBeTruthy()
  expect(screen.getByText("Checks a fact switches on")).toBeTruthy()
  expect(screen.getByText(/Needs the owner's accounts/)).toBeTruthy()
  expect(screen.getByText("Off: the gifts allowed, none in the documents")).toBeTruthy()
  expect(screen.getByText(/On: Approval limit 2,500.00/)).toBeTruthy()
  expect(screen.getByText("policy.pdf, page 2")).toBeTruthy()
  expect((screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement).disabled).toBe(false)
  // The case's accounts come with the matters, so each can be given a kind before any profile is opened.
  expect(screen.getByText("Ruth Lowe · Example Bank · 1111")).toBeTruthy()
  // The people list is not read with the page.
  expect(calls.list.some((c) => c.url.includes("/parties"))).toBe(false)
})

const briefMatter = {
  id: "m2",
  revision: 3,
  title: "Matter 1",
  brief: { text: "Ruth Lowe's nephew Tom has her power of attorney since March. About $120,000 is gone.", version: 2, set_by: "Investigator", set_at: "2026-12-14T09:00:00Z" },
  brief_versions: [
    { version: 1, text: "Ruth Lowe's nephew Tom.", set_by: "Investigator", set_at: "2026-12-14T08:00:00Z" },
    { version: 2, text: "Ruth Lowe's nephew Tom has her power of attorney since March. About $120,000 is gone.", set_by: "Investigator", set_at: "2026-12-14T09:00:00Z" },
  ],
  brief_points: [],
  roles: [],
  accounts: [],
  authority: [],
  connections: [],
  tests: { note: "n", tests: [] },
  history: [],
}
const briefView = {
  matter_id: "m2",
  revision: 3,
  brief: briefMatter.brief,
  readings: 1,
  kind_labels: { owner: "Whose money it was", trusted: "Trusted with it", figure: "A figure to test", date: "A date to fix from a document" },
  limitation: "Read by the model from your brief, not confirmed.",
  cannot_answer_note: "Statements show where money went.",
  matching_note: "Names were matched against 3 account holders.",
  reading: {
    id: "r1",
    brief_version: 2,
    brief_text: briefMatter.brief.text,
    status: "read",
    model: "stand-in",
    items: [
      { id: "i2", kind: "trusted", quote: "Ruth Lowe's nephew Tom", name: "Tom", described_as: "nephew",
        matches: [
          { name: "Tom Hale", party_id: null, accounts: ["Example Bank 4321"], line_count: 21, totals: { USD: 2820000 }, lines: [] },
          { name: "Tom Byrd", party_id: "p1", accounts: [], line_count: 1, totals: { USD: 9000 }, lines: [] },
        ] },
      { id: "i3", kind: "date", quote: "since March", what: "power of attorney began", date_text: "since March", exact_date: null },
      { id: "i4", kind: "figure", quote: "About $120,000", what: "gone", amount_minor: 12000000, currency: "USD" },
    ],
    left_out: [{ item: "{}", why: "Its words are not in the brief." }],
    created_at: "2026-12-14T09:01:00Z",
    current: true,
  },
}

it("shows the model's reading of the brief as suggestions and applies none without a click", async () => {
  calls.matters = [briefMatter]
  calls.brief = briefView
  draw()
  expect(await screen.findByText(/Read by the model from your brief, not confirmed\..*Version 2.*by stand-in/)).toBeTruthy()
  expect(screen.getByText("3 points read, 3 waiting for you.")).toBeTruthy()
  expect(screen.getByText("2 names in the production match:")).toBeTruthy()
  expect(screen.getByText(/21 statement lines print this name/)).toBeTruthy()
  expect(screen.getByText("120,000.00 USD", { exact: false })).toBeTruthy()
  expect(screen.getByText(/The brief gives no exact day/)).toBeTruthy()
  expect(screen.getByText("Earlier versions (1)")).toBeTruthy()
  expect(screen.getByText("Left out of the reading (1)")).toBeTruthy()
  // The guide's Embezzlement review tour points at these two places.
  expect(document.querySelector('[data-guide="embezzlement-brief"]')?.textContent).toContain("Your brief")
  const whosWho = document.querySelector('[data-guide="embezzlement-whos-who"]')?.textContent ?? ""
  for (const part of ["People", "Accounts", "Authority"]) expect(whosWho).toContain(part)
  const parts = [...document.querySelectorAll("[data-part]")].map((e) => e.getAttribute("data-part"))
  expect(parts).toEqual(["Trusted with it", "Belonged to someone else", "Taken as their own", "Without permission and on purpose"])
  expect(document.querySelector('[data-part="Trusted with it"]')!.querySelectorAll("[data-kind]").length).toBe(2)
  expect(document.querySelector('[data-part="Taken as their own"] [data-kind="figure"]')).toBeTruthy()
  const confirms = screen.getAllByRole("button", { name: "Confirm" }) as HTMLButtonElement[]
  expect(confirms[0].disabled).toBe(true) // two names match: the person must choose with Change
  expect(calls.list.some((c) => c.url.includes("/brief/items"))).toBe(false)
  fireEvent.click(confirms[2])
  await vi.waitFor(() =>
    expect(calls.list.find((c) => c.url.includes("/brief/items"))?.body).toEqual({
      reading_id: "r1", item_id: "i4", decision: "confirm", expected_revision: 3,
    })
  )
})

it("marks a role confirmed from an earlier version of the brief, which can still be removed", async () => {
  const role = (id: string, name: string, version: number, earlier: boolean) => ({
    id, role: "trusted", party: { id: null, name }, sources: [], basis: "brief", brief_point_id: `p-${id}`,
    brief_version: version, from_earlier_brief: earlier, set_by: "Investigator",
  })
  calls.matters = [{ ...briefMatter, roles: [role("r-old", "paralegal", 1, true), role("r-new", "Tom Hale", 2, false)] }]
  calls.brief = briefView
  draw()
  const marks = await screen.findAllByTestId("role-earlier-brief")
  expect(marks.length).toBe(1)
  expect(marks[0].textContent).toContain("version 1 of your brief")
  expect(marks[0].closest("li")?.textContent).toContain("paralegal")
  expect(screen.getByText("from your brief, confirmed").closest("li")?.textContent).toContain("Tom Hale")
})

it("reads and prints money as whole minor units", () => {
  expect(parseMinor("1,200.5")).toBe(120050)
  expect(parseMinor("400")).toBe(40000)
  expect(parseMinor("4.001")).toBeNull()
  expect(minorText(120050, "USD")).toBe("1,200.50 USD")
  expect(minorText(-5)).toBe("-0.05")
})

it("enters expected receipts with how often and what comes in, and shows them on the matter", async () => {
  calls.matters = [
    {
      ...briefMatter,
      brief: null,
      brief_versions: [],
      authority: [{ id: "e1", kind: "expected_receipts", amount_minor: 210000, currency: "USD", cadence: "monthly", what: "dues, 140 members at 15.00",
        source: { evidence_file_id: "f1", page: 2, file: "minutes.pdf" }, not_in_production: false, set_by: "Investigator" }],
    },
  ]
  draw()
  expect(await screen.findByText(/2,100.00 USD a month \(dues, 140 members at 15.00\)/)).toBeTruthy()
  fireEvent.click(screen.getByText("Add an authority item"))
  fireEvent.change(screen.getByDisplayValue("Dates of authority"), { target: { value: "expected_receipts" } })
  const what = document.querySelector('[data-guide="embezzlement-expected-receipts"]') as HTMLInputElement
  expect(what).toBeTruthy()
  const often = screen.getAllByRole("combobox").find((e) => (e as HTMLSelectElement).value === "monthly") as HTMLSelectElement
  expect([...often.options].map((o) => o.value)).toEqual(["monthly", "quarterly", "yearly"])
})
