import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { DepositsFromWhatChanged } from "./DepositsFromWhatChanged"
import { beforeAfterResponse, depositTotals, type BeforeAfter } from "../../lib/before-after"

const fetchAPI = vi.fn()
vi.mock("@/lib/api-client", () => ({ fetchAPI: (...a: unknown[]) => fetchAPI(...a) }))

const fig = (ids: string[], total: string) => ({ count: ids.length, total_minor: total, currency: "USD", currencies: ["USD"], not_counted: 0, ids })
const line = (id: string, date: string, amount: string, currency = "USD") => ({
  id, date, description: "DEPOSIT", amount_minor: amount, direction: "credit" as const, currency, account_id: "a2",
  account_label: "Dale Prentiss · 8812", proof_class: "p2",
})
const raw = {
  case_id: "case", matter_id: "m", matter_title: "Matter 1", people: { owner: ["Edith"], trusted: ["Dale"] },
  anchors: [], accounts: [], comparisons: [], cash_months: [], pooled: [], harm: [], addresses: [], balances: [], leads: [],
  deposits: [
    { account_id: "a2", account_label: "Dale Prentiss · 8812", kind: "trusted_own",
      classes: [
        { key: "cash", words: "Cash", figure: fig(["d1", "d2", "d4"], "100000") },
        { key: "own_account", words: "From their other accounts in the case", figure: fig(["t1"], "25000") },
        { key: "from_owner", words: "From the owner's accounts", figure: fig(["f1"], "70000") },
        { key: "refund", words: "Refunds", figure: fig(["r1"], "1999") },
      ],
      no_source: fig(["d1", "d2"], "90000") },
    { account_id: "a1", account_label: "Edith Varga · 0451", kind: "owner", classes: [{ key: "pay", words: "Pay", figure: fig(["o1"], "500000") }],
      no_source: fig([], "0") },
  ],
  lines: {
    d1: line("d1", "2025-07-01", "60000"), d2: line("d2", "2025-08-01", "30000"), d4: line("d4", "2024-01-01", "10000"),
    t1: line("t1", "2025-09-01", "25000"), f1: line("f1", "2025-09-03", "70000"), r1: line("r1", "2025-09-02", "1999", "EUR"), o1: line("o1", "2025-07-01", "500000"),
  },
  payments: 6, limitation: "",
}
const data: BeforeAfter = beforeAfterResponse.parse(raw)

describe("Deposits from What changed into the bank deposits worksheet", () => {
  it("counts only the trusted person's deposits inside the period and currency, and says what it left out", () => {
    const t = depositTotals(data, "USD", "2025-01-01", "2025-12-31")
    expect(t.all).toEqual({ count: 4, minor: "185000" })
    expect(t.notIncome).toEqual({ count: 1, minor: "25000" })
    expect(t.outside).toBe(1)
    expect(t.otherCurrency).toBe(1)
    expect(t.accounts).toEqual(["Dale Prentiss · 8812"])
    expect([t.first, t.last]).toEqual(["2025-07-01", "2025-09-03"])
  })

  it("fills the amount and its basis only when the person asks, leaving the citation to them", async () => {
    fetchAPI.mockResolvedValue(raw)
    const onUse = vi.fn()
    render(<QueryClientProvider client={new QueryClient()}>
      <DepositsFromWhatChanged caseId="case" currency="USD" start="2025-01-01" end="2025-12-31" onUse={onUse} />
    </QueryClientProvider>)
    expect(onUse).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: /Show the trusted person's deposits/ }))
    fireEvent.click(await screen.findByRole("button", { name: /Fill total deposits \(1850\.00\)/ }))
    expect(onUse).toHaveBeenCalledWith(expect.objectContaining({ term: "deposits", amount: "1850.00" }))
    expect(onUse.mock.calls[0][0].basis).toContain("4 deposits from 1 Jul 2025 to 3 Sep 2025 into Dale Prentiss · 8812")
    expect(screen.getByText(/Not filled: 1 outside the period, 1 in another currency/)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: /Fill transfers from their other accounts and refunds as non-income \(250\.00\)/ }))
    expect(onUse.mock.calls[1][0]).toEqual(expect.objectContaining({ term: "nonincome", amount: "250.00" }))
    expect(fetchAPI).toHaveBeenCalledWith("/api/financial/before-after?case_id=case")
  })
})
