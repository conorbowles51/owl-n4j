import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { Step3FollowMoney } from "./Step3FollowMoney"
import { StepBar } from "./StepBar"
import { firstName, whoseMoney, type Reaching } from "../../lib/reaching"
import type { Matter } from "../../lib/matters"

const fetchAPI = vi.fn()
vi.mock("@/lib/api-client", () => ({ fetchAPI: (...args: unknown[]) => fetchAPI(...args) }))
vi.mock("./PaidForSection", () => ({ PaidForSection: () => <div>paid for section</div> }))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement line {transactionId}</div>,
}))

const line = (id: string, amount: number, description: string, date = "2025-04-18") => ({
  id, date, amount_minor: amount, currency: "USD", description, account_label: "Riverbend 0451", page: 2, proof_class: "p1",
})
const totals = (amount: number, count = 1) => ({ count, counted: { USD: amount }, p3: { count: 0, totals: {} } })
const empty = { count: 0, counted: {}, p3: { count: 0, totals: {} }, pairs: [] }

const base: Reaching = {
  case_id: "c1",
  matter_id: "m1",
  rules: { transfer_window_days: 3, check_window_days: 10, amount: "the same amount to the cent" },
  period: { start: "2025-01-01", end: "2025-12-28" },
  owners: ["Edith Varga (synthetic)"],
  people: [
    {
      role_id: "r1", role: "trusted", name: "Dale Prentiss (synthetic)", accounts: [],
      routes: [
        { key: "direct", label: "Direct", pairs: [{ out: line("t1", 150000, "ONLINE TRANSFER TO D PRENTISS"), into: line("t2", 150000, "ONLINE TRANSFER FROM E VARGA"), days: 0 }], ...totals(150000) },
        { key: "own_pay", label: "Their own pay, or a fee or costs the line names", pairs: [], ...totals(40000) },
      ],
      total: totals(190000, 2), next_step: empty, other_from_control: empty, returned: empty,
    },
  ],
  accounts: [],
  unmarked_accounts: [{ account_id: "a9", label: "Tallowmere 8840" }],
  moves_own: { ...totals(5250000, 7), pairs: [] },
  into_joint: empty,
  joint_back: empty,
  unassigned: empty,
  left: totals(15465247, 204),
  limitation: "These are payments and the rules that paired them.",
  brief: null,
}
const matter = { id: "m1", revision: 3 } as Matter

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe("Follow the money (step 3)", () => {
  it("shows each route with the figure to ask about, own pay kept apart, and opens a line on its statement", async () => {
    fetchAPI.mockResolvedValueOnce(base)
    render(wrap(<Step3FollowMoney caseId="c1" matter={matter} />))
    expect(await screen.findByText(/Money reaching Dale Prentiss/)).toBeTruthy()
    expect(fetchAPI).toHaveBeenCalledWith("/api/financial/reaching/m1?case_id=c1")
    expect(screen.getByText(/in 1 payment left Edith's money for Dale/)).toBeTruthy()
    expect(screen.getByText(/where it left Edith's money\. Every figure/)).toBeTruthy()
    expect(screen.getByText(/kept apart, not in the figure above/)).toBeTruthy()
    expect(screen.getByText(/Not counted until you say whose they are/)).toBeTruthy()
    expect(screen.getByText(/Moved between Edith's own accounts/)).toBeTruthy()
    expect(screen.queryByText(/Your brief points at/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /Direct/ }))
    fireEvent.click(screen.getByRole("button", { name: /ONLINE TRANSFER TO D PRENTISS/ }))
    expect(screen.getByRole("dialog").textContent).toContain("statement line t1")
  })

  it("with a brief, shows the coverage line and three groups of equal weight", async () => {
    fetchAPI.mockResolvedValueOnce({
      ...base,
      brief: {
        coverage: { named: { USD: 5520000 }, left: { USD: 15465247 }, left_count: 204, left_p3: { count: 0, totals: {} }, period: base.period, named_people: ["Dale"] },
        from_brief: [{ kind: "person", name: "Dale Prentiss (synthetic)", role: "trusted", routes: base.people[0].routes.slice(0, 1), ...totals(150000) }],
        outside: [{ kind: "cash", lines: [line("c1", 8000, "ATM WITHDRAWAL HADLEY")], ...totals(8000) }],
        against: [{ kind: "figure", as_written: { quote: "about $120,000", what: "her savings" }, balances: [{ account_id: "s", account: "Riverbend 0457", currency: "USD", start: "2025-01-01", end: "2025-12-31", opening_minor: 14824317, closing_minor: 5624685, fell_by_minor: 9200332 }], ...totals(0, 0) }],
      },
    })
    render(wrap(<Step3FollowMoney caseId="c1" matter={matter} />))
    expect(await screen.findByText(/Your brief points at/)).toBeTruthy()
    expect(screen.getByText(/55,200.00/)).toBeTruthy()
    expect(screen.getByText(/154,652.47/)).toBeTruthy()
    for (const title of ["From your brief", "Found outside your brief", "Against your brief"]) {
      expect(screen.getByRole("region", { name: title })).toBeTruthy()
    }
    expect(screen.getByText(/about \$120,000/)).toBeTruthy()
    expect(screen.getByText("92,003.32")).toBeTruthy()
    expect(screen.getByText("paid for section")).toBeTruthy()
  })
})

describe("the step bar", () => {
  it("marks the open step red and finished steps green, and opens any step", () => {
    const choose = vi.fn()
    render(<StepBar current="money" done={new Set(["brief", "who"])} onChoose={choose} />)
    const current = screen.getByRole("button", { name: /Follow the money/ })
    expect(current.getAttribute("aria-current")).toBe("step")
    expect(current.className).toContain("bg-red-600")
    expect(screen.getByRole("button", { name: /^Brief.*finished/ }).className).toContain("emerald")
    fireEvent.click(screen.getByRole("button", { name: /The total/ }))
    expect(choose).toHaveBeenCalledWith("total")
  })

  it("uses first names for people and keeps businesses whole", () => {
    expect(firstName("Dale Prentiss (synthetic)")).toBe("Dale")
    expect(firstName("LMS Consulting LLC (synthetic)")).toBe("LMS Consulting LLC")
    expect(whoseMoney({ owners: ["Edith Varga (synthetic)"], accounts: [] })).toBe("Edith's")
    expect(whoseMoney({ owners: ["Harrow Lane Dental Supply LLC (synthetic)"], accounts: [] })).toBe("Harrow Lane Dental Supply LLC's")
    const pooled = [{ account_id: "a", kind: "pooled", person: null, basis: null, label: "Trust 2201" }]
    expect(whoseMoney({ owners: [], accounts: pooled })).toBe("the owners'")
    expect(whoseMoney({ owners: [], accounts: [] })).toBe("the owner's")
  })
})
