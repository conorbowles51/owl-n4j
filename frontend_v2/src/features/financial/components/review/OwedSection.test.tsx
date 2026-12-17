import { describe, expect, it, vi, beforeEach } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { OwedSection } from "./OwedSection"
import { Step6Total } from "./Step6Total"
import type { Matter } from "../../lib/matters"
import type { OwedAccount, OwedView } from "../../lib/owed"

const fetchAPI = vi.fn()
vi.mock("@/lib/api-client", () => ({ fetchAPI: (...args: unknown[]) => fetchAPI(...args) }))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement line {transactionId}</div>,
}))

const ln = (id: string, date: string, amount: number, direction: "debit" | "credit", description: string, extra = {}) => ({
  id, date, amount_minor: String(amount), direction, currency: "USD", account_id: "t1", description, proof_class: "p2", ...extra,
})
const fig = (count: number, total: number, ids: string[] = []) => ({ count, total_minor: String(total), not_counted: 0, ids })
const none = fig(0, 0)

const account: OwedAccount = {
  account_id: "t1",
  label: "Example Law IOLTA 0001",
  kind: "pooled",
  currency: "USD",
  status: "incomplete",
  opening: { minor: 2000000, date: "2025-01-01", printed: true },
  owners: [
    { id: "o1", name: "L Bell", reference: "CLM 55-1", held_minor: 5000000, fees_minor: 1000000, paid_minor: 0, contributed_minor: 4000000,
      owed_minor: 4000000, first_in: "2025-01-10", below_zero: null, lines: ["c1"] },
    { id: "o2", name: "T Ames", reference: null, held_minor: 0, fees_minor: 0, paid_minor: 2000000, contributed_minor: 0,
      owed_minor: -2000000, first_in: null, below_zero: { date: "2025-01-15", owed_minor: -2000000 }, lines: ["d1"] },
  ],
  month_ends: [
    { month: "2025-01", date: "2025-01-31", owed_minor: 4000000, bank_minor: 4000000, short_minor: 0, notes: [] },
    { month: "2025-02", date: "2025-02-28", owed_minor: 4000000, bank_minor: 500000, short_minor: 3500000, notes: ["20 Feb 2025: 5,000.00 in from Vera's own money"] },
  ],
  last: { date: "2025-02-28", bank_minor: 500000, owed_minor: 4000000, short_minor: 3500000 },
  first_short: "2025-02-03",
  worst: { date: "2025-02-03", short_minor: 3500000 },
  mismatches: [],
  not_counted: [],
  stale: [],
  changed_since_decision: [],
  figures: {
    received: fig(1, 5000000), paid: fig(1, 2000000), unattributed_in: fig(1, 600000), unattributed_out: none, to_trusted: fig(1, 3500000),
    to_trusted_entitled: fig(1, 1000000), trusted_in: none, interest_kept: none, left_for_trusted: none, p3_attributed: none,
  },
  lines: {
    unattributed_in: [ln("u1", "2025-02-20", 600000, "credit", "DEPOSIT")],
    unattributed_out: [],
    to_trusted: [ln("x1", "2025-02-03", 3500000, "debit", "TRANSFER TO OPERATING XXXX9001")],
    to_trusted_entitled: [ln("f1", "2025-01-12", 1000000, "debit", "TRANSFER TO OPERATING XXXX9001 FEE BELL")],
    trusted_in: [],
    received: [ln("c1", "2025-01-10", 5000000, "credit", "WIRE IN REF CLM 55-1", { owner_id: "o1", entry_id: "e1" })],
    paid: [ln("d1", "2025-01-15", 2000000, "debit", "WIRE OUT BNF T AMES", { owner_id: "o2", entry_id: "e2" })],
  },
  interest: { pairs: [{ credit: ln("i1", "2025-02-27", 1234, "credit", "INTEREST CREDIT"), debit: ln("i2", "2025-02-28", 1234, "debit", "REMIT") }], count: 1,
    rule: "An interest credit and a payment out of the same amount within 5 days are interest paid on, and are not counted for any owner." },
  contribution: null,
  tracing: { pool_minor: 500000, owed_minor: 4000000, date: "2025-02-28",
    owners: [{ id: "o1", name: "L Bell", owed_minor: 4000000, lowest_balance_minor: 500000,
      shares: { pro_rata: 500000, lowest_balance: 500000, net_loss: 500000, rising_tide: 500000 } }],
    totals: { pro_rata: 500000, lowest_balance: 500000, net_loss: 500000, rising_tide: 500000 }, words: null },
  suggestions: [
    { id: "s1", kind: "line", line: ln("u1", "2025-02-20", 600000, "credit", "DEPOSIT REF CLM 55-1"), reason: "the line prints 55-1, from the reference CLM 55-1 you entered for L Bell",
      owner_id: "o1", owner_name: "L Bell", role: "received" },
    { id: "s2", kind: "line", line: ln("u2", "2025-02-21", 100, "credit", "DEPOSIT BELL"), reason: "the line prints BELL, from the name L Bell",
      owner_id: "o1", owner_name: "L Bell", role: "received" },
  ],
  entries: { openings: [], entitlements: [] },
}
const view: OwedView = {
  accounts: [account],
  leads: [{ id: "lead1", kind: "lapping", title: "L Bell paid 4 days after Cole's money arrived", reason: "Just before Cole's money arrived the balance was short.",
    limitation: "A lead to ask about, not a finding.", account_id: "t1", figure: fig(2, 10000000),
    lines: [ln("c2", "2025-03-10", 6000000, "credit", "DEPOSIT"), ln("d2", "2025-03-14", 4000000, "debit", "WIRE OUT BNF L BELL")] }],
  rules: [
    { key: "pro_rata", label: "Shared in proportion to what each put in", words: "a" },
    { key: "lowest_balance", label: "Capped at the lowest balance since their money arrived", words: "b" },
    { key: "net_loss", label: "The same share of each net loss", words: "c" },
    { key: "rising_tide", label: "Earlier payments count toward each share", words: "d" },
  ],
  words: null,
}
const matter = { id: "m1", revision: 4, accounts: [{ account_id: "t1", kind: "pooled" }] } as unknown as Matter

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe("Owed against held (U7)", () => {
  beforeEach(() => fetchAPI.mockReset())

  it("shows owed, bank and short per month end, the lead in red, and opens a line on its statement", async () => {
    fetchAPI.mockResolvedValue(view)
    render(wrap(<OwedSection caseId="c1" matter={matter} canEdit={false} />))
    expect(await screen.findByText(/what is owed to its owners \(from the amounts you entered\)/)).toBeTruthy()
    expect(fetchAPI.mock.calls[0][0]).toContain("/api/financial/matters/m1/owed")
    const table = screen.getByRole("table", { name: /Month ends/ })
    expect(within(table).getByText("35,000.00")).toBeTruthy()
    expect(within(table).getByText(/5,000.00 in from Vera's own money/)).toBeTruthy()
    expect(screen.getByText(/The figures are incomplete: 1 deposit of 6,000.00/)).toBeTruthy()
    const lead = screen.getByText("L Bell paid 4 days after Cole's money arrived").closest("details")!
    expect(lead.className).toContain("border-l-red-600")
    fireEvent.click(within(lead).getByText(/WIRE OUT BNF L BELL/))
    expect(screen.getByRole("dialog").textContent).toContain("d2")
    expect(screen.getByText(/Fees and costs taken, each with its document/).closest("details")!.className).toContain("emerald")
    expect(screen.getByText(/1 interest pair credited and paid on/).closest("details")!.className).toContain("zinc")
    expect(screen.getByText(/below zero from/)).toBeTruthy()
    expect(screen.queryByText(/Confirm/)).toBeNull() // view only: no confirm buttons
  })

  it("a month opens every line in it", async () => {
    fetchAPI.mockResolvedValue(view)
    render(wrap(<OwedSection caseId="c1" matter={matter} canEdit={false} />))
    fireEvent.click(await screen.findByRole("button", { name: "28 Feb 2025" }))
    const table = screen.getByRole("table", { name: /Month ends/ })
    for (const text of ["TRANSFER TO OPERATING XXXX9001", "INTEREST CREDIT", "DEPOSIT"]) expect(within(table).getAllByText(text).length).toBeGreaterThan(0)
  })

  it("Loupe's suggestions are dashed violet and confirming one posts it with its suggestion id", async () => {
    fetchAPI.mockImplementation(async (url: unknown) => (String(url).includes("/owed") ? view : String(url).includes("/files") ? { files: [], total: 0, shown: 0 } : {}))
    render(wrap(<OwedSection caseId="c1" matter={matter} canEdit />))
    const box = (await screen.findByText(/Loupe suggests whose these 2 lines are/)).closest("div[data-tour='owed-suggestions']")!
    expect(box.className).toContain("border-dashed")
    fireEvent.click(within(box as HTMLElement).getAllByText("Confirm")[0])
    await vi.waitFor(() => expect(fetchAPI.mock.calls.some((c) => String(c[0]).includes("/m1/changes"))).toBe(true))
    const [, init] = fetchAPI.mock.calls.find((c) => String(c[0]).includes("/changes"))!
    expect(init.body).toMatchObject({ expected_revision: 4, add_owed: { kind: "line", owner_id: "o1", transaction_id: "u1", role: "received", suggestion_id: "s1" } })
    fireEvent.click(within(box as HTMLElement).getByText("Confirm all 2 line suggestions"))
    await vi.waitFor(() => expect(fetchAPI.mock.calls.filter((c) => String(c[0]).includes("/changes")).length).toBe(2))
    const bulk = fetchAPI.mock.calls.filter((c) => String(c[0]).includes("/changes"))[1][1].body
    expect(bulk.add_owed_many).toHaveLength(2)
  })

  it("is not shown, and asks nothing, when no account holds several people's money", () => {
    const { container } = render(wrap(<OwedSection caseId="c1" matter={{ id: "m1", revision: 1, accounts: [] } as unknown as Matter} canEdit />))
    expect(container.textContent).toBe("")
    expect(fetchAPI).not.toHaveBeenCalled()
  })

  it("The total shows the shortfall and every sharing rule's figure, none chosen", async () => {
    fetchAPI.mockImplementation(async (url?: string) => {
      // Step6Total also draws the schedule and the stated loss. Answering either with the owed view crashes it, and
      // with it the whole panel, whenever that answer lands before the assertions.
      if (url?.includes("/schedule") || url?.includes("/stated-loss")) throw new Error("not read in this test")
      return view
    })
    render(wrap(<Step6Total caseId="c1" matter={matter} />))
    expect(await screen.findByText(/Shortfall against what is owed to L Bell \(from the amounts you entered\)/)).toBeTruthy()
    for (const r of view.rules) expect(screen.getAllByText(r.label).length).toBeGreaterThan(0)
    expect(screen.getByText(/none is chosen/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/—/)
  })
})
