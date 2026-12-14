import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { PaidForSection } from "./PaidForSection"

const state = vi.hoisted(() => ({ matters: [{ id: "m1" }] as unknown[], result: null as unknown, urls: [] as string[] }))

const line = (id: string, date: string, minor: number, description: string) => ({
  id,
  date,
  amount_minor: minor,
  currency: "USD",
  direction: "debit",
  description,
  account_label: "Elmstead Savings Bank 0451",
  page: 2,
  proof_class: "p2",
})
const lead = (over: Record<string, unknown>) => ({
  id: "l1",
  group_key: "g1",
  kind: "bill_moved",
  label: "A bill that moved accounts",
  title: "OAKHAM MUNICIPAL WATER: moved to Ruth's money on 11 Apr 2025",
  detail: "Tom's account paid it Jan-Mar (3); Elmstead Savings Bank 0451 paid it Apr-May (2).",
  lines: [line("t1", "2025-04-11", 7979, "ACH DEBIT OAKHAM MUNICIPAL WATER"), line("t2", "2025-05-12", 7979, "ACH DEBIT OAKHAM MUNICIPAL WATER")],
  line_count: 2,
  totals: { USD: 15958 },
  total_text: "159.58",
  his_lines: [line("h1", "2025-03-11", 6821, "ACH DEBIT OAKHAM MUNICIPAL WATER")],
  also: ["same_payee"],
  limitation: "These are payments to payees tied to Tom.",
  ...over,
})
const result = (leads: unknown[], over: Record<string, unknown> = {}) => ({
  him: "Tom",
  owner_money: "Ruth's money",
  owner_accounts: [{ id: "a", label: "Elmstead Savings Bank 0451", shared: false }],
  trusted_accounts: [{ id: "b", label: "Brackenford FCU 8812" }],
  leads,
  checks: [
    { key: "bill_moved", label: "A bill that moved accounts", ran: true, why: null, leads: 1 },
    { key: "card_bill", label: "A card or loan tied to Tom", ran: true, why: null, leads: 0 },
    { key: "same_payee", label: "A payee Tom's own account pays", ran: true, why: null, leads: 0 },
    { key: "place", label: "Places tied to Tom", ran: false, why: "No town is printed on Tom's statements.", leads: 0 },
    { key: "one_off", label: "One-off purchase", ran: true, why: null, leads: 1 },
  ],
  missing: [],
  limitation: "These are payments to payees tied to Tom. Whether each was for Ruth is outside the statements.",
  reference_date: "2025-03-14",
  reference_basis: "the date of authority entered in the matter (instrument.pdf page 2)",
  places_before: [],
  ...over,
})

vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string) => {
    state.urls.push(url)
    if (url.includes("/paid-for")) return state.result
    return { matters: state.matters }
  },
}))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div>Source of {transactionId}</div>,
}))

afterEach(() => {
  cleanup()
  state.matters = [{ id: "m1" }]
  state.urls = []
})

function draw(part: "money" | "changed") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <PaidForSection caseId="c" part={part} />
    </QueryClientProvider>
  )
}

it("shows a bill that moved as a question to ask, and opens its printed lines", async () => {
  state.result = result([lead({}), lead({ id: "l2", kind: "one_off", label: "One-off purchase", title: "OAKHAM MOTORS" })])
  draw("money")
  expect(await screen.findByText("Paid for Tom from Ruth's money")).toBeTruthy()
  expect(screen.getByText(/after 14 Mar 2025/)).toBeTruthy()
  expect(screen.getByText(/moved to Ruth's money on 11 Apr 2025/)).toBeTruthy()
  // The one-off purchase belongs to What changed, not here.
  expect(screen.queryByText("OAKHAM MOTORS")).toBeNull()
  expect(screen.getByText(/2 payments, 159.58 USD. Each payment is counted once./)).toBeTruthy()
  expect(state.urls.some((u) => u.startsWith("/api/financial/matters/m1/paid-for?case_id=c"))).toBe(true)
  fireEvent.click(screen.getByRole("button", { name: "Open the 2 lines" }))
  expect(screen.getByText(/Tom's own payments to the same payee \(shown, not added\)/)).toBeTruthy()
  fireEvent.click(screen.getAllByRole("button", { name: "Open" })[0])
  expect(screen.getByText("Source of t1")).toBeTruthy()
  expect(document.querySelector('[data-guide="embezzlement-paid-for"]')).toBeTruthy()
})

it("counts only the leads on this step, by their own reason or a further one", async () => {
  // The server counts 4 shared-payee leads, one of them a place lead on What changed; step 3 shows 2 of them.
  const checks = result([]).checks.map((c) => (c.key === "same_payee" ? { ...c, leads: 4 } : c))
  state.result = result(
    [lead({}), lead({ id: "l3", kind: "same_payee", label: "A payee Tom's own account pays", title: "KESTON TELECOM", also: [] }),
     lead({ id: "l4", kind: "place", label: "Places tied to Tom", title: "IRONHILL FITNESS" })],
    { checks },
  )
  draw("money")
  expect(await screen.findByText("A payee Tom's own account pays: 2 leads")).toBeTruthy()
  expect(screen.getByText("A bill that moved accounts: 1 lead")).toBeTruthy()
  expect(screen.getByText("A card or loan tied to Tom: 0 leads")).toBeTruthy()
})

it("says why a check could not run instead of hiding it", async () => {
  state.result = result([])
  draw("changed")
  expect(await screen.findByText("New places and purchases tied to Tom")).toBeTruthy()
  expect(screen.getByText(/Places tied to Tom: No town is printed on Tom's statements./)).toBeTruthy()
  expect(screen.getByText("No payment of this kind was found.")).toBeTruthy()
})

it("asks for the accounts a person must mark before anything runs", async () => {
  state.result = result([], { missing: ["which accounts are the trusted person's own"] })
  draw("money")
  expect(await screen.findByText(/This check needs which accounts are the trusted person's own/)).toBeTruthy()
})

it("asks for a matter first", async () => {
  state.matters = []
  draw("money")
  expect(await screen.findByText(/Start a matter in Who's who/)).toBeTruthy()
})
