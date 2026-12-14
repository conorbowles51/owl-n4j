import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { Step5Review } from "./Step5Review"

const calls = vi.hoisted(() => ({ list: [] as { url: string; body?: unknown }[], leads: null as unknown, matters: [] as unknown[] }))

const matter = {
  id: "m1", revision: 1, title: "Ruth Lowe's money", brief: null, brief_versions: [], brief_points: [], roles: [], accounts: [],
  authority: [], connections: [], tests: { note: "", tests: [] }, history: [],
}
const line = (id: string, day: string, minor: string, extra: Record<string, unknown> = {}) => ({
  id, date: day, amount_minor: minor, currency: "USD", direction: "debit", description: "ONLINE TRANSFER TO T HALE",
  account_label: "Example Bank 0451", proof_class: "p1", decision: null, proposals: [], marks: [], arrival: null, ...extra,
})
const pay = { kind: "allowed_pay", label: "agreed pay", words: "Matches agreed pay 400.00 a month", authority_id: "a1",
  source: { evidence_file_id: "f1", page: 2, file: "care agreement.pdf" } }
const lead = (id: string, group: string | null, extra: Record<string, unknown> = {}) => ({
  id, check: "agreed_pay", check_label: "Payments to the trusted person against the agreed pay", title: `Payments to Tom Hale ${id}`,
  explanation: "Every payment that arrived in his account.", limitation: "Paired by exact amount.", line_count: 2, lines_shown: 2,
  totals: { USD: 190000 }, proof_totals: { counted: { USD: 190000 }, weak_count: 0, weak: {} }, status: "open",
  group, group_why: group ? "Money reached Tom Hale, whom your brief names" : null, lines_changed: false,
  counts: { open: 2, explained: 0, unexplained: 0, needs_record: 0 },
  proposals: [{ ...pay, line_ids: ["t1"], totals: { USD: 40000 } }],
  marks: { before_start: { line_ids: [], date: "2025-03-14", source: null } },
  lines: [line("t1", "2025-04-01", "40000", { proposals: [pay] }), line("t2", "2025-04-18", "150000")],
  ...extra,
})
const checks = [
  { key: "reaching", label: "Money reaching the trusted person", group: "every", on: true, facts: [], switched_by: null, missing: [],
    words: "Loupe does not list leads for this check yet.", lead_ids: [], ran: false, counts: { open: 0, explained: 0, unexplained: 0, needs_record: 0 } },
  { key: "agreed_pay", label: "Payments to the trusted person against the agreed pay", group: "fact", on: true,
    facts: [{ text: "Agreed pay 400.00 a month", source: pay.source }], switched_by: "agreed pay", missing: [], words: null,
    lead_ids: ["L1"], ran: true, counts: { open: 1, explained: 0, unexplained: 0, needs_record: 0 } },
  { key: "under_limit", label: "Payments just under the approval limit", group: "fact", on: false, facts: [], switched_by: "an approval limit",
    missing: [], words: "Off: none in the documents. Enter an approval limit from its document to switch it on.", lead_ids: [], ran: false,
    counts: { open: 0, explained: 0, unexplained: 0, needs_record: 0 } },
]
const response = (leads: unknown[], groups: unknown = null) => ({
  case_id: "c", matter_id: "m1", matter_title: "Ruth Lowe's money", payments_checked: 437, checks, leads, groups,
  coverage: groups ? { available: true, words: "Your brief points at 1,900.00 of the 5,000.00 that left her money. The rest is shown." } : null,
  start: "2025-03-14", history_count: 0, note: "Every check runs on the whole case, whatever the brief says.",
})

vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, options?: { body?: unknown }) => {
    calls.list.push({ url, body: options?.body })
    if (url.includes("/decisions")) return { id: "d1" }
    if (url.includes("/leads")) return calls.leads
    return { case_id: "c", matters: calls.matters, choices: { roles: {}, account_kinds: {}, authority_kinds: {}, life_events: {}, cadences: {} },
      case_accounts: { accounts: [], total: 0, shown: 0 } }
  },
}))
vi.mock("../../hooks/use-financial-access", () => ({ useFinancialAccess: () => ({ canEdit: true }) }))
vi.mock("../LedgerSourceDialog", () => ({ LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div>Source of {transactionId}</div> }))

afterEach(() => {
  cleanup()
  calls.list = []
  calls.matters = []
  calls.leads = null
})

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <Step5Review caseId="c" />
    </QueryClientProvider>,
  )
}

it("asks for Who's who first when the case has no matter", async () => {
  draw()
  expect(await screen.findByText(/Start on Who's who/)).toBeTruthy()
})

it("lists every check with why it is off, and a proposal is accepted only by a person's click", async () => {
  calls.matters = [matter]
  calls.leads = response([lead("L1", null)])
  draw()
  expect(await screen.findByText("Checks on every case")).toBeTruthy()
  expect(screen.getByText("Checks a fact switches on")).toBeTruthy()
  expect(screen.getByText(/Enter an approval limit from its document/)).toBeTruthy()
  expect(screen.getByText(/Loupe does not list leads for this check yet/)).toBeTruthy()
  expect(screen.queryByTestId("review-coverage")).toBeNull()        // no brief: one list, no coverage line
  const proposal = screen.getByTestId("lead-proposal")
  expect(within(proposal).getByText(/Loupe suggests "explained: agreed pay"/)).toBeTruthy()
  expect(within(proposal).getByText("Open care agreement.pdf, page 2")).toBeTruthy()
  expect(calls.list.some((c) => c.url.includes("/decisions"))).toBe(false)
  fireEvent.click(within(proposal).getByText("Accept for 1"))
  await screen.findByText("Checks on every case")
  const posted = calls.list.find((c) => c.url.includes("/decisions"))
  expect(posted?.url).toContain("/api/financial/matters/m1/leads/L1/decisions?case_id=c")
  expect(posted?.body).toEqual({ decision: "explained", proposal: "allowed_pay", authority_id: "a1", line_ids: ["t1"] })
})

it("needs a record asks which record, and every payment opens on its statement line", async () => {
  calls.matters = [matter]
  calls.leads = response([lead("L1", null)])
  draw()
  await screen.findByText("Checks on every case")
  fireEvent.click(screen.getByRole("button", { name: "Needs a record" }))
  fireEvent.change(screen.getByLabelText("Which record would answer it"), { target: { value: "The gift letter" } })
  fireEvent.click(screen.getByText("Save"))
  await screen.findByText("Checks on every case")
  expect(calls.list.find((c) => c.url.includes("/decisions"))?.body).toEqual({ decision: "needs_record", record: "The gift letter", line_ids: null })
  fireEvent.click(screen.getByText("Show the 2 payments"))
  fireEvent.click(screen.getAllByText("Open the statement line")[1])
  expect(screen.getByText("Source of t2")).toBeTruthy()
})

it("shows three groups of equal weight with the coverage line, and explained leads one click away", async () => {
  calls.matters = [matter]
  calls.leads = response(
    [lead("L1", "from"), lead("L2", "outside"), lead("L3", "against"), lead("L4", "outside", { status: "explained" })],
    { from: ["L1"], outside: ["L2", "L4"], against: ["L3"] },
  )
  draw()
  expect(await screen.findByTestId("review-coverage")).toBeTruthy()
  for (const name of ["From your brief", "Found outside your brief", "Against your brief"]) {
    expect(screen.getByRole("region", { name })).toBeTruthy()
  }
  expect(within(screen.getByRole("region", { name: "Against your brief" })).getAllByTestId("lead-card")).toHaveLength(1)
  expect(within(screen.getByRole("region", { name: "Found outside your brief" })).getAllByTestId("lead-card")).toHaveLength(1)
  fireEvent.click(screen.getByText("Show explained leads (1)"))
  expect(within(screen.getByRole("region", { name: "Found outside your brief" })).getAllByTestId("lead-card")).toHaveLength(2)
})

it("inside the review it uses the matter the review chose and offers no picker of its own", async () => {
  calls.matters = [matter, { ...matter, id: "m2", title: "Second" }]
  calls.leads = response([lead("L1", null)])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <Step5Review caseId="c" matter={{ id: "m2" }} />
    </QueryClientProvider>,
  )
  expect(await screen.findByText("Checks on every case")).toBeTruthy()
  expect(screen.queryByLabelText("Matter")).toBeNull()
  expect(calls.list.some((c) => c.url.includes("/matters/m2/leads"))).toBe(true)
  expect(calls.list.some((c) => c.url.includes("/matters/m1/"))).toBe(false)
})

it("a suggestion accepted for part of a lead can be put back on the open list", async () => {
  calls.matters = [matter]
  const decided = { id: "d1", decision: "explained", label: "Explained", reason: "Accepted", reason_kind: "proposal", set_by: "Sam", set_at: null }
  calls.leads = response([
    lead("L1", null, {
      counts: { open: 1, explained: 1, unexplained: 0, needs_record: 0 },
      lines: [line("t1", "2025-04-01", "40000", { decision: decided }), line("t2", "2025-04-18", "150000")],
    }),
  ])
  draw()
  fireEvent.click(await screen.findByText("Back on the open list (1 decided)"))
  await screen.findByText("Checks on every case")
  expect(calls.list.find((c) => c.url.includes("/decisions"))?.body).toEqual({ decision: "reopened", reason: "Back on the open list", line_ids: ["t1"] })
})
