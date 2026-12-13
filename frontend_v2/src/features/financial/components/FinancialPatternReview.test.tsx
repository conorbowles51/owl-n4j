// This existing workflow fixture has case editing and upload access.
vi.mock("../hooks/use-financial-access", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../hooks/use-financial-access")>()),
  useFinancialAccess: () => ({
    canEdit: true,
    canUpload: true,
    ready: true,
    error: false,
  }),
}))
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen, fireEvent, cleanup } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { FinancialPatternReview } from "./FinancialPatternReview"
const overview = vi.hoisted(() => ({ data: undefined as unknown }))
vi.mock("../hooks/use-ledger-overview", () => ({
  useLedgerOverview: () => overview,
}))
const totals = (currencies: [string, number][]) => ({
  case_id: "case",
  currencies: currencies.map(([currency, payments]) => ({ currency, payments, credit: "0", debit: "0" })),
})
vi.mock("./InvestigationFilters", () => ({ InvestigationFilters: () => null }))
vi.mock("./PaymentClaimComparison", () => ({
  PaymentClaimComparison: () => null,
}))
afterEach(() => {
  overview.data = undefined
  cleanup()
  vi.restoreAllMocks()
})
it("opts into path screening and clears captured results when criteria change", async () => {
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(
    async () =>
      new Response(
        JSON.stringify({
          schema: "loupe.financial.pattern_review/1",
          case_id: "case",
          account_id: null,
          start_date: null,
          end_date: null,
          population: "working",
          window_days: 3,
          cross_account: true,
          snapshot_sha256: "a".repeat(64),
          reviewed_rows: 4,
          date_unavailable_ids: [],
          hypotheses: [],
          limitation: "Captured path criteria",
        })
      )
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FinancialPatternReview caseId="case" />
    </QueryClientProvider>
  )
  expect(
    screen.getByLabelText("Screen paths between accounts")
  ).not.toBeChecked()
  fireEvent.click(screen.getByLabelText("Screen paths between accounts"))
  fireEvent.click(screen.getByRole("button", { name: "Find patterns" }))
  expect(await screen.findByText("Captured path criteria")).toBeInTheDocument()
  expect(String(fetch.mock.calls[0][0])).toContain("cross_account=true")
  fireEvent.click(screen.getByLabelText("Screen paths between accounts"))
  expect(screen.queryByText("Captured path criteria")).not.toBeInTheDocument()
})
it("says why Find patterns is unavailable when the days are not a whole number from 0 to 30", () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FinancialPatternReview caseId="case" />
    </QueryClientProvider>
  )
  expect(screen.queryByText(/Enter a whole number of days/)).toBeNull()
  fireEvent.change(screen.getByLabelText("Screening window days"), { target: { value: "31" } })
  expect(screen.getByRole("button", { name: "Find patterns" })).toBeDisabled()
  expect(screen.getByRole("alert")).toHaveTextContent("Enter a whole number of days from 0 to 30 to find patterns.")
})
it("defaults the threshold currency to the scope's currency, not a fixed GBP, and keeps a typed one", () => {
  overview.data = totals([["USD", 643]])
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FinancialPatternReview caseId="usd-case" />
    </QueryClientProvider>
  )
  const field = screen.getByLabelText("Split-payment threshold currency")
  expect(field).toHaveValue("USD")
  expect(screen.queryByText(/The check counts only payments in the threshold currency/)).toBeNull()
  fireEvent.change(field, { target: { value: "eur" } })
  expect(field).toHaveValue("EUR")
})
it("defaults to the most common currency and names the others", () => {
  overview.data = totals([["EUR", 4], ["GBP", 9]])
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FinancialPatternReview caseId="mixed-case" />
    </QueryClientProvider>
  )
  expect(screen.getByLabelText("Split-payment threshold currency")).toHaveValue("GBP")
  expect(screen.getByText(/Payments here are in 2 currencies \(\s*GBP, EUR\)/)).toBeInTheDocument()
})
