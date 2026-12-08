import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { beforeEach, expect, it, vi } from "vitest"
import { fetchAPI } from "@/lib/api-client"
import type { LedgerTransaction } from "../api"
import { PaymentCardList } from "./PaymentCardList"
import { TransactionExplorerTable } from "./TransactionExplorerTable"

vi.mock("@/lib/api-client", () => ({ fetchAPI: vi.fn(), ApiError: class ApiError extends Error {} }))
vi.mock("@/features/pattern/components/PaymentPlace", () => ({ PaymentPlace: () => null }))
vi.mock("@/features/theory/AddToTheory", () => ({ AddToTheory: () => null }))

// Task walk 8 Dec (T10): Edit transaction changed 62.40 to 64.20 and no screen then showed 62.40.
const edited = {
  key: "p2",
  ref_id: "TX-2",
  description: "FENWICK HARDWARE",
  currency: "USD",
  amount_minor: "6420",
  direction: "debit",
  ordering_date: "2024-01-28",
  ordering_date_source: "transaction",
  transaction_date: "2024-01-28",
  bank_reference: null,
  account_id: "acc1",
  account_label: "Bayview · 4410",
  txn_number: 5,
} as unknown as LedgerTransaction

const history = {
  corrected_from: {
    statement_ref_id: "TX-1",
    statement_read: { amount_minor: "6240", direction: "debit", currency: "USD", transaction_date: "2024-01-28" },
    corrections: [{ actor_name: "Loupe jobs", at: "2026-12-08T19:05:42Z", reason: null, by_model: false }],
  },
}

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}

beforeEach(() => {
  vi.mocked(fetchAPI).mockReset()
  vi.mocked(fetchAPI).mockImplementation(async (url: string) =>
    (url.startsWith("/api/financial/ledger/p2/source") ? history : {}) as never
  )
})

it("an edited payment's opened card Details show the statement's reading beside the new value", async () => {
  wrap(
    <PaymentCardList caseId="case" rows={[edited]} selected={[]} expanded={["p2"]} onExpand={vi.fn()}
      onToggle={vi.fn()} onParty={vi.fn()} />
  )
  const note = await screen.findByTestId("details-corrected")
  expect(note).toHaveTextContent("Statement read: 62.40 USD")
  expect(note).toHaveTextContent("corrected by Loupe jobs, 2026-12-08")
})

it("an edited payment's opened table Details show the statement's reading too", async () => {
  wrap(
    <TransactionExplorerTable caseId="case" rows={[edited]} selected={[]} expanded={["p2"]} sort="date" onSort={vi.fn()} onExpand={vi.fn()}
      onToggle={vi.fn()} onParty={vi.fn()} />
  )
  expect(await screen.findByTestId("details-corrected")).toHaveTextContent("Statement read: 62.40 USD")
})

it("a payment corrected more than once says how many times", async () => {
  vi.mocked(fetchAPI).mockResolvedValue({
    corrected_from: {
      ...history.corrected_from,
      corrections: [history.corrected_from.corrections[0], { actor_name: "Loupe jobs", at: "2026-12-08T19:07:43Z", reason: "printed", by_model: false }],
    },
  } as never)
  wrap(
    <PaymentCardList caseId="case" rows={[{ ...edited, amount_minor: "6240" } as LedgerTransaction]} selected={[]}
      expanded={["p2"]} onExpand={vi.fn()} onToggle={vi.fn()} onParty={vi.fn()} />
  )
  const note = await screen.findByTestId("details-corrected")
  expect(note).toHaveTextContent("the values now match the statement's reading")
  expect(note).toHaveTextContent("corrected 2 times")
})
