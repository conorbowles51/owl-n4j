import { shortName } from "../../lib/reaching"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { EmbezzlementReview } from "./EmbezzlementReview"
import { openWayIn, useWayIn } from "../../stores/way-in"

const fetchAPI = vi.fn()
vi.mock("@/lib/api-client", () => ({ fetchAPI: (...args: unknown[]) => fetchAPI(...args) }))
vi.mock("../../hooks/use-financial-access", () => ({ useFinancialAccess: () => ({ canEdit: true }) }))
vi.mock("../WhoseMoney", () => ({ WhoseMoney: ({ matterId }: { matterId?: string }) => <div>who&apos;s who of {matterId}</div> }))
vi.mock("../WhoseMoneyBrief", () => ({ MatterBrief: () => <div>the brief</div> }))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement line {transactionId}</div>,
}))

const line = (id: string, description: string) => ({
  id, date: "2025-04-18", amount_minor: 150000, currency: "USD", description, account_label: "Riverbend 0451", page: 2, proof_class: "p1",
})
const none = { count: 0, counted: {}, p3: { count: 0, totals: {} }, pairs: [], pairs_shown: 0 }
const production = {
  holders: [
    { key: "name:edith", name: "Edith Varga", holders: ["Edith Varga"], printed: true, accounts: [{ id: "a1", label: "Riverbend 0451", account_type: null, also_printed: [], payments: 3, first: "2025-01-02", last: "2025-03-02" }] },
  ],
  accounts: 1, accounts_as_recorded: 1, payments: 3, flow_count: 1,
  flows: [{
    from_key: "name:edith", to_key: "name:dale", from_name: "Edith Varga", to_name: "Dale Prentiss", passed_on: { count: 0, counted: {}, p3: { count: 0, totals: {} } },
    count: 2, counted: { USD: 300000 }, p3: { count: 0, totals: {} }, pairs_shown: 1,
    pairs: [{ out: line("t1", "TRANSFER TO PRENTISS"), into: line("t2", "TRANSFER FROM VARGA"), days: 0, why: "both lines are worded as transfers", paid_in: null }],
  }],
  own_moves: none, shared_moves: none, unknown_moves: none, not_counted: none,
  rules: { transfer_window_days: 3, check_window_days: 10 }, limitation: "Payments and rules.",
}
const matter = (extra = {}) => ({
  id: "m9", title: "Matter 1", revision: 1, brief: null, brief_versions: [], brief_points: [], roles: [], accounts: [],
  authority: [], connections: [], tests: { tests: [], note: "" }, history: [], stated: [], ...extra,
})
const NO_MATTERS = {
  case_id: "c1",
  matters: [], choices: { roles: { owner: "Whose money", trusted: "Trusted with it", beneficiary: "Received it" }, account_kinds: { owner: "Theirs" }, authority_kinds: {}, life_events: {}, cadences: {} },
  case_accounts: { accounts: [], total: 0, shown: 0 },
}
let posted: { way: string; stated?: unknown[]; brief?: string }[] = []

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><EmbezzlementReview caseId="c1" /></QueryClientProvider>)
}

beforeEach(() => {
  window.localStorage.clear()
  useWayIn.setState({ request: null })
  posted = []
  fetchAPI.mockReset()
  fetchAPI.mockImplementation(async (url: string, options?: { body: (typeof posted)[number] }) => {
    if (url.includes("/ways-in/start")) { posted.push(options!.body); return matter() }
    if (url.includes("/ways-in/production/lines")) return { pairs: [{ ...production.flows[0].pairs[0], out: line("t3", "SECOND TRANSFER"), into: line("t4", "SECOND ARRIVAL") }] }
    if (url.includes("/ways-in/production")) return production
    if (url.includes("/ways-in/people")) return { people: [], total: 0 }
    if (url.includes("suggestions")) return {}
    if (url.includes("/ways-in/person")) throw new Error("person asked for")
    return NO_MATTERS
  })
})

describe("the ways in", () => {
  it("offers a brief and four other ways on the first screen of a case with no matter", async () => {
    show()
    expect(await screen.findByRole("heading", { name: "Or start from" })).toBeTruthy()
    fireEvent.change(screen.getByLabelText("Your brief"), { target: { value: "Dale had access." } })
    fireEvent.click(screen.getByRole("button", { name: "Save the brief" }))
    await waitFor(() => expect(posted).toEqual([{ way: "brief", brief: "Dale had access." }]))
  })

  it("keeps a payee printed in capitals whole, as it may be a business", () => {
    expect(shortName("FOODWAY HADLEY")).toBe("FOODWAY HADLEY")
    expect(shortName("Dale Prentiss (synthetic)")).toBe("Dale")
  })

  it("opens a figure of the whole production on every one of its lines", async () => {
    show()
    fireEvent.click(await screen.findByRole("button", { name: /The whole production/ }))
    expect(await screen.findByText(/1 account with 3 payments/)).toBeTruthy()
    fireEvent.click(await screen.findByRole("button", { name: /Edith Varga paid Dale Prentiss/ }))
    expect(screen.getByText(/Showing 1 of 2\./)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Show more" }))
    fireEvent.click(await screen.findByRole("button", { name: /SECOND TRANSFER/ }))
    expect(screen.getByRole("dialog").textContent).toContain("statement line t3")
  })

  it("keeps a stated figure as typed and asks for its document", async () => {
    show()
    fireEvent.click(await screen.findByRole("button", { name: /A stated figure/ }))
    fireEvent.change(await screen.findByLabelText("What the figure is for, as stated"), { target: { value: "Transfers" } })
    fireEvent.change(screen.getByLabelText("Amount stated"), { target: { value: "28,200.00" } })
    const save = screen.getByRole("button", { name: "Start the matter with these figures" })
    expect(save).toHaveProperty("disabled", true)
    // The disabled button says what is missing, in words that also name the checkbox: find the checkbox by its role.
    const reason = /^Choose the document and page the figures come from/
    expect(screen.getByLabelText(reason)).toBeTruthy()
    fireEvent.click(screen.getByRole("checkbox", { name: /not in the production/ }))
    expect(save).toHaveProperty("disabled", false)
    expect(screen.queryByLabelText(reason)).toBeNull()
    fireEvent.click(save)
    await waitFor(() =>
      expect(posted).toEqual([{ way: "stated", stated: [{ text: "Transfers", amount_minor: 2820000, currency: "USD", not_in_production: true }] }])
    )
  })

  it("opens on the person asked for elsewhere, and leaves them when a step is chosen", async () => {
    openWayIn("c1", "person", { name: "Dale Prentiss", partyId: null })
    show()
    expect((await screen.findByRole("alert")).textContent).toContain("person asked for")
    expect(fetchAPI.mock.calls.some(([url]) => String(url).includes("ways-in/person?case_id=c1&name=Dale+Prentiss"))).toBe(true)
    // Someone sent here from a person's page sees that person before the brief.
    const panel = screen.getByRole("region", { name: "A person or business" })
    expect(panel.compareDocumentPosition(screen.getByLabelText("Your brief")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: /Who.s who/ }))
    expect(screen.getByText(/who's who of/)).toBeTruthy()
    expect(useWayIn.getState().request).toBeNull()
  })
})
