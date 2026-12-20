import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { MemoryRouter } from "react-router-dom"
import { fetchAPI } from "@/lib/api-client"
import { OverviewStatementCoverage } from "./OverviewStatementCoverage"

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  fetchAPI: vi.fn(),
}))
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it("lays the months out 12 a row below 768 px, so two years of cells fit the overview at 390 px", async () => {
  vi.mocked(fetchAPI).mockResolvedValue({
    case_id: "case", offset: 0, has_more: false, applied: false, limitation: "Printed dates only",
    items: [{
      account_id: "account", label: "a.pdf", holder: "Example Company", identifier: "1234", institution: "Example Bank",
      available: true, reason: null, periods: [],
      currencies: [{
        currency: "USD", period_count: 24, covered_days: 731, uncovered_days: 0,
        windows: [{ start: "2024-01-01", end: "2025-12-31", period_ids: [] }], gaps: [], overlaps: [],
      }],
    }],
  })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <OverviewStatementCoverage caseId="case" active />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const months = await screen.findByRole("list", { name: "USD statement months" })
  // 24 cells of at least 10 px with 4 px gaps are 332 px; the overview card leaves about 222 px at 390 px
  expect(months.className).toMatch(/max-md:\[grid-template-columns:repeat\(var\(--months-narrow\),minmax\(10px,1fr\)\)\]/)
  expect(months.style.getPropertyValue("--months")).toBe("24")
  expect(months.style.getPropertyValue("--months-narrow")).toBe("12")
})
